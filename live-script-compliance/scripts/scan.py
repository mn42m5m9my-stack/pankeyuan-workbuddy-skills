#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""直播话术合规扫描器 —— 候选违规词句召回层。

模块职责
--------
1. 读取 ``references/rules.json`` 规则库（40 条规则）；
2. 对输入文本逐条正则扫描，召回 **所有** 候选违规词句；
3. 对每条召回做白名单命中后校验（见 ``whitelist.py``）；
4. 输出结构化 JSON findings，供上层模型做语义裁决。

脚本 **不做** 语义判断，也 **不做** 替换决策 —— 那是模型层的工作。
脚本只负责"召回 + 定位 + 提供上下文 + 标注不确定性"。

多规则命中与重叠命中
--------------------
* 同一处命中多条规则：全部输出，不去重、不合并。一句话踩了三个规则就该有三条
  finding，因为三条的依据、严重档位、替换方向可能完全不同。
* 不同规则的匹配区间可能相互重叠（如 "抗菌率99%" 同时命中 MED-001 的
  "抗菌率" 和 MED-005 的 "抗菌率9"）：全部保留，模型层自行裁决。

白名单命中后的处置
------------------
白名单命中时 finding **不删除**，而是追加 ``whitelist_hits`` 字段并整体移动到
``likely_false_positives`` 数组；``findings`` 只保留无白名单命中的高置信候选。
详细理由见 ``whitelist.py`` 文件头说明。

用法
----
    python3 scan.py <输入文件> [-o 输出.json]
    python3 scan.py --text "直接传入的话术文本"
    python3 scan.py <输入文件> --print-summary

无第三方依赖，仅使用 Python 标准库。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Pattern, Tuple

# 允许以 `python3 scan.py` 或以模块方式（import scan）被加载，两种都要能拿到
# 同级目录下的 whitelist 模块。
SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from whitelist import check_whitelist  # noqa: E402  (需在 sys.path 调整之后导入)

__all__ = [
    "RULES_PATH",
    "load_rules",
    "compile_rules",
    "scan_text",
    "split_sentences",
    "locate_position",
    "main",
]

# 规则库路径：相对脚本自身位置解析，不依赖当前工作目录（cwd）。
RULES_PATH = SCRIPT_DIR.parent / "references" / "rules.json"

# 句子切分分隔符：中文句号/问号/叹号/分号 + 换行 + 对应 ASCII 符号。
# 不切逗号 —— 逗号内的成分常是违规词的必要定语（如"全网最低价"中的"全网"）。
SENTENCE_DELIMITERS = set("。！？；!?;\n\r")

# 上下文窗口：命中词前后各取多少字符
SURROUNDING_RADIUS = 30


# ---------------------------------------------------------------------------
# 规则库加载
# ---------------------------------------------------------------------------
def load_rules(rules_path: Optional[Path] = None) -> List[Dict[str, Any]]:
    """读取并返回规则列表。

    Args:
        rules_path: 规则 JSON 路径；默认使用 ``references/rules.json``。

    Returns:
        规则字典列表，每项含 id / pattern / category / severity / basis /
        context_hint / replacement / needs_semantic_review / false_positive_note。

    Raises:
        FileNotFoundError: 规则库不存在。
        ValueError: 规则库结构非法。
    """
    path = Path(rules_path) if rules_path else RULES_PATH
    if not path.is_file():
        raise FileNotFoundError("规则库不存在：{}".format(path))

    with path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)

    rules = payload.get("rules")
    if not isinstance(rules, list) or not rules:
        raise ValueError("规则库格式非法：{} 中缺少非空的 rules 数组".format(path))

    return rules


def compile_rules(rules: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """为规则列表编译正则。

    编译失败的正则会被跳过并记录在 ``compile_errors`` 中，不让单条脏数据
    阻断整体扫描。

    Args:
        rules: 原始规则字典列表。

    Returns:
        每项追加了 ``compiled``（已编译 Pattern）的新规则字典列表。
    """
    compiled: List[Dict[str, Any]] = []
    for rule in rules:
        item = dict(rule)
        if "compiled" in item:
            # 已编译过的规则直接复用，避免重复编译与重复告警
            compiled.append(item)
            continue
        try:
            item["compiled"] = re.compile(rule["pattern"])
        except re.error as exc:
            item["compile_error"] = str(exc)
            sys.stderr.write(
                "[warn] 规则 {} 的正则无法编译，已跳过：{}\n".format(rule.get("id"), exc))
            continue
        compiled.append(item)
    return compiled


# ---------------------------------------------------------------------------
# 文本定位工具
# ---------------------------------------------------------------------------
def split_sentences(text: str) -> List[Tuple[int, int]]:
    """按中文句号/问号/叹号/分号/换行切句。

    Args:
        text: 原文。

    Returns:
        句子区间列表 [(start, end), ...]，end 为开区间且包含结尾分隔符。
    """
    spans: List[Tuple[int, int]] = []
    start = 0
    for index, char in enumerate(text):
        if char in SENTENCE_DELIMITERS:
            spans.append((start, index + 1))
            start = index + 1
    if start < len(text):
        spans.append((start, len(text)))
    if not spans and text:
        spans.append((0, len(text)))
    return spans


def locate_position(text: str, position: int) -> Tuple[int, int]:
    """计算某下标处的行号与列号（均从 1 开始计数）。

    Args:
        text: 原文。
        position: 字符下标。

    Returns:
        (line, column)
    """
    line = text.count("\n", 0, position) + 1
    last_newline = text.rfind("\n", 0, position)
    column = position - last_newline if last_newline != -1 else position + 1
    return line, column


def build_surrounding(text: str, start: int, end: int,
                      radius: int = SURROUNDING_RADIUS) -> str:
    """截取命中词前后各 radius 个字符的上下文。

    Args:
        text: 原文。
        start: 命中起始下标。
        end: 命中结束下标。
        radius: 前后各截取的字符数。

    Returns:
        上下文文本片段（纯原文，无省略号）。
    """
    left = max(0, start - radius)
    right = min(len(text), end + radius)
    return text[left:right]


def find_sentence(spans: List[Tuple[int, int]], position: int,
                  fallback: Tuple[int, int]) -> Tuple[int, int]:
    """找到包含指定下标的句子区间。

    Args:
        spans: 句子区间列表。
        position: 字符下标。
        fallback: 未命中任何区间时返回的兜底区间。

    Returns:
        句子区间 (start, end)。
    """
    for start, end in spans:
        if start <= position < end:
            return start, end
    # 命中词跨越了分隔符等极端情况：退化为就近取包含该位置的相邻区间
    return fallback


# ---------------------------------------------------------------------------
# 核心扫描
# ---------------------------------------------------------------------------
def _finding_record(
    rule: Dict[str, Any],
    matched_text: str,
    start: int,
    end: int,
    text: str,
    sentence_spans: List[Tuple[int, int]],
) -> Dict[str, Any]:
    """构造单条 finding 的完整记录（不含白名单字段）。

    Args:
        rule: 已编译的规则字典。
        matched_text: 命中的原文片段。
        start: 命中起始下标。
        end: 命中结束下标。
        text: 原文。
        sentence_spans: 句子区间列表。

    Returns:
        finding 字典。
    """
    line, column = locate_position(text, start)
    sent_start, sent_end = find_sentence(sentence_spans, start, (start, end))
    sentence = text[sent_start:sent_end].strip()

    return {
        "rule_id": rule["id"],
        "matched_text": matched_text,
        "start": start,
        "end": end,
        "line": line,
        "column": column,
        "severity": rule.get("severity", ""),
        "category": rule.get("category", ""),
        "basis": rule.get("basis", ""),
        "context_hint": rule.get("context_hint", ""),
        "default_replacement": rule.get("replacement", ""),
        "needs_semantic_review": bool(rule.get("needs_semantic_review", False)),
        "false_positive_note": rule.get("false_positive_note"),
        "sentence": sentence,
        "surrounding": build_surrounding(text, start, end),
        "whitelist_hits": [],
    }


def scan_text(
    text: str,
    rules: Optional[List[Dict[str, Any]]] = None,
    rules_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """扫描文本，召回候选违规词句并输出结构化结果。

    Args:
        text: 待扫描的直播话术原文。
        rules: 已加载的规则列表；为 None 时从规则库读取。
        rules_path: 规则库路径（rules 为 None 时生效）。

    Returns:
        结果字典，含 meta / summary / findings / likely_false_positives /
        source_text 五个部分。
    """
    raw_rules = rules if rules is not None else load_rules(rules_path)
    compiled_rules = compile_rules(raw_rules)

    sentence_spans = split_sentences(text)

    findings: List[Dict[str, Any]] = []
    false_positives: List[Dict[str, Any]] = []

    for rule in compiled_rules:
        pattern: Pattern[str] = rule["compiled"]
        for match in pattern.finditer(text):
            if match.end() <= match.start():
                continue
            record = _finding_record(
                rule=rule,
                matched_text=match.group(0),
                start=match.start(),
                end=match.end(),
                text=text,
                sentence_spans=sentence_spans,
            )
            # 白名单命中后校验：命中则打标并降级到疑似误伤区，不删除
            whitelist_reasons = check_whitelist(
                text, record["start"], record["end"], rule["id"])
            if whitelist_reasons:
                record["whitelist_hits"] = whitelist_reasons
                false_positives.append(record)
            else:
                findings.append(record)

    # 排序：按出现位置排序；同位置按严重档位（A → B → C）再按规则 ID，保证
    # 报告呈现顺序稳定、可复现。
    findings.sort(key=lambda item: (item["start"], item["end"],
                                    _severity_rank(item["severity"]), item["rule_id"]))
    false_positives.sort(key=lambda item: (item["start"], item["end"],
                                           _severity_rank(item["severity"]),
                                           item["rule_id"]))

    summary = _build_summary(findings, false_positives, compiled_rules)
    meta = {
        "tool": "live-script-compliance/scan.py",
        "version": "1.0.0",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": {
            "chars": len(text),
            "lines": text.count("\n") + 1,
            "sentences": len(sentence_spans),
        },
        "rules_loaded": len(raw_rules),
        "rules_compiled": len(compiled_rules),
        "rules_matched": len({item["rule_id"] for item in findings}
                              | {item["rule_id"] for item in false_positives}),
        "note": (
            "findings = 无白名单命中的高置信候选；"
            "likely_false_positives = 命中白名单、脚本层存疑的条目。"
            "两者均需模型层做语义裁决。"
        ),
    }

    return {
        "meta": meta,
        "summary": summary,
        "findings": findings,
        "likely_false_positives": false_positives,
        "source_text": text,
    }


def _severity_rank(severity: str) -> int:
    """把严重档位转成排序权重：A 最先，B 次之，C 最后。"""
    return {"A": 0, "B": 1, "C": 2}.get(severity, 9)


def _build_summary(findings: List[Dict[str, Any]],
                   false_positives: List[Dict[str, Any]],
                   compiled_rules: List[Dict[str, Any]]) -> Dict[str, Any]:
    """汇总统计信息。"""
    by_severity: Dict[str, int] = {"A": 0, "B": 0, "C": 0}
    by_category: Dict[str, int] = {}
    by_rule: Dict[str, int] = {}

    for item in findings:
        by_severity[item["severity"]] = by_severity.get(item["severity"], 0) + 1
        by_category[item["category"]] = by_category.get(item["category"], 0) + 1
        by_rule[item["rule_id"]] = by_rule.get(item["rule_id"], 0) + 1

    fp_by_rule: Dict[str, int] = {}
    for item in false_positives:
        fp_by_rule[item["rule_id"]] = fp_by_rule.get(item["rule_id"], 0) + 1

    return {
        "total_findings": len(findings),
        "total_likely_false_positives": len(false_positives),
        "rules_in_library": len(compiled_rules),
        "rules_triggered": len(by_rule),
        "by_severity": by_severity,
        "by_category": by_category,
        "by_rule": by_rule,
        "false_positives_by_rule": fp_by_rule,
        "needs_semantic_review": sum(
            1 for item in findings if item.get("needs_semantic_review")),
    }


# ---------------------------------------------------------------------------
# 命令行入口
# ---------------------------------------------------------------------------
def _read_input_text(args: argparse.Namespace) -> Tuple[str, str]:
    """读取输入文本，返回 (文本, 来源描述)。

    Raises:
        ValueError: 既没给文件也没给 --text，或同时给了两者。
    """
    if args.text is not None and args.input is not None:
        raise ValueError("--text 与输入文件二选一，不要同时使用")
    if args.text is not None:
        return args.text, "inline"
    if args.input is None:
        raise ValueError("必须提供输入文件路径或 --text 文本")
    path = Path(args.input)
    if not path.is_file():
        raise FileNotFoundError("输入文件不存在：{}".format(path))
    return path.read_text(encoding="utf-8"), str(path)


def _print_summary(result: Dict[str, Any]) -> None:
    """在终端打印人类可读的统计摘要。"""
    summary = result["summary"]
    meta = result["meta"]
    print("规则库：{} 条（成功编译 {} 条），触发 {} 条".format(
        meta["rules_loaded"], meta["rules_compiled"], meta["rules_matched"]))
    print("高置信候选 findings：{} 条（A={} B={} C={}）".format(
        summary["total_findings"],
        summary["by_severity"].get("A", 0),
        summary["by_severity"].get("B", 0),
        summary["by_severity"].get("C", 0)))
    print("疑似误伤 likely_false_positives：{} 条".format(
        summary["total_likely_false_positives"]))
    if summary["by_rule"]:
        print("命中规则分布：")
        for rule_id, count in sorted(summary["by_rule"].items(),
                                     key=lambda kv: (-kv[1], kv[0])):
            print("  {}  {} 条".format(rule_id, count))


def main(argv: Optional[List[str]] = None) -> int:
    """命令行入口。

    Returns:
        进程退出码：0 成功，1 发生错误。
    """
    parser = argparse.ArgumentParser(
        description="直播话术合规扫描器：召回候选违规词句并输出结构化 JSON。")
    parser.add_argument("input", nargs="?", help="输入的 UTF-8 文本文件路径")
    parser.add_argument("--text", help="直接传入待扫描的话术文本")
    parser.add_argument("-o", "--output", help="JSON 输出文件路径；缺省输出到标准输出")
    parser.add_argument("--rules", help="自定义规则库路径（默认 references/rules.json）")
    parser.add_argument("--print-summary", action="store_true",
                        help="额外在终端打印统计摘要")
    args = parser.parse_args(argv)

    try:
        text, source = _read_input_text(args)
        rules_path = Path(args.rules) if args.rules else None
        result = scan_text(text, rules_path=rules_path)
    except (ValueError, FileNotFoundError, json.JSONDecodeError) as exc:
        sys.stderr.write("[error] {}\n".format(exc))
        return 1

    result["meta"]["source"]["type"] = source
    payload = json.dumps(result, ensure_ascii=False, indent=2)

    if args.output:
        output_path = Path(args.output)
        if output_path.parent and not output_path.parent.exists():
            output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(payload, encoding="utf-8")
        print("扫描完成，结果已写入：{}（{} 条高置信 / {} 条疑似误伤）".format(
            output_path,
            result["summary"]["total_findings"],
            result["summary"]["total_likely_false_positives"]))
    else:
        print(payload)

    if args.print_summary:
        _print_summary(result)

    return 0


if __name__ == "__main__":
    sys.exit(main())
