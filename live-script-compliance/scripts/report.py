#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""直播话术合规体检 —— 自包含 HTML 报告生成器。

模块职责
--------
把扫描结果（``scan.py`` 产出的 findings JSON）渲染成一份可以直接发给商家看的
HTML 报告：左栏原文标红版，右栏逐条问题清单。

**本模块不做任何语义判断，也不做任何自动替换。**
标红范围完全由扫描结果给定；替换稿由模型层生成后通过 ``--revised-file``
注入报告，报告只负责呈现。

布局
----
* 双栏：左栏「原文标红版」，右栏「逐条问题清单」；
* 标红底色按 severity 区分：A 红 / B 橙 / C 灰蓝；
* 全文件使用 CSS 变量 + ``prefers-color-scheme`` 适配深色模式，深色下不会出现
  白底黑字看不清的情况；
* 中文字体栈 system-ui / PingFang SC / Microsoft YaHei，正文 14-15px，行高 1.7；
* 无外部依赖、无 CDN、无 emoji、无渐变/阴影/模糊。

用法
----
    python3 report.py --findings findings.json -o report.html
    python3 report.py --findings findings.json -o report.html \
        --revised-file 改写稿.txt --annotations 裁决.json

无第三方依赖，仅使用 Python 标准库。
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

__all__ = ["build_report", "main"]

# 严重档位说明文案（与规则库 severity_legend 一致）
SEVERITY_LABEL: Dict[str, str] = {
    "A": "A 法律红线",
    "B": "B 平台处罚",
    "C": "C 流量影响",
}

SEVERITY_DESC: Dict[str, str] = {
    "A": "市场监管可罚款 20 万-100 万元、吊销营业执照",
    "B": "平台断播、商品掉车、冻结佣金、关闭电商权限",
    "C": "限流、掉车、断播、隐性流量下滑",
}

# 标红底色的严重档位排序权重
SEVERITY_RANK: Dict[str, int] = {"A": 0, "B": 1, "C": 2}


# ---------------------------------------------------------------------------
# 标红区间计算
# ---------------------------------------------------------------------------
def build_segments(text: str,
                   findings: List[Dict[str, Any]]) -> List[Tuple[int, int, Optional[Dict[str, Any]]]]:
    """把可能互相重叠的命中区间切成互不重叠的片段。

    重叠区间的处理原则：取严重档位更高者作为该片段的标记来源；同档位取匹配
    区间更长者；再相同则按 rule_id 排序，保证结果稳定可复现。

    Args:
        text: 原文。
        findings: 参与标红的 finding 列表。

    Returns:
        片段列表 [(start, end, finding_or_None), ...]，区间互不重叠且连续覆盖全文。
    """
    intervals: List[Tuple[int, int, Dict[str, Any]]] = [
        (item["start"], item["end"], item)
        for item in findings
        if item.get("end", 0) > item.get("start", 0)
    ]
    if not intervals:
        return [(0, len(text), None)]

    boundaries = sorted({0, len(text)}
                        | {start for start, _, _ in intervals}
                        | {end for _, end, _ in intervals})

    raw: List[Tuple[int, int, Optional[Dict[str, Any]]]] = []
    for index in range(len(boundaries) - 1):
        seg_start, seg_end = boundaries[index], boundaries[index + 1]
        if seg_end <= seg_start:
            continue
        best: Optional[Dict[str, Any]] = None
        best_key: Optional[Tuple[int, int, str]] = None
        for int_start, int_end, item in intervals:
            if int_start <= seg_start and int_end >= seg_end:
                key = (
                    SEVERITY_RANK.get(item.get("severity", ""), 9),
                    -(int_end - int_start),
                    str(item.get("rule_id", "")),
                )
                if best_key is None or key < best_key:
                    best_key = key
                    best = item
        raw.append((seg_start, seg_end, best))

    # 合并相邻且来源相同的片段，减少 <mark> 碎片
    merged: List[Tuple[int, int, Optional[Dict[str, Any]]]] = []
    for seg_start, seg_end, item in raw:
        if (merged
                and merged[-1][2] is not None
                and item is not None
                and merged[-1][1] == seg_start
                and merged[-1][2].get("rule_id") == item.get("rule_id")):
            merged[-1] = (merged[-1][0], seg_end, merged[-1][2])
        else:
            merged.append((seg_start, seg_end, item))
    return merged


def render_marked_text(text: str,
                       findings: List[Dict[str, Any]],
                       extra_class: str = "") -> str:
    """把原文渲染为带 <mark> 的 HTML 片段。

    Args:
        text: 原文。
        findings: 参与标红的 finding 列表。
        extra_class: 额外附加到 <mark> 上的 class（用于疑似误伤的区分样式）。

    Returns:
        HTML 字符串（已转义）。
    """
    pieces: List[str] = []
    for seg_start, seg_end, item in build_segments(text, findings):
        chunk = html.escape(text[seg_start:seg_end])
        if item is None:
            pieces.append(chunk)
            continue
        severity = str(item.get("severity", "")).lower()
        classes = ["sev-" + severity if severity else "", extra_class]
        class_attr = " ".join(part for part in classes if part).strip()
        title = "{} {}｜{}".format(
            item.get("rule_id", ""),
            SEVERITY_LABEL.get(item.get("severity", ""), ""),
            item.get("matched_text", ""),
        )
        pieces.append(
            '<mark class="{cls_attr}" title="{title_attr}">{chunk}</mark>'.format(
                cls_attr=class_attr,
                title_attr=html.escape(title),
                chunk=chunk,
            )
        )
    return "".join(pieces)


# ---------------------------------------------------------------------------
# 各区块渲染
# ---------------------------------------------------------------------------
def render_header(summary: Dict[str, Any], meta: Dict[str, Any]) -> str:
    """报告头部：标题 + 统计概览。"""
    by_severity = summary.get("by_severity", {})
    tiles = [
        ("高置信候选", summary.get("total_findings", 0), ""),
        ("A 法律红线", by_severity.get("A", 0), "tile-a"),
        ("B 平台处罚", by_severity.get("B", 0), "tile-b"),
        ("C 流量影响", by_severity.get("C", 0), "tile-c"),
        ("疑似误伤", summary.get("total_likely_false_positives", 0), "tile-fp"),
    ]
    tile_html = "".join(
        '<div class="tile {cls}"><div class="tile-num">{num}</div>'
        '<div class="tile-label">{label}</div></div>'.format(
            cls=cls, num=num, label=html.escape(label))
        for label, num, cls in tiles
    )
    source = meta.get("source", {})
    meta_line = "规则库 {rules} 条 / 触发 {matched} 条 · 原文 {chars} 字 / {lines} 行".format(
        rules=meta.get("rules_loaded", "?"),
        matched=meta.get("rules_matched", "?"),
        chars=source.get("chars", "?"),
        lines=source.get("lines", "?"),
    )
    return (
        '<header class="report-head">'
        '<h1>直播话术合规体检报告</h1>'
        '<p class="sub">{meta}</p>'
        '<div class="tiles">{tiles}</div>'
        '<p class="disclaimer">本报告由规则引擎召回 + 人工语义裁决生成。'
        '「疑似误伤」条目是脚本层存疑项，须结合业务实际确认后再定稿。'
        '标注「须标识」的条目（如 AI 生成内容）属合规义务而非禁用词。</p>'
        '</header>'
    ).format(meta=html.escape(meta_line), tiles=tile_html)


def render_legend() -> str:
    """严重档位说明图例。"""
    rows = "".join(
        '<li><span class="badge badge-{sev}">{label}</span>'
        '<span class="legend-desc">{desc}</span></li>'.format(
            sev=sev.lower(),
            label=html.escape(SEVERITY_LABEL[sev]),
            desc=html.escape(SEVERITY_DESC[sev]),
        )
        for sev in ("A", "B", "C")
    )
    return '<ul class="legend">{}</ul>'.format(rows)


def render_finding_item(item: Dict[str, Any],
                        annotation: Optional[Dict[str, Any]] = None) -> str:
    """右栏单条问题卡片。"""
    severity = str(item.get("severity", "")).lower()
    badge = ('<span class="badge badge-{sev}">{label}</span>'.format(
        sev=severity,
        label=html.escape(SEVERITY_LABEL.get(item.get("severity", ""),
                                            item.get("severity", ""))),
    ))
    rid = '<span class="rid">{}</span>'.format(html.escape(str(item.get("rule_id", ""))))
    matched = '<code class="matched">{}</code>'.format(
        html.escape(str(item.get("matched_text", ""))))

    rows: List[str] = [
        ("所在句子", item.get("sentence", "")),
        ("违规依据", item.get("basis", "")),
        ("语义判定提示", item.get("context_hint", "")),
        ("建议替换", item.get("default_replacement", "")),
    ]
    if item.get("false_positive_note"):
        rows.append(("误伤说明", item["false_positive_note"]))

    kv = "".join(
        '<dt>{}</dt><dd>{}</dd>'.format(html.escape(key), html.escape(str(value)))
        for key, value in rows if value
    )

    tail = ""
    if annotation:
        verdict = html.escape(str(annotation.get("verdict", "")))
        # 字段名与 SKILL.md 定义的裁决契约保持一致：
        #   rewritten_sentence / reason_why_replace / reason_why_safe / note
        # 同时兼容旧字段名 reason / replacement，便于历史裁决文件继续可用。
        why_replace = annotation.get("reason_why_replace") or annotation.get("reason", "")
        why_safe = annotation.get("reason_why_safe", "")
        replacement = annotation.get("rewritten_sentence") or annotation.get("replacement", "")
        note = annotation.get("note", "")

        reasons = ""
        if why_replace:
            reasons += ('<div class="verdict-reason"><b>为什么这么替换</b>'
                        '<div>{why_replace}</div></div>').format(
                            why_replace=html.escape(str(why_replace)))
        if why_safe:
            reasons += ('<div class="verdict-reason"><b>替换后为什么没问题</b>'
                        '<div>{why_safe}</div></div>').format(
                            why_safe=html.escape(str(why_safe)))
        if note:
            reasons += ('<div class="verdict-reason"><b>补充说明</b>'
                        '<div>{note}</div></div>').format(
                            note=html.escape(str(note)))

        tail = (
            '<div class="verdict">'
            '<span class="verdict-tag">{verdict}</span>'
            '{reasons}'
            '{replacement_block}'
            '</div>'
        ).format(
            verdict=verdict,
            reasons=reasons,
            replacement_block=(
                '<div class="verdict-final">定稿替换：<code>{rep}</code></div>'.format(
                    rep=html.escape(str(replacement))) if replacement else ""),
        )

    needs_review = ""
    if item.get("needs_semantic_review"):
        needs_review = '<span class="chip chip-review">需语义复核</span>'

    return (
        '<article class="item sev-{sev}">'
        '<div class="item-head">{rid}{badge}<span class="loc">第 {line} 行</span>'
        '{needs}</div>'
        '<div class="item-match">{matched}</div>'
        '<dl class="kv">{kv}</dl>'
        '{tail}'
        '</article>'
    ).format(
        sev=severity,
        rid=rid,
        badge=badge,
        line=item.get("line", "?"),
        needs=needs_review,
        matched=matched,
        kv=kv,
        tail=tail,
    )


def render_fp_item(item: Dict[str, Any]) -> str:
    """疑似误伤条目的展示卡片。"""
    hits = item.get("whitelist_hits") or []
    hits_html = "".join(
        '<li>{}</li>'.format(html.escape(str(hit))) for hit in hits)
    return (
        '<article class="item item-fp">'
        '<div class="item-head">'
        '<span class="rid">{rid}</span>'
        '<span class="badge badge-fp">疑似误伤</span>'
        '<span class="loc">第 {line} 行</span>'
        '</div>'
        '<div class="item-match"><code class="matched">{matched}</code></div>'
        '<dl class="kv"><dt>所在句子</dt><dd>{sentence}</dd></dl>'
        '<div class="fp-reason"><div class="fp-title">脚本层存疑理由</div>'
        '<ul class="fp-list">{hits}</ul></div>'
        '</article>'
    ).format(
        rid=html.escape(str(item.get("rule_id", ""))),
        line=item.get("line", "?"),
        matched=html.escape(str(item.get("matched_text", ""))),
        sentence=html.escape(str(item.get("sentence", ""))),
        hits=hits_html,
    )


def _match_annotations(findings: List[Dict[str, Any]],
                       annotations: List[Dict[str, Any]]) -> Dict[int, Dict[str, Any]]:
    """把模型裁决结果按 (rule_id, matched_text) 匹配回 findings 下标。

    Args:
        findings: finding 列表。
        annotations: 裁决列表，每项含 rule_id / matched_text / verdict 等。

    Returns:
        {finding_index: annotation} 映射；未匹配上的裁决不生效。
    """
    buckets: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
    for annotation in annotations:
        key = (str(annotation.get("rule_id", "")), str(annotation.get("matched_text", "")))
        buckets.setdefault(key, []).append(annotation)

    used: Dict[Tuple[str, str], int] = {}
    mapping: Dict[int, Dict[str, Any]] = {}
    for index, item in enumerate(findings):
        key = (str(item.get("rule_id", "")), str(item.get("matched_text", "")))
        cursor = used.get(key, 0)
        pool = buckets.get(key, [])
        if cursor < len(pool):
            mapping[index] = pool[cursor]
            used[key] = cursor + 1
    return mapping


# ---------------------------------------------------------------------------
# 三条自检：把「不改变原义」从口号变成可执行检查
# ---------------------------------------------------------------------------
# 1) 残留风险 —— 用同一套规则库重扫改写句，仍命中 A 档即为残留
# 2) 数字漂移 —— 原句与改写句的数字集合比对，方向不对称
# 3) 销售要点丢失 —— 原句的价格/权益类关键词是否在改写句中保留

_NUM_PATTERN = re.compile(r"\d+(?:\.\d+)?")

# 权益类关键词：这些词承载具体的销售承诺，丢失即意味着卖点被削掉
_BENEFIT_WORDS = (
    "免费", "赠送", "赠品", "送", "保修", "质保", "包退", "包换", "包修",
    "优惠", "折扣", "特价", "直降", "立减", "补贴", "津贴",
    "名额", "库存", "限量", "限量版",
    "保修期", "质保期", "无理由", "包运", "包邮", "上门", "安装",
)


def _extract_numbers(sentence: str) -> List[str]:
    """提取句子中的数字（保留原文本形式，便于报告直接展示）。"""
    return _NUM_PATTERN.findall(sentence or "")


def _extract_benefits(sentence: str) -> List[str]:
    """提取句子中的权益类关键词（去重、保持出现顺序）。"""
    found: List[str] = []
    text = sentence or ""
    for word in _BENEFIT_WORDS:
        if word in text and word not in found:
            found.append(word)
    return found


def _rescan(rewritten: str) -> List[Dict[str, Any]]:
    """用同一套规则库重扫改写句，返回命中的 A 档规则。

    复用 scan.py 的扫描能力，保证自检与主扫描口径完全一致。
    scan.py 不依赖 report.py，因此不存在循环导入。
    """
    if not rewritten:
        return []
    try:
        import scan as _scan
    except ImportError:  # pragma: no cover - 仅在非标准调用路径触发
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        try:
            import scan as _scan
        except Exception:
            return []
    try:
        result = _scan.scan_text(rewritten)
    except Exception:
        return []
    return [item for item in result.get("findings", []) if item.get("severity") == "A"]


def run_self_checks(
    findings: List[Dict[str, Any]],
    annotations: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """对每条已裁决的违规项跑三条自检。

    Args:
        findings: 扫描出的高置信候选。
        annotations: 模型裁决结果。

    Returns:
        每条一个检查结果字典：
        {
          "rule_id": str,
          "matched_text": str,
          "residual": [{"rule_id","matched_text","basis"}],
          "number_missing": [...],   # 原句有、改写句无（可能是有意替换，需人工确认）
          "number_added": [...],     # 改写句有、原句无（一定是错）
          "benefits_lost": [...],    # 原句权益词在改写句中消失
          "benefits_kept": [...],    # 改写句仍保留的权益词
        }
    """
    annotation_map = _match_annotations(findings, annotations)
    results: List[Dict[str, Any]] = []

    for index, item in enumerate(findings):
        annotation = annotation_map.get(index)
        if not annotation:
            continue
        if annotation.get("verdict") != "violation":
            continue
        rewritten = annotation.get("rewritten_sentence") or ""
        original = item.get("sentence", "")

        original_nums = _extract_numbers(original)
        rewritten_nums = _extract_numbers(rewritten)
        missing = [n for n in original_nums if n not in rewritten_nums]
        added = [n for n in rewritten_nums if n not in original_nums]

        original_benefits = _extract_benefits(original)
        rewritten_benefits = _extract_benefits(rewritten)
        benefits_lost = [b for b in original_benefits if b not in rewritten_benefits]

        results.append({
            "rule_id": item.get("rule_id", ""),
            "matched_text": item.get("matched_text", ""),
            "residual": _rescan(rewritten),
            "number_missing": missing,
            "number_added": added,
            "benefits_lost": benefits_lost,
            "benefits_kept": rewritten_benefits,
            "original_sentence": original,
            "rewritten_sentence": rewritten,
        })

    return results


def render_self_check_section(checks: List[Dict[str, Any]]) -> str:
    """渲染自检区块。"""
    if not checks:
        return ""

    rows: List[str] = []
    for check in checks:
        residual = check.get("residual") or []
        missing = check.get("number_missing") or []
        added = check.get("number_added") or []
        lost = check.get("benefits_lost") or []

        # 三条判定
        if residual:
            residual_state, residual_detail = "risk", "；".join(
                "{}「{}」".format(r.get("rule_id", ""), r.get("matched_text", ""))
                for r in residual)
        else:
            residual_state, residual_detail = "pass", "改写句未残留 A 档违规"

        if added:
            num_state = "risk"
            num_detail = "多出 " + "、".join(added) + "（凭空新增，必须改）"
            if missing:
                num_detail += "；缺失 " + "、".join(missing) + "（可能是有意替换，需确认）"
        elif missing:
            num_state = "warn"
            num_detail = "缺失 " + "、".join(missing) + "（可能是有意替换，需确认）"
        else:
            num_state, num_detail = "pass", "数字集合一致"

        if lost:
            benefit_state = "risk"
            benefit_detail = "丢失 " + "、".join(lost)
            kept = check.get("benefits_kept") or []
            if kept:
                benefit_detail += "；仍保留 " + "、".join(kept)
        else:
            benefit_state, benefit_detail = "pass", "销售要点完整保留"

        for label, state, detail in (
            ("残留风险", residual_state, residual_detail),
            ("数字漂移", num_state, num_detail),
            ("销售要点", benefit_state, benefit_detail),
        ):
            badge = {"pass": "ok", "warn": "warn", "risk": "risk"}[state]
            label_text = {"pass": "通过", "warn": "需确认", "risk": "有风险"}[state]
            rows.append(
                '<tr class="sc-{state}">'
                '<td class="sc-check">{label}</td>'
                '<td class="sc-state"><span class="sc-badge sc-badge-{badge}">{label_text}</span></td>'
                '<td class="sc-detail">{detail}</td>'
                '</tr>'.format(
                    state=state, badge=badge, label=label,
                    label_text=label_text, detail=html.escape(detail)))

    # 汇总
    risk_count = sum(
        1 for c in checks
        if (c.get("residual") or c.get("number_added") or c.get("benefits_lost"))
    )
    warn_count = sum(
        1 for c in checks
        if not (c.get("residual") or c.get("number_added") or c.get("benefits_lost"))
        and c.get("number_missing")
    )
    summary = "共检查 {} 条改写句：有风险 {} 条，需确认 {} 条。".format(
        len(checks), risk_count, warn_count)

    return (
        '<section class="panel panel-wide">'
        '<h2>自检（不改变原义的可执行校验）</h2>'
        '<p class="panel-note">用同一套规则库重扫改写句，比对数字集合与销售要点。'
        '数字漂移为「方向不对称」设计：多出一定是错，缺失可能是有意替换掉违规表述。</p>'
        '<p class="sc-summary">{summary}</p>'
        '<table class="sc-table">'
        '<thead><tr><th>检查项</th><th>结论</th><th>明细</th></tr></thead>'
        '<tbody>{rows}</tbody>'
        '</table>'
        '</section>'
    ).format(summary=html.escape(summary), rows="".join(rows))



def build_report(
    text: str,
    findings: List[Dict[str, Any]],
    false_positives: Optional[List[Dict[str, Any]]] = None,
    revised_text: Optional[str] = None,
    annotations: Optional[List[Dict[str, Any]]] = None,
    meta: Optional[Dict[str, Any]] = None,
    summary: Optional[Dict[str, Any]] = None,
) -> str:
    """生成完整的自包含 HTML 报告。

    Args:
        text: 原文。
        findings: 高置信候选列表。
        false_positives: 疑似误伤列表（可选）。
        revised_text: 模型生成的替换稿全文（可选）。
        annotations: 模型逐条裁决结果（可选），元素含 rule_id / matched_text /
            verdict / reason / replacement。
        meta: 扫描元信息（可选）。
        summary: 扫描统计（可选）。

    Returns:
        HTML 字符串。
    """
    false_positives = false_positives or []
    annotations = annotations or []
    meta = meta or {}
    summary = summary or {}

    annotation_map = _match_annotations(findings, annotations)

    left_body = render_marked_text(text, findings)
    fp_body = render_marked_text(text, false_positives, extra_class="fp")

    items = "".join(
        render_finding_item(item, annotation_map.get(index))
        for index, item in enumerate(findings)
    ) or '<p class="empty">本次扫描未召回高置信候选违规词句。</p>'

    # 三条自检：用同一套规则库重扫改写句，比对数字与销售要点
    try:
        self_checks = run_self_checks(findings, annotations)
    except Exception:
        self_checks = []
    self_check_section = render_self_check_section(self_checks)

    fp_items = "".join(render_fp_item(item) for item in false_positives)
    fp_section = ""
    if false_positives:
        fp_section = (
            '<section class="panel panel-wide">'
            '<h2>疑似误伤（脚本层存疑，需业务确认）</h2>'
            '<p class="panel-note">以下条目命中了已知无害语境的白名单，脚本层不做删除，'
            '请结合真实业务情况确认：确认无害 → 保留原词；确认有害 → 按右栏依据改写。</p>'
            '<div class="cols-two">'
            '<div class="col"><h3>原文位置</h3><div class="textbox textbox-fp">{fp_body}</div></div>'
            '<div class="col"><h3>存疑清单</h3>{fp_items}</div>'
            '</div>'
            '</section>'
        ).format(fp_body=fp_body, fp_items=fp_items)

    revised_section = ""
    if revised_text:
        revised_section = (
            '<section class="panel panel-wide">'
            '<h2>合规改写稿（模型生成，待商家确认）</h2>'
            '<p class="panel-note">改写遵循「保留原义与推销力度」原则，'
            '每处改动理由见上方逐条问题清单。</p>'
            '<div class="textbox">{revised}</div>'
            '</section>'
        ).format(revised=html.escape(revised_text))

    head_meta = (
        '<meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<title>直播话术合规体检报告</title>'
    )

    return (
        '<!DOCTYPE html>\n<html lang="zh-CN">\n<head>\n{head}\n<style>\n{css}\n</style>\n'
        '</head>\n<body>\n<div class="wrap">\n{header}\n{legend}\n'
        '<div class="columns">'
        '<section class="panel"><h2>原文标红版</h2>'
        '<p class="panel-note">底色按风险档位区分：A 红 / B 橙 / C 灰蓝。'
        '点击高亮词可查看规则信息（悬停提示）。</p>'
        '<div class="textbox">{left}</div></section>'
        '<section class="panel"><h2>逐条问题清单</h2>'
        '<p class="panel-note">共 {count} 条高置信候选，按出现顺序排列。</p>'
        '{items}</section>'
        '</div>\n{fp_section}\n{self_check_section}\n{revised_section}\n'
        '</div>\n</body>\n</html>\n'
    ).format(
        head=head_meta,
        css=CSS,
        header=render_header(summary, meta),
        legend=render_legend(),
        left=left_body,
        count=len(findings),
        items=items,
        fp_section=fp_section,
        self_check_section=self_check_section,
        revised_section=revised_section,
    )


# ---------------------------------------------------------------------------
# 样式表（自包含，无外部依赖）
# ---------------------------------------------------------------------------
CSS = """
:root {
  color-scheme: light dark;
  --bg: #ffffff;
  --panel: #ffffff;
  --panel-soft: #f6f7f9;
  --fg: #1f2328;
  --fg-soft: #57606a;
  --fg-faint: #8c959f;
  --border: #d8dee4;
  --border-soft: #e8ecf0;
  --accent: #1f6feb;
  --mark-a-bg: #ffdcdc; --mark-a-fg: #8b1a1a; --mark-a-bd: #e39c9c;
  --mark-b-bg: #ffe8cd; --mark-b-fg: #8a4b08; --mark-b-bd: #e3b375;
  --mark-c-bg: #dce8f6; --mark-c-fg: #1b4570; --mark-c-bd: #9fbcdd;
  --fp-bg: #eef1f4; --fp-fg: #47525c; --fp-bd: #c6ced6;
    --sc-ok-bg: #12351f; --sc-ok-fg: #86e0a4; --sc-ok-bd: #2d6b41;
    --sc-warn-bg: #3d2f0c; --sc-warn-fg: #f0c96a; --sc-warn-bd: #6b5320;
    --sc-risk-bg: #4a1d1d; --sc-risk-fg: #f0a3a3; --sc-risk-bd: #7d3535;
  --sc-ok-bg: #dff3e4; --sc-ok-fg: #14532d; --sc-ok-bd: #9ad4ae;
  --sc-warn-bg: #fff2cc; --sc-warn-fg: #7a4d00; --sc-warn-bd: #e8c26a;
  --sc-risk-bg: #ffdcdc; --sc-risk-fg: #8b1a1a; --sc-risk-bd: #e39c9c;
}
@media (prefers-color-scheme: dark) {
  :root {
    --bg: #0e1116;
    --panel: #12171e;
    --panel-soft: #171d25;
    --fg: #e4e8ee;
    --fg-soft: #9aa5b1;
    --fg-faint: #6e7a87;
    --border: #2b333d;
    --border-soft: #222a33;
    --accent: #6ea8ff;
    --mark-a-bg: #4a1d1d; --mark-a-fg: #ffb3b3; --mark-a-bd: #7d3434;
    --mark-b-bg: #4a3317; --mark-a-fg: #ffb3b3; --mark-b-fg: #ffca85; --mark-b-bd: #7d5c2c;
    --mark-c-bg: #1d3348; --mark-c-fg: #a6c9ee; --mark-c-bd: #35536f;
    --fp-bg: #212832; --fp-fg: #9aa5b1; --fp-bd: #333d49;
  }
}
* { box-sizing: border-box; }
html, body { margin: 0; padding: 0; }
body {
  background: var(--bg);
  color: var(--fg);
  font-family: system-ui, -apple-system, "PingFang SC", "Microsoft YaHei",
               "Hiragino Sans GB", "Source Han Sans SC", sans-serif;
  font-size: 14.5px;
  line-height: 1.7;
  -webkit-font-smoothing: antialiased;
}
.wrap { max-width: 1440px; margin: 0 auto; padding: 28px 24px 56px; }
h1 { font-size: 21px; font-weight: 650; margin: 0 0 4px; letter-spacing: .2px; }
h2 { font-size: 15px; font-weight: 650; margin: 0 0 6px; letter-spacing: .2px; }
h3 { font-size: 13px; font-weight: 600; margin: 0 0 8px; color: var(--fg-soft); }
p { margin: 0 0 10px; }
.sub { color: var(--fg-soft); font-size: 13px; margin: 0 0 14px; }
.disclaimer {
  color: var(--fg-soft); font-size: 12.5px; margin: 12px 0 0;
  border-left: 3px solid var(--border); padding-left: 10px;
}
.report-head { margin-bottom: 16px; }
.tiles { display: flex; flex-wrap: wrap; gap: 10px; }
.tile {
  min-width: 96px; padding: 8px 14px; border: 1px solid var(--border);
  border-radius: 8px; background: var(--panel-soft);
}
.tile-num { font-size: 20px; font-weight: 650; line-height: 1.3; }
.tile-label { font-size: 12px; color: var(--fg-soft); }
.tile-a { border-left: 3px solid var(--mark-a-bd); }
.tile-b { border-left: 3px solid var(--mark-b-bd); }
.tile-c { border-left: 3px solid var(--mark-c-bd); }
.tile-fp { border-left: 3px solid var(--fp-bd); }
.legend {
  list-style: none; margin: 0 0 18px; padding: 0;
  display: flex; flex-wrap: wrap; gap: 8px 18px;
}
.legend li { display: flex; align-items: center; gap: 8px; font-size: 12.5px; }
.legend-desc { color: var(--fg-soft); }
.columns { display: grid; grid-template-columns: minmax(0, 1.05fr) minmax(0, 1fr); gap: 20px; align-items: start; }
.cols-two { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 18px; align-items: start; }
@media (max-width: 1080px) {
  .columns, .cols-two { grid-template-columns: minmax(0, 1fr); }
}
.panel {
  background: var(--panel); border: 1px solid var(--border);
  border-radius: 10px; padding: 16px 18px;
}
.panel-wide { margin-top: 20px; }
.panel-note { font-size: 12.5px; color: var(--fg-soft); margin: 0 0 10px; }
.textbox {
  background: var(--panel-soft); border: 1px solid var(--border-soft);
  border-radius: 8px; padding: 14px 16px;
  white-space: pre-wrap; word-break: break-word; overflow-wrap: anywhere;
  max-height: 640px; overflow-y: auto; font-size: 14.5px; line-height: 1.85;
}
.textbox-fp { border-style: dashed; }
mark {
  background: var(--mark-c-bg); color: var(--mark-c-fg);
  border-bottom: 2px solid var(--mark-c-bd);
  border-radius: 3px; padding: 0 2px;
}
mark.sev-a { background: var(--mark-a-bg); color: var(--mark-a-fg); border-bottom-color: var(--mark-a-bd); }
mark.sev-b { background: var(--mark-b-bg); color: var(--mark-b-fg); border-bottom-color: var(--mark-b-bd); }
mark.fp { background: var(--fp-bg); color: var(--fp-fg); border-bottom: 1px dashed var(--fp-bd); }
.item {
  border: 1px solid var(--border-soft); border-left: 3px solid var(--border);
  border-radius: 8px; padding: 12px 14px; margin-bottom: 12px;
}
.item:last-child { margin-bottom: 0; }
.item.sev-a { border-left-color: var(--mark-a-bd); }
.item.sev-b { border-left-color: var(--mark-b-bd); }
.item.sev-c { border-left-color: var(--mark-c-bd); }
.item-fp { border-left-color: var(--fp-bd); }
.item-head { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin-bottom: 6px; }
.rid { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 12.5px; font-weight: 650; }
.badge { font-size: 11.5px; padding: 1px 8px; border-radius: 999px; border: 1px solid transparent; white-space: nowrap; }
.badge-a { background: var(--mark-a-bg); color: var(--mark-a-fg); border-color: var(--mark-a-bd); }
.badge-b { background: var(--mark-b-bg); color: var(--mark-b-fg); border-color: var(--mark-b-bd); }
.badge-c { background: var(--mark-c-bg); color: var(--mark-c-fg); border-color: var(--mark-c-bd); }
.badge-fp { background: var(--fp-bg); color: var(--fp-fg); border-color: var(--fp-bd); }
.loc { font-size: 12px; color: var(--fg-faint); }
.chip { font-size: 11.5px; padding: 1px 8px; border-radius: 999px; border: 1px solid var(--border); color: var(--fg-soft); }
.item-match { margin-bottom: 4px; }
code.matched {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 13px; background: var(--panel-soft); border: 1px solid var(--border-soft);
  border-radius: 4px; padding: 1px 6px; overflow-wrap: anywhere;
}
.kv { display: grid; grid-template-columns: 84px minmax(0, 1fr); gap: 4px 12px; margin: 8px 0 0; }
.kv dt { font-size: 12.5px; color: var(--fg-soft); }
.kv dd { margin: 0; font-size: 13px; overflow-wrap: anywhere; }
.verdict { margin-top: 10px; border-top: 1px dashed var(--border); padding-top: 8px; }
.verdict-tag { font-size: 12px; font-weight: 650; color: var(--accent); }
.verdict-reason { font-size: 13px; color: var(--fg); margin-top: 2px; }
.verdict-final { font-size: 13px; margin-top: 4px; }
.fp-reason { margin-top: 8px; }
.fp-title { font-size: 12.5px; color: var(--fg-soft); margin-bottom: 2px; }
.fp-list { margin: 0; padding-left: 18px; font-size: 12.5px; color: var(--fg-soft); }
.fp-list li { margin-bottom: 2px; }
.empty { color: var(--fg-soft); font-size: 13px; }
/* 自检区 */
.sc-summary { margin: 8px 0 12px; font-size: 13px; color: var(--fg-soft); }
.sc-table {
  width: 100%; border-collapse: collapse; font-size: 13px; line-height: 1.6;
  border: 1px solid var(--border-soft); border-radius: 6px; overflow: hidden;
}
.sc-table thead th {
  text-align: left; padding: 8px 10px; background: var(--panel-soft);
  color: var(--fg-soft); font-weight: 600; font-size: 12px;
  border-bottom: 1px solid var(--border-soft); white-space: nowrap;
}
.sc-table td { padding: 8px 10px; border-bottom: 1px solid var(--border-soft); vertical-align: top; }
.sc-table tbody tr:last-child td { border-bottom: none; }
.sc-check { white-space: nowrap; font-weight: 600; color: var(--fg); }
.sc-state { white-space: nowrap; }
.sc-detail { color: var(--fg-soft); word-break: break-word; }
.sc-badge {
  display: inline-block; padding: 1px 8px; border-radius: 10px;
  font-size: 12px; font-weight: 600; border: 1px solid transparent;
}
.sc-badge-ok { background: var(--sc-ok-bg); color: var(--sc-ok-fg); border-color: var(--sc-ok-bd); }
.sc-badge-warn { background: var(--sc-warn-bg); color: var(--sc-warn-fg); border-color: var(--sc-warn-bd); }
.sc-badge-risk { background: var(--sc-risk-bg); color: var(--sc-risk-fg); border-color: var(--sc-risk-bd); }
tr.sc-risk td.sc-detail { color: var(--sc-risk-fg); }
tr.sc-warn td.sc-detail { color: var(--sc-warn-fg); }

"""


# ---------------------------------------------------------------------------
# 命令行入口
# ---------------------------------------------------------------------------
def main(argv: Optional[List[str]] = None) -> int:
    """命令行入口。

    Returns:
        进程退出码：0 成功，1 发生错误。
    """
    parser = argparse.ArgumentParser(
        description="把扫描结果渲染成自包含的 HTML 合规报告。")
    parser.add_argument("--findings", required=True, help="scan.py 产出的 JSON 路径")
    parser.add_argument("-o", "--output", default="compliance-report.html",
                        help="HTML 输出路径")
    parser.add_argument("--text-file", help="原文文件；缺省使用 findings JSON 内嵌的 source_text")
    parser.add_argument("--revised-file", help="模型生成的合规改写稿（可选）")
    parser.add_argument("--annotations", help="模型逐条裁决 JSON（可选）")
    args = parser.parse_args(argv)

    findings_path = Path(args.findings)
    if not findings_path.is_file():
        sys.stderr.write("[error] findings 文件不存在：{}\n".format(findings_path))
        return 1
    try:
        payload = json.loads(findings_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        sys.stderr.write("[error] findings JSON 解析失败：{}\n".format(exc))
        return 1

    if args.text_file:
        text = Path(args.text_file).read_text(encoding="utf-8")
    else:
        text = payload.get("source_text", "")

    annotations: List[Dict[str, Any]] = []
    if args.annotations:
        annotation_path = Path(args.annotations)
        if not annotation_path.is_file():
            sys.stderr.write("[error] annotations 文件不存在：{}\n".format(annotation_path))
            return 1
        raw_annotations = json.loads(annotation_path.read_text(encoding="utf-8"))
        if isinstance(raw_annotations, dict):
            raw_annotations = raw_annotations.get("annotations", [])
        annotations = raw_annotations

    revised_text = None
    if args.revised_file:
        revised_text = Path(args.revised_file).read_text(encoding="utf-8")

    html_output = build_report(
        text=text,
        findings=payload.get("findings", []),
        false_positives=payload.get("likely_false_positives", []),
        revised_text=revised_text,
        annotations=annotations,
        meta=payload.get("meta", {}),
        summary=payload.get("summary", {}),
    )

    output_path = Path(args.output)
    if output_path.parent and not output_path.parent.exists():
        output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(html_output, encoding="utf-8")
    print("报告已生成：{}".format(output_path))
    return 0


if __name__ == "__main__":
    sys.exit(main())
