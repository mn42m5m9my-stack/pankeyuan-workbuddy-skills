#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""规则库校验与人类可读镜像生成器。

用法：
    python3 scripts/rules_export.py --validate      # 只校验，打印统计与问题
    python3 scripts/rules_export.py --export        # 只生成 references/rules.md
    python3 scripts/rules_export.py --check-refs    # 资产完整性自检（文档引用是否都有对应文件）
    python3 scripts/rules_export.py                 # 校验 + 生成（默认）

资产完整性自检（--check-refs）
------------------------------
平台发布审核会校验「SKILL.md 引用的文件是否真实存在于资产包内」，
引用了包内不存在的文件会被判为「内置文件缺失」并驳回。本子命令复现该检测：
扫描所有 .md 文件里出现的文件名引用，逐个核对包内是否存在同名文件。

**任何改动文档后都应跑一次**，避免等到平台驳回才发现断链。

设计约束（见 docs/system_design.md §2.1）：
  references/rules.json 是唯一事实源；references/rules.md 由本脚本自动生成，
  禁止手工编辑 MD（否则必然与 JSON 漂移）。

零第三方依赖，Python 3.8+ 标准库。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Dict, List, Tuple

SCRIPTS_DIR = Path(__file__).resolve().parent
SKILL_DIR = SCRIPTS_DIR.parent
RULES_PATH = SKILL_DIR / "references" / "rules.json"
WHITELIST_PATH = SKILL_DIR / "references" / "whitelist.json"
MD_PATH = SKILL_DIR / "references" / "rules.md"

SEVERITIES = {"A", "B", "C"}
PLATFORM_CLASS = {
    "FP_4_1": "抖音电商《创作者【虚假宣传】处置细则》4.1 基础信息虚假",
    "FP_4_2": "抖音电商《创作者【虚假宣传】处置细则》4.2 功效效果虚假",
    "FP_4_3": "抖音电商《创作者【虚假宣传】处置细则》4.3 服务履约虚假",
    "LS_OVERPROMISE": "抖音生活服务《误导性营销-过度承诺实施细则》",
    "LS_INDUCE": "抖音电商《诱导第三方处置细则》",
    "COMMUNITY": "抖音电商/抖音直播平台社区规范",
    "LAW_AD": "《中华人民共和国广告法》等法律规章",
    "LAW_OTHER": "其他法律规章（AI 标识等）",
}
REPLACEMENT_MODES = {"swap", "rewrite", "remove", "add_disclaimer"}
BASIS_TYPES = {"law", "platform_rule", "case", "platform_notice", "inference"}
WHITELIST_ACTIONS = {"suppress", "downgrade", "review"}
SEVERITY_ORDER = {"A": 0, "B": 1, "C": 2}

REQUIRED_RULE_FIELDS = [
    "id", "title", "category", "platform_class", "severity", "pattern",
    "needs_semantic_review", "context_hint", "compliance_if", "violation_if",
    "preserve_intent", "replacement", "replacement_mode", "basis", "verification",
]
REQUIRED_BASIS_FIELDS = ["type", "ref", "quote", "confidence"]


# --------------------------------------------------------------------------- 校验
def validate(doc: dict) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warns: list[str] = []

    errors.extend(_validate_meta(doc))
    errors.extend(_validate_rules(doc.get("rules", [])))
    errors.extend(_validate_checks(doc.get("checks", [])))
    warns.extend(_validate_whitelist())
    return errors, warns


def _validate_meta(doc: dict) -> list[str]:
    errors = []
    for f in ("version", "meta", "rules", "checks"):
        if f not in doc:
            errors.append(f"[根] 缺少字段 {f}")
    if "version" in doc and not re.match(r"^\d{4}Q\d(\.\d+)?$", str(doc["version"])):
        errors.append(f"[根] version 格式应为 2026Q4.1，实际 {doc['version']}")
    return errors


def _validate_rules(rules: list) -> list[str]:
    errors: list[str] = []
    warns: list[str] = []
    seen: set[str] = set()
    known_categories = set(doc_categories())

    for idx, r in enumerate(rules):
        rid = r.get("id") or f"<第{idx}条，无 id>"
        if not isinstance(r, dict):
            errors.append(f"[{rid}] 规则不是对象")
            continue
        for f in REQUIRED_RULE_FIELDS:
            if r.get(f) in (None, "", [], {}):
                errors.append(f"[{rid}] 缺少必填字段 {f}")
        if rid in seen:
            errors.append(f"[{rid}] id 重复")
        seen.add(rid)

        if r.get("severity") not in SEVERITIES:
            errors.append(f"[{rid}] severity 非法: {r.get('severity')}")
        if r.get("platform_class") not in PLATFORM_CLASS:
            errors.append(f"[{rid}] platform_class 非法: {r.get('platform_class')}")
        if r.get("replacement_mode") not in REPLACEMENT_MODES:
            errors.append(f"[{rid}] replacement_mode 非法: {r.get('replacement_mode')}")
        if r.get("verification") not in {"confirmed", "unverified"}:
            errors.append(f"[{rid}] verification 非法: {r.get('verification')}")
        if r.get("category") not in known_categories:
            errors.append(f"[{rid}] category 未在 meta.category_definitions 中登记: {r.get('category')}")
        if r.get("needs_semantic_review") is False and not r.get("context_hint"):
            warns.append(f"[{rid}] needs_semantic_review=false 但 context_hint 为空，建议补齐")

        basis = r.get("basis") or []
        if not basis:
            errors.append(f"[{rid}] basis 为空（每条规则至少要有一条依据）")
        for b in basis:
            for f in REQUIRED_BASIS_FIELDS:
                if not b.get(f):
                    errors.append(f"[{rid}] basis 条目缺少 {f}: {b}")
            if b.get("type") not in BASIS_TYPES:
                errors.append(f"[{rid}] basis.type 非法: {b.get('type')}")
            if b.get("type") == "inference" and not r.get("severity_note"):
                warns.append(f"[{rid}] 使用 inference 依据但 severity_note 为空，报告需标注推断")

        errors.extend(_check_regex(rid, "pattern", r.get("pattern", "")))
        for v in r.get("variants", []) or []:
            errors.extend(_check_regex(rid, "variants", v))
        for v in r.get("exclude_patterns", []) or []:
            errors.extend(_check_regex(rid, "exclude_patterns", v))
        for p in [r.get("pattern", "")] + list(r.get("variants", []) or []):
            if re.search(r"\([^)]*[+*]\)[+*]", p):
                warns.append(f"[{rid}] 可能存在嵌套量词，回溯风险/性能风险: {p}")
            if len(p) > 200:
                warns.append(f"[{rid}] 正则过长（{len(p)} 字符），建议拆分: {p[:60]}...")

        if r.get("replacement_mode") == "swap" and len(str(r.get("replacement", ""))) > 60:
            warns.append(f"[{rid}] replacement 偏长，可能更适合 rewrite")
        if r.get("replacement_mode") == "remove" and r.get("replacement"):
            warns.append(f"[{rid}] replacement_mode=remove 时 replacement 仍非空，渲染器会忽略")
        if not r.get("sample_bad") and not r.get("sample_ok"):
            warns.append(f"[{rid}] 缺少 sample_bad / sample_ok 参考样例")
    return errors


def _check_regex(rid: str, field: str, pattern: str) -> list[str]:
    if not pattern:
        return []
    try:
        re.compile(pattern)
    except re.error as e:
        return [f"[{rid}] {field} 正则无法编译: {e}  << {pattern}"]
    return []


def _validate_checks(checks: list) -> list[str]:
    errors = []
    for c in checks:
        cid = c.get("id", "<无 id>")
        for f in ("id", "title", "severity", "note"):
            if not c.get(f):
                errors.append(f"[{cid}] checklist 条目缺少 {f}")
        if c.get("severity") not in SEVERITIES:
            errors.append(f"[{cid}] severity 非法: {c.get('severity')}")
    return errors


def _validate_whitelist() -> list[str]:
    errors = []
    if not WHITELIST_PATH.exists():
        return ["[白名单] references/whitelist.json 不存在"]
    try:
        wl = json.loads(WHITELIST_PATH.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        return [f"[白名单] JSON 解析失败: {e}"]
    seen = set()
    for entry in wl.get("entries", []):
        eid = entry.get("id", "<无 id>")
        if eid in seen:
            errors.append(f"[白名单 {eid}] id 重复")
        seen.add(eid)
        if entry.get("action") not in WHITELIST_ACTIONS:
            errors.append(f"[白名单 {eid}] action 非法: {entry.get('action')}")
        if not entry.get("note"):
            errors.append(f"[白名单 {eid}] 缺少 note（白名单必须写明豁免理由）")
        if entry.get("action") == "suppress":
            errors.append(f"[白名单 {eid}] action=suppress 需人工批准，默认禁止使用 suppress")
        try:
            re.compile(entry.get("pattern", ""))
        except re.error as e:
            errors.append(f"[白名单 {eid}] pattern 无法编译: {e}")
    return errors


def doc_categories() -> list[str]:
    if not RULES_PATH.exists():
        return []
    try:
        doc = json.loads(RULES_PATH.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return []
    return list((doc.get("meta") or {}).get("category_definitions", {}).keys())


# --------------------------------------------------------------------------- 导出 MD
def _fmt_basis(basis: list) -> str:
    parts = []
    for b in basis:
        flag = " ⚠推断" if b.get("type") == "inference" else ""
        parts.append(f"**{b.get('ref')}**{flag}：{b.get('quote')}")
    return "<br>".join(parts)


def _group_title(rule: dict) -> str:
    return rule.get("title", "")


def build_markdown(doc: dict) -> str:
    meta = doc.get("meta", {})
    rules = doc.get("rules", [])
    checks = doc.get("checks", [])

    lines: list[str] = []
    lines.append("<!-- 本文件由 scripts/rules_export.py 自动生成，请勿手工编辑。 -->")
    lines.append("<!-- 事实源：references/rules.json。改规则请改 JSON 后重新运行脚本。 -->")
    lines.append("")
    lines.append(f"# 抖音直播话术合规规则库（人类可读镜像）")
    lines.append("")
    lines.append(f"> 版本 `{doc.get('version')}` ｜ 更新日期 {meta.get('updated')} ｜ "
                 f"原始依据文档：{meta.get('source_doc')}")
    lines.append(">")
    lines.append(f"> {meta.get('note', '')}")
    lines.append("")

    sev_counts = Counter(r.get("severity") for r in rules)
    lines.append("## 统计")
    lines.append("")
    lines.append(f"- 规则总数：**{len(rules)}** ｜ 开播前自查清单：**{len(checks)}**")
    for sev in ("A", "B", "C"):
        lines.append(f"- {sev} 档：{sev_counts.get(sev, 0)} 条")
    lines.append("")

    lines.append("## 档位定义")
    lines.append("")
    for sev, desc in (meta.get("severity_definitions") or {}).items():
        lines.append(f"- **{sev} 档** — {desc}")
    lines.append("")

    lines.append("## 类别对照")
    lines.append("")
    lines.append("| category | 中文名 | 对应官方分类 |")
    lines.append("|---|---|---|")
    for cat, name in (meta.get("category_definitions") or {}).items():
        pclass = ""
        for r in rules:
            if r.get("category") == cat:
                pclass = PLATFORM_CLASS.get(r.get("platform_class"), "")
                break
        lines.append(f"| `{cat}` | {name} | {pclass} |")
    lines.append("")

    lines.append("---")
    lines.append("")

    for sev in ("A", "B", "C"):
        sev_rules = sorted([r for r in rules if r.get("severity") == sev],
                            key=lambda r: (r.get("category", ""), r.get("id", "")))
        if not sev_rules:
            continue
        desc = (meta.get("severity_definitions") or {}).get(sev, "")
        lines.append(f"## {sev} 档 · {desc}")
        lines.append("")
        by_cat: dict[str, list] = {}
        for r in sev_rules:
            by_cat.setdefault(r.get("category", "other"), []).append(r)
        for cat in sorted(by_cat):
            cname = (meta.get("category_definitions") or {}).get(cat, cat)
            lines.append(f"### {cat} — {cname}")
            lines.append("")
            for r in by_cat[cat]:
                lines.append(f"#### `{r.get('id')}` {_group_title(r)}")
                lines.append("")
                lines.append(f"- **匹配模式**：`{r.get('pattern')}`")
                if r.get("variants"):
                    lines.append(f"- **变体**：{'、'.join('`' + v + '`' for v in r['variants'])}")
                if r.get("exclude_patterns"):
                    lines.append(f"- **内联豁免**：{'、'.join('`' + v + '`' for v in r['exclude_patterns'])}")
                lines.append(f"- **档位**：{r.get('severity')}"
                             + (f"（{r['severity_note']}）" if r.get("severity_note") else ""))
                lines.append(f"- **判定上下文**：{r.get('context_hint')}")
                lines.append(f"- **合规条件**：{r.get('compliance_if')}")
                lines.append(f"- **违规条件**：{r.get('violation_if')}")
                lines.append(f"- **推销意图锚点**：{r.get('preserve_intent')}")
                lines.append(f"- **默认替换**：{r.get('replacement')}"
                             f"（模式 `{r.get('replacement_mode')}`）")
                if r.get("replacement_note"):
                    lines.append(f"- **替换后须确认**：{r.get('replacement_note')}")
                lines.append(f"- **依据**：")
                lines.append(f"  - {_fmt_basis(r.get('basis', []))}")
                if r.get("sample_bad") or r.get("sample_ok"):
                    lines.append(f"- **示例**：❌ {r.get('sample_bad', '')} ｜ ✅ {r.get('sample_ok', '')}")
                if r.get("verification") != "confirmed":
                    lines.append(f"- ⚠️ **verification = {r.get('verification')}**：此条依据未核实，勿直接引用给商家")
                lines.append("")
        lines.append("---")
        lines.append("")

    lines.append("## 开播前自查清单（话术文本扫不到的风险）")
    lines.append("")
    lines.append("| 编号 | 检查项 | 档位 | 说明 |")
    lines.append("|---|---|---|---|")
    for c in checks:
        note = str(c.get("note", "")).replace("|", "/").replace("\n", " ")
        lines.append(f"| `{c.get('id')}` | {c.get('title')} | {c.get('severity')} | {note} |")
    lines.append("")
    lines.append("> 依据出处：")
    for c in checks:
        if c.get("basis"):
            lines.append(f"- `{c.get('id')}` — {_fmt_basis(c['basis'])}")
        if c.get("notes"):
            lines.append(f"  - ⚠️ {c['notes']}")
    lines.append("")

    lines.append("---")
    lines.append("")
    lines.append("## 三句话自保模板（背这个比背词表管用）")
    lines.append("")
    lines.append("1. **讲价格/权益前**：\"所有权益和使用规则以小黄车链接详情页为准，大家下单前可以仔细看一下。\"")
    lines.append("2. **讲限时/库存时**：\"这是本场直播间的专属价，库存以页面显示为准，拍完就以系统为准。\"")
    lines.append("3. **讲效果/感受时**：\"这是我自己使用的感受，实际效果因人而异，具体以产品说明和检测报告为准。\"")
    lines.append("")
    lines.append("> 核心逻辑：平台判定看「口播 = 页面 = 实物」三者一致。主播按商详页念，天然比“避词”安全。")
    lines.append("")
    return "\n".join(lines)


# --------------------------------------------------------------------------- main
# ---------------------------------------------------------------------------
# 资产完整性自检（--check-refs）
# ---------------------------------------------------------------------------

# 运行时产物：文档里以 /tmp/xxx 形式引用，属于运行输出而非包内固定资源。
# 但为了兼容平台「按裸文件名匹配」的检测口径，包内仍放了同名占位文件
# （见 references/runtime-artifacts.md），因此这些名字也算有对应文件。
RUNTIME_ARTIFACTS = {
    "findings.json",
    "adjudications.json",
    "revised.txt",
    "report.html",
}

# 用户侧输入占位文件名：文档里用它们举例说明命令用法，
# 实际文件由用户在运行前提供，不属于包内资源。
USER_INPUT_PLACEHOLDERS = {
    "话术文件.txt",
    "话术.txt",
    "改写稿.txt",
    "话术内容",
    "原文.txt",
}

# 文档中出现的文件引用（扩展名白名单）
_REF_PATTERN = re.compile(
    r"(?<![\w/])((?:scripts|references)/[A-Za-z0-9_./-]+\.(?:py|json|md|txt))"
    r"|(?<![\w/.])([A-Za-z_][A-Za-z0-9_-]*\.(?:py|json|md|txt|sh|js))"
    # 中文文件名（如「话术文件.txt」「某清单.md」）也要能扫出来，
    # 否则平台按中文名匹配时会漏检。
    # 约束：必须紧跟扩展名，且前一个字符是行首/空白/反引号/引号，
    # 避免把正文句子（如「……会校验「SKILL.md」……」）误判成文件名。
    r"|(?:(?<=^)|(?<=[\s`\"\u3000]))"
    r"([\u4e00-\u9fff][\u4e00-\u9fffA-Za-z0-9_]{0,20}\.(?:py|json|md|txt|sh|js))"
)


def collect_references(skill_dir: Path):
    """扫描所有 .md 文件，提取文件名引用。

    Returns:
        (引用集合, 明细列表)
        引用集合为 {引用名 -> 来源文件列表}；
        明细列表为 [(来源文件, 引用名, 行号)]。
    """
    refs: Dict[str, List[str]] = {}
    details: List[Tuple[str, str, int]] = []

    for md_path in sorted(skill_dir.rglob("*.md")):
        try:
            content = md_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        rel_src = str(md_path.relative_to(skill_dir))
        for lineno, line in enumerate(content.splitlines(), 1):
            for m in _REF_PATTERN.finditer(line):
                name = m.group(1) or m.group(2) or m.group(3)
                base = name.split("/")[-1]
                # rules.md 是自动生成的镜像，其内容与 rules.json 重复，不重复校验
                if rel_src == "references/rules.md":
                    continue
                if base in USER_INPUT_PLACEHOLDERS:
                    continue
                refs.setdefault(base, []).append(rel_src)
                details.append((rel_src, base, lineno))
    return refs, details


def check_refs(skill_dir: Path, quiet: bool = False) -> int:
    """资产完整性自检：文档引用的文件必须存在于包内。

    Returns:
        0 = 无缺失；1 = 存在缺失引用
    """
    # 包内所有文件名（按 basename 索引）
    package_files = {p.name for p in skill_dir.rglob("*") if p.is_file()}
    refs, details = collect_references(skill_dir)

    missing: List[Tuple[str, str, int]] = []
    for src, base, lineno in details:
        if base in package_files:
            continue
        missing.append((src, base, lineno))

    if not quiet:
        print("=" * 72)
        print("资产完整性自检：文档引用 → 包内文件")
        print("=" * 72)
        by_ref: Dict[str, List[Tuple[str, int]]] = {}
        for src, base, lineno in details:
            by_ref.setdefault(base, []).append((src, lineno))
        for base in sorted(by_ref):
            mark = "OK " if base in package_files else "缺失"
            print("  [{}] {}".format(mark, base))
            for src, lineno in by_ref[base]:
                print("        {}:{}".format(src, lineno))
        print()
        if missing:
            print("缺失引用 {} 处：".format(len(missing)))
            for src, base, lineno in missing:
                print("  ❌ {}:{} 引用了不存在的「{}」".format(src, lineno, base))
            print()
            print("平台发布审核会因此判定「内置文件缺失」并驳回，请修正后重试。")
        else:
            print("全部引用有效，缺失 0 处。")

    return 1 if missing else 0


def main() -> int:
    ap = argparse.ArgumentParser(description="规则库校验与人类可读镜像生成")
    ap.add_argument("--validate", action="store_true", help="只校验")
    ap.add_argument("--export", action="store_true", help="只生成 rules.md")
    ap.add_argument("--quiet", action="store_true", help="精简输出")
    ap.add_argument(
        "--check-refs",
        action="store_true",
        help="资产完整性自检：核对文档引用的文件是否存在于包内",
    )
    args = ap.parse_args()

    if args.check_refs:
        return check_refs(SKILL_DIR, quiet=args.quiet)

    if not RULES_PATH.exists():
        print(f"[错误] 找不到规则库: {RULES_PATH}", file=sys.stderr)
        return 2

    doc = json.loads(RULES_PATH.read_text(encoding="utf-8"))
    errors, warns = validate(doc)

    sev_counts = Counter(r.get("severity") for r in doc.get("rules", []))
    cat_counts = Counter(r.get("category") for r in doc.get("rules", []))
    dom_counts = Counter()
    for r in doc.get("rules", []):
        for d in r.get("domain", []) or []:
            dom_counts[d] += 1

    if not args.quiet:
        print(f"规则库: {RULES_PATH}")
        print(f"版本: {doc.get('version')}  规则 {len(doc.get('rules', []))} 条  清单 {len(doc.get('checks', []))} 条")
        print(f"按档位: {dict(sorted(sev_counts.items()))}")
        print(f"按类别: {dict(sorted(cat_counts.items()))}")
        print(f"按领域: {dict(sorted(dom_counts.items()))}")
        print("")

    for w in warns:
        print(f"  WARN {w}")
    for e in errors:
        print(f"  ERR  {e}", file=sys.stderr)

    if errors:
        print(f"\n校验未通过：{len(errors)} 个错误，{len(warns)} 个告警。", file=sys.stderr)
        return 1

    if not args.quiet:
        print(f"校验通过：{len(warns)} 个告警，0 个错误。")

    if not args.validate:
        md = build_markdown(doc)
        MD_PATH.write_text(md, encoding="utf-8")
        if not args.quiet:
            print(f"已生成 {MD_PATH}  ({len(md.splitlines())} 行)")

    return 0


if __name__ == "__main__":
    sys.exit(main())
