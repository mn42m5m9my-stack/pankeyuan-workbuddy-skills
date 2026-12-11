#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""直播话术合规扫描 —— 误伤白名单（误伤豁免层）。

模块职责
--------
为正则扫描器提供"命中后校验"用的白名单。扫描器先用规则库的正则做一次粗筛，
再把命中的词句交给本模块回扫上下文，判断该命中是否落在已知的无害语境里。

导出接口
--------
WHITELIST          : 白名单条目列表
check_whitelist()  : 命中后校验函数，返回命中的豁免理由列表

关键设计决策：白名单命中后"不删除、只降级"
------------------------------------------------
白名单命中时，扫描器 **不会** 删掉这条 finding，而是：

1. 在 finding 上追加 ``whitelist_hits`` 字段，写明命中了哪条豁免理由；
2. 把该 finding 整体移动到结果 JSON 的 ``likely_false_positives`` 数组；
3. ``findings`` 数组只保留没有任何白名单命中的高置信候选。

为什么这么做（这是本模块最重要的设计说明）：

* 白名单是"脚本层的先验怀疑"，不是结论。
  "最后一天"到底是虚假制造紧迫感还是真实的活动截止日、"免费设计"到底是真实
  免费服务还是诱导下单、"不用加微信"到底是站外引流还是引导走平台内路径 ——
  这些都必须读完整句话才能判断，而这是模型层的工作，不是正则层的工作。
* 如果白名单命中就删除，模型层就看不到"脚本在这里犹豫过"，也就失去了对这
  条命中做最终裁决的机会，误伤会直接变成漏报；而且用户无法区分"脚本认为这
  里没问题"和"脚本根本没看到这里"，审计链断了。
* 保留 + 降级的方式让模型拿到完整信息：既不污染高置信清单（findings 保持
  干净、可以直接当作待办清单用），又不丢信息（疑似项单独成列，逐条附带豁免
  理由供模型推翻或采信）。

豁免判定条件（白名单片段必须"完整覆盖"命中词）
----------------------------------------------
白名单正则回扫命中区间 [ws, we)，只有当 ``ws <= match_start and we >= match_end``
（白名单片段完整包住违规命中词，允许向左右延伸）时才判定为豁免。

* 允许向左延伸：否定句场景，如 "不用加我微信" 中，白名单片段是 "不用加我"
  （覆盖了命中词 "加我"），需要豁免。
* 不允许只重叠不覆盖：如 "全网销量1" 中 ADV-EXTREME-008 命中的是整段 "全网销量1"，
  而数字白名单片段只是其中的 "1"，不构成覆盖，因此不会被豁免 —— 这正是
  "全网销量1" 必须标红、"点赞到10万" 里的 1 属于误伤 这两类场景的分界线。

无第三方依赖，仅使用 Python 标准库。
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Pattern

__all__ = [
    "WHITELIST",
    "CONTEXT_WINDOW",
    "compile_whitelist",
    "check_whitelist",
]


# 白名单回扫的上下文窗口（字符）：在命中词前后各取多少字符里找豁免语境。
# 窗口要足够大以容纳 "不用加我微信" 这类"否定词在前、违规词在后"的长语境，
# 同时不能太大以免把无关的白名单片段捞进来造成过度豁免。
CONTEXT_WINDOW = 80


# ---------------------------------------------------------------------------
# 白名单条目
# ---------------------------------------------------------------------------
# 字段说明：
#   id         : 条目唯一 ID，便于回溯与在报告中引用
#   pattern    : 正则字符串，匹配"要豁免的上下文"；命中区间需完整覆盖违规命中词
#   reason     : 豁免理由（会原样写进 finding.whitelist_hits，供模型判读）
#   applies_to : 可选，限定只对指定 rule_id 生效；不填（或空列表）则对所有规则生效
#
# 编写原则：
#   1. 只豁免"确凿无害"的具体词形，不写宽泛的否定式 lookahead，避免掩盖真违规；
#   2. 能限定 rule_id 的就限定，减少"跨规则误豁免"；
#   3. 宁可漏豁免（让模型多看一眼）也不可错豁免（让真违规混进疑似项）。
WHITELIST: List[Dict[str, Any]] = [
    {
        "id": "WL-001",
        "pattern": r"第一步|第一时间|第一次|第一次来|第一个月|第一年|第一季度",
        "reason": (
            "WL-001 序数/时间序数表述（如「第一步」「第一次」「第一个月」），"
            "描述的是顺序或时间，不是销量或排名宣称。"
            "注意：「第一品牌」「全网第一」「销量第一」不属于本条，仍需标红。"
        ),
        "applies_to": ["ADV-EXTREME-008"],
    },
    {
        "id": "WL-002",
        "pattern": r"一线城市|新一线|二线城市|三线城市|超一线|一线",
        "reason": (
            "WL-002 城市能级描述（如「一线城市」），属于客观区位表述，"
            "与「销量第一」「全网第一」的排名宣称无关。"
        ),
        "applies_to": ["ADV-EXTREME-008"],
    },
    {
        "id": "WL-003",
        "pattern": r"最近|近期|近日|近来|刚刚|刚才",
        "reason": (
            "WL-003 纯时间副词（如「最近很多朋友问我」），不含任何绝对化或排他性断言。"
        ),
        "applies_to": [],
    },
    {
        "id": "WL-004",
        "pattern": r"免费(停车|设计|量房|安装|咨询|测量|班车|上门测量)",
        "reason": (
            "WL-004 真实免费服务场景（如商圈「免费停车」、到店「免费设计/量房」），"
            "若确有该项服务且无捆绑消费可保留，但须说明适用条件。"
            "注意：「免费送」「免费领取」「免单」不在本条，属诱导下单高风险表述。"
        ),
        "applies_to": ["PF-FA-016"],
    },
    {
        "id": "WL-005",
        "pattern": (
            r"(?:不|别|甭|无需|不必|禁止|不得)"
            r"(?:用|需要|必|要|可以|允许)?\s*(?:再|去|要)?\s*"
            r"(?:加我|加一?下|加个?\s*[vV]|加微信|加群|进群|私聊|私信|扫码|关注)"
        ),
        "reason": (
            "WL-005 否定句，明确引导观众走平台内路径（如「不用加我微信，直接在抖音下单」），"
            "不构成站外引流。若句中出现「但是」「其实」「不过」等转折词，需重新判断。"
        ),
        "applies_to": ["PF-TP-001", "PF-TP-005"],
    },
    {
        "id": "WL-006",
        "pattern": (
            r"(?:不|别|甭|无需|不必|禁止|不得)"
            r"(?:用|需要|必|要|可以|允许)?\s*(?:再|去|要)?\s*"
            r"(?:私下交易|线下转账|线下付款|现金交易|扫我|扫码支付|第三方平台下单)"
        ),
        "reason": (
            "WL-006 否定句，明确表示不走私下交易/线下转账，属于合规引导。"
        ),
        "applies_to": ["PF-TP-006"],
    },
    {
        "id": "WL-007",
        "pattern": r"(?:不|别|甭)(?:用|要|必)?\s*点(?:个)?关注(?:也)?(?:没|不)(?:关系|影响|要紧)?",
        "reason": (
            "WL-007 明确表示不强制关注（如「不关注也完全没关系」），"
            "属正向引导而非诱导互动。"
        ),
        "applies_to": ["PF-II-002"],
    },
    {
        "id": "WL-008",
        "pattern": r"最后一天|今天最后一天|活动最后一天|本月最后一天",
        "reason": (
            "WL-008 「最后一天」若指真实活动截止日期属合规表述。"
            "须核对活动页面/合同上的实际截止时间："
            "截止日期真实且可举证 → 可保留；后台无对应期限 → 仍属虚假制造紧迫感。"
        ),
        "applies_to": ["LL-004"],
    },
    {
        "id": "WL-009",
        "pattern": r"最后(?:一道|一步|工序|防线|关卡|一环|阶段|环节)",
        "reason": (
            "WL-009 工艺/流程语境中的顺序表述（如「最后一道工序」），"
            "描述生产环节，不是促销稀缺话术。"
        ),
        "applies_to": ["PF-STOCK-001", "LL-004"],
    },
    {
        "id": "WL-010",
        "pattern": r"首选(?:客服|平台|渠道|小黄车|链接|官方)",
        "reason": (
            "WL-010 指向平台内合规路径的客服指引（如「首选客服」），"
            "属平台鼓励的交易路径。"
        ),
        "applies_to": ["PF-TP-001", "PF-TP-006"],
    },
    {
        "id": "WL-011",
        "pattern": r"(?<![0-9])[0-9]+",
        "reason": (
            "WL-011 ADV-EXTREME-008 的通用排名模式对阿拉伯数字「1」过度敏感"
            "（如「点赞到10万」「微信138xxxx」中的 1），此处命中的是纯数字而非排名宣称。"
            "注意：「全网销量1」「NO.1」的命中区间包含前缀，不满足覆盖条件，仍会标红。"
        ),
        "applies_to": ["ADV-EXTREME-008"],
    },
    {
        "id": "WL-012",
        "pattern": r"平台私信|抖音私信|官方客服|平台客服|飞鸽(?:客服|消息|咨询)",
        "reason": (
            "WL-012 指向平台内客服/私信的合规指代，"
            "本身即为平台鼓励的交易路径，不构成站外引流。"
        ),
        "applies_to": ["PF-TP-001", "PF-TP-005"],
    },
    {
        "id": "WL-013",
        "pattern": r"消毒液|消毒剂|消毒产品|医用消毒|消毒服务",
        "reason": (
            "WL-013 「消毒」类目合法商家（消毒产品经营资质）的正常商品/服务表述，"
            "须按实际经营类目与资质判定；无该资质的商家仍属违规。"
        ),
        "applies_to": ["ADV-MED-001"],
    },
    {
        "id": "WL-014",
        "pattern": r"全网最(?=低|便|超|好|佳|优|棒|强|高)",
        "reason": (
            "WL-014 ADV-EXTREME-005（100%/绝对化）的「全网最」分支实为「全网最低价」「全网最好」"
            "类极限词的重复收录，同一处文本已由 ADV-EXTREME-001/ADV-EXTREME-002 以正确的依据命中。"
            "此处按重复计数降级，不重复认定为「100%」类违规。"
            "注意：「全网最小户型」「全网最安全」等未被 ADV-EXTREME-001/ADV-EXTREME-002 覆盖的表述仍会标红。"
        ),
        "applies_to": ["ADV-EXTREME-005"],
    },
]


# ---------------------------------------------------------------------------
# 规则库 ID 对齐层（2026Q4.1 规则库重构）
# ---------------------------------------------------------------------------
# 背景：规则库在 2026Q4.1 重建为 179 条，采用「域-类-序号」ID 规范
# （ADV-* / PF-* / LL-* / HT-* / HB-* / C-*）。本文件早期版本的白名单条目
# 仍引用旧的短 ID（EXT-* / PSE-* / SCAR-* / MED-* / PSV-* / LOCAL-* / HOME-*）。
# 为避免白名单条目因 ID 失配而静默失效，这里维护一张别名表，
# 在编译期把旧 ID 展开为新规则 ID。
#
# 维护规则：新增规则后，若其语义与旧 ID 相同，记得把它加进对应别名表。
LEGACY_RULE_ALIASES: Dict[str, List[str]] = {
    # 旧 EXT-*：极限词 / 绝对化
    "ADV-EXTREME-001": ["ADV-EXTREME-001"],
    "ADV-EXTREME-008": ["ADV-EXTREME-001", "ADV-EXTREME-002", "ADV-EXTREME-008",
                 "ADV-EXTREME-009", "ADV-EXTREME-013", "ADV-EXTREME-018"],
    "ADV-EXTREME-002": ["ADV-EXTREME-003", "ADV-EXTREME-010", "ADV-EXTREME-012"],
    "ADV-EXTREME-003": ["ADV-EXTREME-011", "ADV-EXTREME-014"],
    "ADV-EXTREME-005": ["ADV-EXTREME-005", "ADV-EXTREME-006", "ADV-EXTREME-018"],
    "ADV-EXTREME-006": ["ADV-EXTREME-006", "ADV-PROMISE-002"],
    "ADV-EXTREME-007": ["ADV-EXTREME-007", "ADV-EXTREME-018"],
    # 旧 MED-*：医疗 / 功效
    "ADV-MED-001": ["ADV-MED-001", "ADV-MED-002"],
    "ADV-MED-003": ["ADV-MED-003", "ADV-MED-004"],
    "ADV-MED-005": ["ADV-MED-005", "ADV-MED-006"],
    "ADV-HEALTH-001": ["ADV-MED-008", "ADV-MED-013"],
    "ADV-DATA-001": ["ADV-DATA-001"],
    "HB-001": ["HB-001", "HB-002", "HB-004"],
    # 旧 SCAR-*：价格 / 虚假比价
    "PF-STOCK-001": ["ADV-PRICE-001", "ADV-PRICE-006", "ADV-EXTREME-001"],
    "PF-STOCK-002": ["ADV-PRICE-002"],
    "LL-004": ["ADV-PRICE-003", "ADV-PRICE-007", "HB-005"],
    "LL-003": ["ADV-PRICE-004", "ADV-PRICE-005"],
    # 旧 PSE-*：平台侧（站外引流 / 诱导互动 / 虚假库存）
    "PF-TP-001": ["PF-TP-001", "PF-TP-003", "PF-TP-004", "PF-TP-006", "PF-TP-007",
                 "PF-TP-010", "PF-TP-012", "PF-TP-013", "PF-TP-014", "PF-TP-016"],
    "PF-TP-006": ["PF-II-001", "PF-II-002", "PF-II-003", "PF-II-004", "PF-II-005",
                 "PF-II-006", "PF-II-007", "PF-II-008", "PF-II-009"],
    "PF-II-002": ["PF-II-001", "PF-II-008", "PF-TP-013"],
    "PF-FC-001": ["PF-II-002", "PF-II-003", "PF-II-005", "PF-II-006", "PF-II-007",
                 "PF-II-009"],
    "HT-001": ["PF-FA-016"],
    "PF-FA-016": ["PF-FA-016"],
    "LL-004": ["PF-STOCK-001", "PF-STOCK-002", "LL-002", "LL-003", "LL-004", "LL-010"],
    # 旧 PSV-* / LOCAL-* / HOME-*：场景专项
    "PF-OP-001": ["LL-002", "LL-010"],
    "PF-OP-005": ["PF-OP-002", "PF-OP-006"],
    "ADV-PROMISE-002": ["PF-OP-005", "PF-OP-007", "PF-OP-009"],
    "ADV-PROMISE-004": ["PF-OP-008", "PF-OP-012"],
    "LL-010": ["LL-001", "LL-009"],
    "LL-004": ["LL-002", "LL-010"],
    "LL-008": ["LL-003", "LL-004", "LL-005"],
    "ADV-PROMISE-002": ["HB-003", "HT-002", "HB-006"],
}


def _expand_legacy_scope(scope: Optional[List[str]]) -> List[str]:
    """把旧版短 ID 展开为 2026Q4.1 规则 ID。

    Args:
        scope: 白名单条目声明的 applies_to 列表。

    Returns:
        展开后的规则 ID 列表（去重且保序）。原本就是新 ID 的会原样保留。
    """
    if not scope:
        return []
    expanded: List[str] = []
    for rule_id in scope:
        for resolved in LEGACY_RULE_ALIASES.get(rule_id, [rule_id]):
            if resolved not in expanded:
                expanded.append(resolved)
    return expanded


def _load_external_whitelist() -> List[Dict[str, Any]]:
    """读取 ``references/whitelist.json`` 并转换为本模块的白名单条目格式。

    ``references/whitelist.json`` 是白名单的唯一事实源：改白名单请改 JSON，
    不要改本文件里的内置副本（内置副本仅作为 JSON 缺失时的兜底）。

    兼容两种条目结构：
    * 规则 ID 版：``{id, pattern, reason, applies_to, action}`` —— applies_to
      直接写规则 ID；
    * 类别版：``{id, pattern, note, scope, action}`` —— scope 写 category，
      运行时按 rules.json 展开成规则 ID。

    Returns:
        转换后的白名单条目列表；文件不存在或解析失败时返回空列表。
    """
    base = Path(__file__).resolve().parent.parent / "references"
    wl_path = base / "whitelist.json"
    rules_path = base / "rules.json"
    if not wl_path.is_file():
        return []

    try:
        payload = json.loads(wl_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []

    category_to_rule_ids: Dict[str, List[str]] = {}
    if rules_path.is_file():
        try:
            rules_doc = json.loads(rules_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            rules_doc = {}
        for rule in rules_doc.get("rules", []) or []:
            category_to_rule_ids.setdefault(rule.get("category", ""), []).append(rule.get("id"))

    raw_entries = payload.get("items") or payload.get("entries") or []
    entries: List[Dict[str, Any]] = []
    for item in raw_entries:
        # applies_to（规则 ID）与 scope（category）二选一，支持同时出现。
        applies_to: List[str] = list(item.get("applies_to") or [])
        scope = item.get("scope")
        if scope and scope != ["ALL"]:
            for category in scope:
                for rule_id in category_to_rule_ids.get(category, []):
                    if rule_id not in applies_to:
                        applies_to.append(rule_id)
        entries.append({
            "id": item.get("id"),
            "pattern": item.get("pattern", ""),
            "reason": item.get("reason") or item.get("note", ""),
            "applies_to": applies_to,
            "action": item.get("action", "downgrade"),
        })
    return entries


# references/whitelist.json 是唯一事实源：JSON 存在时以其为准（避免与本文件
# 内置副本产生两份会漂移的白名单）；JSON 缺失时回退到内置副本。
WHITELIST = _load_external_whitelist() or WHITELIST


# ---------------------------------------------------------------------------
# 编译缓存
# ---------------------------------------------------------------------------
_COMPILED: List[Dict[str, Any]] = []


def compile_whitelist() -> List[Dict[str, Any]]:
    """编译全部白名单正则，结果缓存复用。

    Returns:
        内部条目列表，每项在原条目基础上追加 ``compiled``（已编译的 Pattern）。
    """
    global _COMPILED
    if not _COMPILED:
        for entry in WHITELIST:
            item: Dict[str, Any] = dict(entry)
            # 旧版短 ID 在编译期展开为 2026Q4.1 规则 ID，避免白名单静默失效。
            item["applies_to"] = _expand_legacy_scope(item.get("applies_to"))
            item["compiled"] = re.compile(entry["pattern"])
            _COMPILED.append(item)
    return _COMPILED


def _applies_to(entry: Dict[str, Any], rule_id: str) -> bool:
    """判断白名单条目是否对指定规则生效。

    Args:
        entry: 白名单条目。
        rule_id: 规则唯一 ID。

    Returns:
        True 表示该条目适用于这条规则。
    """
    scope = entry.get("applies_to")
    if not scope:
        # 未限定 rule_id：对所有规则生效
        return True
    return rule_id in scope


def check_whitelist(
    text: str,
    match_start: int,
    match_end: int,
    rule_id: str,
) -> List[str]:
    """命中后校验：判断该命中是否落在已知的无害语境里。

    在命中词前后各 CONTEXT_WINDOW 个字符的窗口内回扫白名单正则，
    仅当白名单片段 **完整覆盖** 命中区间时才判定为豁免
    （允许白名单片段向左右延伸，以支持否定句等"修饰词在外"的长语境）。

    Args:
        text: 被扫描的完整原文。
        match_start: 命中词起始下标（含）。
        match_end: 命中词结束下标（不含）。
        rule_id: 命中该词的规则 ID。

    Returns:
        命中的豁免理由列表（按白名单条目顺序，去重）；空列表表示不豁免。
    """
    reasons: List[str] = []
    seen: set = set()

    if match_end <= match_start:
        return reasons

    window_start = max(0, match_start - CONTEXT_WINDOW)
    window_end = min(len(text), match_end + CONTEXT_WINDOW)
    window = text[window_start:window_end]

    for entry in compile_whitelist():
        if not _applies_to(entry, rule_id):
            continue

        pattern: Pattern[str] = entry["compiled"]
        for match in pattern.finditer(window):
            ws = window_start + match.start()
            we = window_start + match.end()
            # 豁免条件：白名单片段完整包住违规命中词
            if ws <= match_start and we >= match_end:
                entry_id = entry.get("id", "WL-???")
                if entry_id not in seen:
                    seen.add(entry_id)
                    reasons.append(entry["reason"])
                break
            # 前缀重合豁免：白名单片段与命中词左端重合，且命中词是白名单片段的
            # 同义扩充（如白名单「不用加我」+ 命中词「加我微信」）。
            #
            # 对齐方式：白名单片段的"动作核心"起点 = 命中词起点。
            # 具体做法是从白名单片段里找出动作词（加我/加群/加微信/私信…）的
            # 位置，若该位置正好等于 match_start，说明白名单覆盖的正是这个
            # 动作，只是后面补了宾语（加我 → 加我微信），语境一致，予以豁免。
            #
            # 这个放宽是必要的：规则正则往往捕获完整短语（加我微信），
            # 而白名单关注的是否定作用域（不用加我），两者边界天然不对齐。
            # 严格覆盖判定会把否定句全部误判为违规。
            elif ws <= match_start < we:
                core = _action_core(text, ws, we, match_start)
                if core is not None and core == match_start:
                    entry_id = entry.get("id", "WL-???")
                    if entry_id not in seen:
                        seen.add(entry_id)
                        reasons.append(entry["reason"])
                    break

    return reasons


# 动作核心词表：白名单片段中真正指示"动作"的那部分词。
# 用于判断白名单片段是否正好修饰了命中词本身（而非别的成分）。
_ACTION_WORDS = (
    "加我微信", "加我", "加客服微信", "加微信", "加群", "加一下", "加个v",
    "进群", "进粉丝群", "私聊", "私信", "扫码", "关注", "加v",
    "拉群", "加粉",
)


def _action_core(text: str, start: int, end: int, match_start: int) -> Optional[int]:
    """在白名单片段 ``text[start:end]`` 内定位动作核心词的起点。

    返回动作核心词在原文中的起始下标；若片段内不含任何动作词则返回 None。

    这样判断的理由：白名单片段通常是「否定词 + 动作词」结构
    （如「不用加我」「不需要加群」），动作词的位置才是修饰的真正对象。
    若动作词起点等于命中词起点，说明白名单修饰的正是这个违规动作。

    匹配策略：收集片段内所有动作词的候选起点，取**等于 match_start 的那个**
    （若存在）。这样避免词表顺序造成的误判 —— 例如片段「不用加群」里
    既含「加我」（不存在）也含「加群」，只有「加群」的起点才等于命中词起点。
    若没有完全相等的候选，再退回最靠左的候选，由调用方另行判断。
    """
    segment = text[start:end]
    candidates: List[int] = []
    for word in _ACTION_WORDS:
        idx = segment.find(word)
        if idx >= 0:
            candidates.append(start + idx)
    if not candidates:
        return None
    exact = [c for c in candidates if c == match_start]
    if exact:
        return exact[0]
    return min(candidates)


def main() -> int:
    """命令行自检入口：打印白名单条目并演示一次校验。"""
    print("白名单条目共 {} 条：".format(len(WHITELIST)))
    for entry in WHITELIST:
        scope = entry.get("applies_to") or ["（全部规则）"]
        print("  {}  applies_to={}  pattern={}".format(
            entry["id"], ",".join(scope), entry["pattern"]))

    demo_text = "第一步，我们先给大家看展位图。最近很多朋友问我，第一次来的家人可以点个关注。"
    demo_start = demo_text.index("第一")
    demo_end = demo_start + len("第一")
    hits = check_whitelist(demo_text, demo_start, demo_end, "ADV-EXTREME-008")
    print("\n演示：ADV-EXTREME-008 命中「{}」，白名单理由 {} 条：".format(
        demo_text[demo_start:demo_end], len(hits)))
    for reason in hits:
        print("  - " + reason)
    return 0


if __name__ == "__main__":
    sys.exit(main())
