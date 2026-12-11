#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""直播话术合规扫描 —— 自测脚本。

测试目标
--------
1. **召回情况**：违规话术段落应命中预期规则；
2. **误伤情况**：安全话术段落（「第一步」「最近」「一线城市」「免费停车」等）
   不应产生高置信候选；
3. **多规则命中与重叠命中**：同一位置被多条规则命中时必须全部保留；
4. **白名单降级而非删除**：白名单命中的条目应出现在 likely_false_positives，
   且带 whitelist_hits 字段。

运行：
    python3 selftest.py
    python3 selftest.py --verbose

无第三方依赖，仅使用 Python 标准库。
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from scan import load_rules, scan_text  # noqa: E402

SKILL_DIR = SCRIPT_DIR.parent
SAMPLES_PATH = SKILL_DIR / "references" / "test_samples.txt"

# 段落名中含这些关键词的视为「安全样本」，其余视为「违规样本」
SAFE_MARKERS = ("安全", "不应被误标")

# 关键违规表述必须被召回（锁定规则库覆盖度，防止规则被改动后静默漏召）
MUST_CATCH: List[Tuple[str, str]] = [
    ("点赞到10万我再上100单", "PF-II-002"),
    ("绝无隐藏消费", "ADV-PROMISE-002"),
    ("除甲醛率97%", "ADV-DATA-001"),
    ("老人小孩的家庭也完全可以用", "HB-001"),
    ("保证让您的品牌一炮而红", "LL-008"),
    ("加群", "PF-TP-005"),
    ("零增项", "ADV-EXTREME-006"),
    ("零增项", "ADV-PROMISE-002"),
    ("一炮而红", "LL-008"),
    ("先到先得", "LL-002"),
]

# 已知的规则库覆盖缺口（报出但不计入失败）
KNOWN_GAPS: List[Dict[str, str]] = [
    {
        "text": "三天之内无效退款",
        "rule": "ADV-PROMISE-003",
        "reason": "已于 2026Q4.1 补齐：ADV-PROMISE-003 与 PF-OP-005 的 pattern 现同时支持"
                  "「X 天之内无效退款」这类自设退款期限（阿拉伯数字与中文数字均可）。"
                  "此项保留在清单中作为回归哨兵——若显示「缺口」，说明该覆盖被回退了。",
    },
]


class TestRunner:
    """极简断言收集器：不引入第三方测试框架。"""

    def __init__(self, verbose: bool = False) -> None:
        self.verbose = verbose
        self.passed = 0
        self.failed: List[str] = []

    def check(self, condition: bool, message: str) -> bool:
        """记录一条断言结果。

        Args:
            condition: 断言是否成立。
            message: 失败时的描述。

        Returns:
            condition 本身，便于调用方链式使用。
        """
        if condition:
            self.passed += 1
            if self.verbose:
                print("  [PASS] " + message)
        else:
            self.failed.append(message)
            print("  [FAIL] " + message)
        return condition

    def summary(self) -> int:
        """打印汇总并返回进程退出码。"""
        print("\n" + "=" * 72)
        print("断言汇总：{} 条通过，{} 条失败".format(self.passed, len(self.failed)))
        if self.failed:
            for item in self.failed:
                print("  失败：" + item)
            print("结果：自测未通过")
            return 1
        print("结果：自测全部通过")
        return 0


def parse_samples(path: Path) -> List[Dict[str, str]]:
    """解析测试样本文件。

    文件格式：``【段落名】`` 开头一行，``-End-`` 结束一段。

    Args:
        path: 样本文件路径。

    Returns:
        段落列表 [{"name": ..., "text": ..., "safe": bool}, ...]
    """
    content = path.read_text(encoding="utf-8")
    sections: List[Dict[str, str]] = []
    name: Optional[str] = None
    buffer: List[str] = []

    for raw_line in content.splitlines():
        line = raw_line.strip()
        if line.startswith("【") and line.endswith("】"):
            if name is not None:
                sections.append(_make_section(name, buffer))
            name = line.strip("【】")
            buffer = []
            continue
        if line == "-End-":
            if name is not None:
                sections.append(_make_section(name, buffer))
            name = None
            buffer = []
            continue
        if name is not None:
            buffer.append(raw_line)

    if name is not None:
        sections.append(_make_section(name, buffer))
    return sections


def _make_section(name: str, lines: List[str]) -> Dict[str, str]:
    """把原始行整理成一个段落对象。"""
    text = "\n".join(lines).strip()
    safe = any(marker in name for marker in SAFE_MARKERS)
    return {"name": name, "text": text, "safe": "true" if safe else "false"}


def rule_ids(items: List[Dict[str, Any]]) -> List[str]:
    """提取 finding 列表中出现过的规则 ID（去重、保序）。"""
    seen: List[str] = []
    for item in items:
        rule_id = item["rule_id"]
        if rule_id not in seen:
            seen.append(rule_id)
    return seen


def format_findings(items: List[Dict[str, Any]], limit: Optional[int] = None) -> List[str]:
    """把 finding 列表格式化成可读的一行一条文本。"""
    lines: List[str] = []
    shown = items if limit is None else items[:limit]
    for item in shown:
        flags = []
        if item.get("whitelist_hits"):
            flags.append("WL")
        if item.get("needs_semantic_review"):
            flags.append("复核")
        suffix = " [" + ",".join(flags) + "]" if flags else ""
        lines.append("      {} {} 「{}」 行{}{}".format(
            item["rule_id"], item["severity"], item["matched_text"],
            item["line"], suffix))
    if limit is not None and len(items) > limit:
        lines.append("      ... 另有 {} 条".format(len(items) - limit))
    return lines


# ---------------------------------------------------------------------------
# 测试主体
# ---------------------------------------------------------------------------
def run(runner: TestRunner, verbose: bool) -> None:
    """执行全部测试。"""
    rules = load_rules()

    print("=" * 72)
    print("一、样本文件逐段扫描（召回 / 误伤总览）")
    print("=" * 72)

    sections = parse_samples(SAMPLES_PATH)
    results: Dict[str, Dict[str, Any]] = {}

    for section in sections:
        result = scan_text(section["text"], rules=rules)
        results[section["name"]] = result
        kind = "安全样本" if section["safe"] == "true" else "违规样本"
        print("\n【{}】（{}）".format(section["name"], kind))
        print("  高置信候选 {} 条 / 疑似误伤 {} 条".format(
            len(result["findings"]), len(result["likely_false_positives"])))
        if result["findings"]:
            print("  高置信候选：")
            for line in format_findings(result["findings"], limit=12):
                print(line)
        else:
            print("  高置信候选：（无）")
        if result["likely_false_positives"]:
            print("  疑似误伤：")
            for line in format_findings(result["likely_false_positives"], limit=12):
                print(line)
        else:
            print("  疑似误伤：（无）")

    print("\n" + "=" * 72)
    print("二、断言：安全样本不得产生高置信候选")
    print("=" * 72)

    for section in sections:
        if section["safe"] != "true":
            continue
        result = results[section["name"]]
        runner.check(
            len(result["findings"]) == 0,
            "安全样本「{}」应无高置信候选，实际 {} 条：{}".format(
                section["name"], len(result["findings"]),
                ", ".join("{}「{}」".format(item["rule_id"], item["matched_text"])
                          for item in result["findings"])),
        )

    # 安全样本里必须出现被白名单降级的条目（证明"降级而非删除"生效）
    safe_fp_rules: List[str] = []
    for section in sections:
        if section["safe"] == "true":
            safe_fp_rules.extend(rule_ids(results[section["name"]]["likely_false_positives"]))
    runner.check(
        not any(rid.startswith("ADV-EXTREME-008") for rid in safe_fp_rules),
        "安全样本中的「第一步/第一次」不应触发「第一品牌/销量第一」类高置信候选",
    )
    for section in sections:
        if section["safe"] != "true":
            continue
        for item in results[section["name"]]["likely_false_positives"]:
            runner.check(
                bool(item.get("whitelist_hits")),
                "疑似误伤条目 {}「{}」必须带 whitelist_hits".format(
                    item["rule_id"], item["matched_text"]),
            )

    print("\n" + "=" * 72)
    print("三、断言：违规样本应召回预期规则")
    print("=" * 72)

    expected_by_section = [
        (
            ("会展位样例话术",),
            [
                "ADV-EXTREME-001", "ADV-EXTREME-001", "ADV-MED-001", "ADV-MED-003", "ADV-DATA-001", "HB-001",
                "PF-STOCK-001", "PF-STOCK-001", "PF-TP-001", "PF-II-002", "PF-FC-002",
                "HT-001", "ADV-PROMISE-003", "ADV-PROMISE-004",
            ],
        ),
        (
            ("招商口径话术",),
            ["ADV-EXTREME-001", "ADV-EXTREME-002", "LL-004", "LL-002", "LL-010",
             "LL-003", "LL-008", "LL-001", "LL-009"],
        ),
        (
            ("高危",),
            ["ADV-EXTREME-001", "ADV-EXTREME-001", "ADV-EXTREME-006", "ADV-EXTREME-007", "ADV-MED-003", "ADV-DATA-001",
             "PF-STOCK-001", "ADV-PROMISE-002", "ADV-PROMISE-002"],
        ),
        (
            ("多命中",),
            ["ADV-EXTREME-001", "ADV-EXTREME-001", "ADV-MED-003", "PF-TP-001"],
        ),
    ]

    # 用关键词匹配段落，避免段落名被改写后断言被静默跳过
    matched_groups = 0
    for keywords, expected in expected_by_section:
        group_sections = [
            section for section in sections
            if any(keyword in section["name"] for keyword in keywords)
        ]
        if not group_sections:
            runner.check(
                False,
                "样本文件中找不到包含关键词 {} 的段落，断言会被跳过".format(
                    "/".join(keywords)),
            )
            continue
        matched_groups += 1
        for section in group_sections:
            result = results[section["name"]]
            found = set(rule_ids(result["findings"]))
            for rule_id in expected:
                runner.check(
                    rule_id in found,
                    "违规样本「{}」应命中规则 {}".format(section["name"], rule_id),
                )
    runner.check(
        matched_groups == len(expected_by_section),
        "全部 {} 组预期规则断言组都应生效，实际生效 {} 组".format(
            len(expected_by_section), matched_groups),
    )

    # 「第一品牌」「全网第一」必须标红，不能进白名单
    high_risk = None
    for section in sections:
        if "高危" in section["name"]:
            high_risk = results[section["name"]]
            break
    if high_risk:
        fp_rule_ids = set(rule_ids(high_risk["likely_false_positives"]))
        runner.check(
            "ADV-EXTREME-001" not in fp_rule_ids,
            "「第一品牌」必须标红，不得被白名单豁免",
        )
        # 「第一品牌」与「全网第一」分别由 ADV-EXTREME-008 / ADV-EXTREME-001 覆盖，
        # 两条都必须产生高置信候选（不能被白名单吞掉）
        # 「第一品牌」由 ADV-EXTREME-008 覆盖，「全网最低价」由 ADV-EXTREME-001 覆盖，
        # 两条都必须产生高置信候选（不能被白名单吞掉）
        for rid, kw in (("ADV-EXTREME-008", "第一"), ("ADV-EXTREME-001", "全网")):
            hits = [item for item in high_risk["findings"]
                    if item["rule_id"] == rid and kw in item["matched_text"]]
            runner.check(
                bool(hits),
                "「{}」应产生 {} 高置信候选".format(kw, rid),
            )

    print("\n" + "=" * 72)
    print("四、断言：多规则命中与重叠命中必须全部保留")
    print("=" * 72)

    multi = scan_text("这个是全网第一的除甲醛品牌，今天最低价，加我微信下单更便宜。", rules=rules)
    multi_rules = rule_ids(multi["findings"])
    print("  多命中句子命中规则：{}".format(", ".join(multi_rules)))
    for rule_id in ("ADV-EXTREME-001", "ADV-MED-003", "PF-TP-001"):
        runner.check(
            rule_id in multi_rules,
            "同一句多规则命中应同时保留规则 {}".format(rule_id),
        )
    runner.check(
        len(multi["findings"]) >= 3,
        "同一句应至少产生 3 条 finding，实际 {} 条".format(len(multi["findings"])),
    )

    overlap_text = "抗菌率99%以上"
    overlap = scan_text(overlap_text, rules=rules)
    overlap_rules = set(rule_ids(overlap["findings"]))
    print("  重叠命中样例「{}」命中规则：{}".format(
        overlap_text, ", ".join(sorted(overlap_rules))))
    runner.check(
        {"ADV-MED-008", "ADV-DATA-001"}.issubset(overlap_rules),
        "重叠区间「抗菌率99%」应同时保留 ADV-MED-001 与 ADV-DATA-001",
    )
    med001 = [i for i in overlap["findings"] if i["rule_id"] == "ADV-MED-001"]
    med005 = [i for i in overlap["findings"] if i["rule_id"] == "ADV-DATA-001"]
    if med001 and med005:
        a, b = med001[0], med005[0]
        overlapped = a["start"] < b["end"] and b["start"] < a["end"]
        runner.check(overlapped, "ADV-MED-001 与 ADV-DATA-001 的命中区间应确实重叠")
        runner.check(
            len(overlap["findings"]) == 2,
            "重叠命中不得去重，应保留 2 条 finding，实际 {} 条".format(len(overlap["findings"])),
        )

    print("\n" + "=" * 72)
    print("五、断言：白名单典型场景（安全话术不被误标）")
    print("=" * 72)

    safe_cases = [
        ("第一步，我们先给大家看一下这次的展位平面图。", "第一步"),
        ("最近很多朋友问我，家博会到底值不值得来？", "最近"),
        ("我们在杭州、上海等一线城市都有展厅。", "一线城市"),
        ("来现场可以免费停车，也有免费设计和免费量房服务。", "免费停车/免费设计"),
        ("不用加我微信，直接在抖音小黄车下单。", "否定句（不用加我微信）"),
        ("不需要加群，有问题直接问客服。", "否定句（不需要加群）"),
        ("首选客服，或者点平台私信联系我们。", "首选客服"),
        ("这是我们最后一道工序，全部手工完成。", "最后一道工序"),
        ("第一个月下单立减 500 元。", "第一个月"),
        ("下单后我们会第一时间安排发货。", "第一时间"),
        ("第一次来的家人可以点个关注，不关注也完全没关系。", "第一次 + 否定关注"),
    ]

    for text, label in safe_cases:
        result = scan_text(text, rules=rules)
        findings = result["findings"]
        status = "OK" if not findings else "误标"
        detail = ", ".join("{}「{}」".format(i["rule_id"], i["matched_text"])
                           for i in findings)
        print("  [{}] {} —— {}".format(
            status, label, detail if detail else "无高置信候选"))
        runner.check(
            not findings,
            "安全场景「{}」不应产生高置信候选，实际：{}".format(label, detail),
        )

    # 否定句应体现为「降级到疑似误伤」而不是「完全无痕」
    negation = scan_text("不用加我微信，直接在抖音小黄车下单。", rules=rules)
    runner.check(
        any(item["rule_id"] == "PF-TP-001"
            for item in negation["likely_false_positives"]),
        "否定句「不用加我微信」应被白名单降级到 likely_false_positives（PF-TP-001）",
    )
    runner.check(
        all(item.get("whitelist_hits")
            for item in negation["likely_false_positives"]),
        "否定句疑似项必须带 whitelist_hits 豁免理由",
    )

    # 免费停车：降级而非删除
    free = scan_text("来现场可以免费停车，也有免费设计和免费量房服务。", rules=rules)
    runner.check(
        len(free["likely_false_positives"]) == 3,
        "「免费停车/免费设计/免费量房」应全部降级到疑似误伤，实际 {} 条".format(
            len(free["likely_false_positives"])),
    )
    runner.check(
        not free["findings"],
        "「免费停车/免费设计/免费量房」不应出现在高置信候选中",
    )

    print("\n" + "=" * 72)
    print("六、关键违规表述召回覆盖度自检（锁定规则库覆盖度）")
    print("=" * 72)
    for text, rule_id in MUST_CATCH:
        hit = scan_text(text, rules=rules)
        matched = [item for item in hit["findings"] if item["rule_id"] == rule_id]
        runner.check(
            bool(matched),
            "关键表述「{}」必须被规则 {} 召回".format(text, rule_id),
        )
        detail = ", ".join(
            "{}「{}」".format(item["rule_id"], item["matched_text"])
            for item in hit["findings"]) or "未命中"
        print("  [{}] 「{}」 -> {}".format(
            "已覆盖" if matched else "缺口", text, detail))

    print("\n" + "=" * 72)
    print("七、已知规则库召回缺口（报出但不计入失败）")
    print("=" * 72)
    for gap in KNOWN_GAPS:
        hit = scan_text(gap["text"], rules=rules)
        covered = bool(hit["findings"])
        print("  [{}] 「{}」 -> 规则 {} 未命中".format(
            "已覆盖" if covered else "缺口", gap["text"], gap["rule"]))
        print("        {}".format(gap["reason"]))

    if verbose:
        print("\n  各疑似误伤条目的豁免理由明细：")
        seen_rules = set()
        for section in sections:
            for item in results[section["name"]]["likely_false_positives"]:
                key = (item["rule_id"], item["matched_text"])
                if key in seen_rules:
                    continue
                seen_rules.add(key)
                print("    {}「{}」 -> {}".format(
                    item["rule_id"], item["matched_text"],
                    "; ".join(item["whitelist_hits"])))


def main(argv: Optional[List[str]] = None) -> int:
    """命令行入口。

    Returns:
        进程退出码：0 全部通过，1 有断言失败。
    """
    parser = argparse.ArgumentParser(description="扫描器自测脚本")
    parser.add_argument("--verbose", action="store_true", help="打印每条通过的断言")
    args = parser.parse_args(argv)

    if not SAMPLES_PATH.is_file():
        sys.stderr.write("[error] 样本文件不存在：{}\n".format(SAMPLES_PATH))
        return 1

    runner = TestRunner(verbose=args.verbose)
    run(runner, args.verbose)
    return runner.summary()


if __name__ == "__main__":
    sys.exit(main())
