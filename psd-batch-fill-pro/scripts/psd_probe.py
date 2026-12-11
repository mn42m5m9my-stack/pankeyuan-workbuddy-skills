#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""零依赖解析 PSD 图层结构：名称、位置、类型、可见性、效果、组层级。

不依赖 psd-tools，直接读 PSD 二进制，任何机器都能跑。
用途：套版前先看清模板里有哪些图层、哪些是文本层、哪些是图片占位。

用法：
  python psd_probe.py 模板.psd --out layers.json
"""
import argparse
import difflib
import json
import os
import re
import struct
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


class Reader:
    __slots__ = ("b", "i")

    def __init__(self, b, i=0):
        self.b = b
        self.i = i

    def u8(self):
        v = self.b[self.i]
        self.i += 1
        return v

    def u16(self):
        v = struct.unpack_from(">H", self.b, self.i)[0]
        self.i += 2
        return v

    def i16(self):
        v = struct.unpack_from(">h", self.b, self.i)[0]
        self.i += 2
        return v

    def u32(self):
        v = struct.unpack_from(">I", self.b, self.i)[0]
        self.i += 4
        return v

    def i32(self):
        v = struct.unpack_from(">i", self.b, self.i)[0]
        self.i += 4
        return v

    def raw(self, n):
        v = self.b[self.i:self.i + n]
        self.i += n
        return v


def parse_unicode_name(data):
    if len(data) < 4:
        return ""
    n = struct.unpack_from(">I", data, 0)[0]
    txt = data[4:4 + n * 2]
    try:
        s = txt.decode("utf-16-be", "ignore")
    except Exception:
        return ""
    return s.rstrip("\x00")


def parse_engine_text(data):
    """从 TySh 里取出真实文案。

    TySh 是一个描述符，里面的 "Txt " 键存着整段文字：
        4 字节键名 "Txt " + 4 字节类型 "TEXT" + 4 字节字符数 + UTF-16BE 文本。
    老办法「找最长可读串」会抓到字体名（PhotoshopKinsokuHard），拼出来的
    角色识别全错，所以必须走描述符。
    """
    i = 0
    while True:
        i = data.find(b"Txt ", i)
        if i < 0:
            break
        j = i + 4
        if data[j:j + 4] == b"TEXT" and j + 8 <= len(data):
            n = struct.unpack_from(">I", data, j + 4)[0]
            body = data[j + 8:j + 8 + n * 2]
            if 0 < n <= 4000 and len(body) == n * 2:
                txt = body.decode("utf-16-be", "ignore").strip()
                if txt:
                    return txt.replace("\x00", "").replace("\r", "\n").strip()
        i += 4

    # 兜底：老的可读串猜测
    best = ""
    i = 0
    n = len(data)
    while i < n - 1:
        j = i
        chars = []
        while j < n - 1:
            code = (data[j] << 8) | data[j + 1]
            if 0x4E00 <= code <= 0x9FFF or 0x30 <= code <= 0x7E or 0x2000 <= code <= 0x206F \
                    or 0xFF00 <= code <= 0xFF60 or code in (0x20, 0xA5, 0x0A):
                chars.append(chr(code))
                j += 2
            else:
                break
        if len(chars) > len(best):
            best = "".join(chars)
        i += 2
    return best.strip()


def parse(psd_path):
    data = Path(psd_path).read_bytes()
    r = Reader(data)
    sig = r.raw(4)
    if sig != b"8BPS":
        raise SystemExit("不是 PSD/PSB 文件（签名不对）")
    version = r.u16()
    if version == 2:
        raise SystemExit(
            "这是 PSB（超大画布 PSD），本工具只解析 PSD。\n"
            "在 Photoshop 里「另存为 → Photoshop (*.PSD)」再跑；画布超 30000px 才有必要用 PSB。"
        )
    r.raw(6)
    channels = r.u16()
    height = r.u32()
    width = r.u32()
    depth = r.u16()
    color_mode = r.u16()

    color_modes = {0: "Bitmap", 1: "Grayscale", 2: "Indexed", 3: "RGB", 4: "CMYK", 7: "Multichannel", 8: "Duotone", 9: "Lab"}
    result = {
        "file": str(psd_path),
        "version": version,
        "size": [width, height],
        "depth": depth,
        "color_mode": color_modes.get(color_mode, str(color_mode)),
        "channels": channels,
        "layers": [],
        "groups": [],
        "warnings": [],
    }

    # 跳过 Color Mode Data
    r.raw(r.u32())
    # 跳过 Image Resources
    r.raw(r.u32())

    lm_len = r.u32()
    lm_end = r.i + lm_len
    if lm_len == 0:
        result["warnings"].append("没有图层信息（可能是压平的 PSD）")
        return result

    layer_info_len = r.u32()
    layer_end = r.i + layer_info_len
    count = r.i16()
    if count < 0:
        count = -count

    layers = []
    for _ in range(count):
        top = r.i32()
        left = r.i32()
        bottom = r.i32()
        right = r.i32()
        nch = r.u16()
        r.raw(2 * nch + 4 * nch)
        r.raw(4)  # blend signature
        blend = r.raw(4).decode("latin-1", "ignore")
        opacity = r.u8()
        clipping = r.u8()
        flags = r.u8()
        r.u8()
        extra_len = r.u32()
        extra_end = r.i + extra_len

        has_mask = False
        mask_len = r.u32()
        if mask_len:
            has_mask = True
            r.raw(mask_len)
        br_len = r.u32()
        r.raw(br_len)
        name_len = r.u8()
        name = r.raw(name_len).decode("utf-8", "ignore")
        pad = (4 - ((name_len + 1) % 4)) % 4
        if pad:
            r.raw(pad)

        tags = {}
        while r.i + 12 <= extra_end:
            s = r.raw(4)
            if s not in (b"8BIM", b"8B64"):
                break
            key = r.raw(4).decode("latin-1", "ignore")
            ln = r.u32()
            tags[key] = r.raw(ln)
            if ln % 2:
                r.raw(1)
        if extra_end > r.i:
            r.i = extra_end

        if "luni" in tags:
            uni = parse_unicode_name(tags["luni"])
            if uni:
                name = uni

        kind = "pixel"
        if "TySh" in tags or "tySh" in tags:
            kind = "text"
        elif "SoLd" in tags or "SoCo" in tags:
            kind = "smartobject"
        elif "vmsk" in tags or "vsms" in tags:
            kind = "shape"
        elif "lfx2" in tags or "lmfx" in tags:
            kind = "pixel"

        section = None
        if "lsct" in tags and len(tags["lsct"]) >= 4:
            section = struct.unpack_from(">I", tags["lsct"], 0)[0]

        info = {
            "name": name,
            "kind": kind,
            "bbox": [left, top, right, bottom],
            "w": max(0, right - left),
            "h": max(0, bottom - top),
            "visible": not bool(flags & 0x02),
            "opacity": round(opacity / 255 * 100),
            "blend": blend.strip(),
            "has_mask": has_mask,
            "effects": any(k in tags for k in ("lfx2", "lmfx")),
            "tags": sorted(tags.keys()),
        }
        if section in (1, 2):
            info["kind"] = "group"
            info["group_state"] = "open" if section == 1 else "closed"
        if section == 3:
            info["kind"] = "group_end"
        if kind == "text":
            txt = parse_engine_text(tags.get("TySh") or tags.get("tySh") or b"")
            if txt:
                info["text_guess"] = txt
        layers.append(info)

    # 重建层级：PSD 图层数组是从下往上存，组的结束标记在其下方
    tree = []
    stack = [tree]
    group_names = []
    for l in layers:
        if l["kind"] == "group_end":
            if len(stack) > 1:
                stack.pop()
                group_names.pop()
            continue
        node = l
        if l["kind"] == "group":
            node["children"] = []
            stack[-1].append(node)
            stack.append(node["children"])
            group_names.append(l["name"])
            continue
        stack[-1].append(node)

    result["layers"] = layers
    result["tree"] = tree
    result["layer_count"] = len([l for l in layers if l["kind"] not in ("group", "group_end")])
    result["text_layers"] = [
        {"name": l["name"], "bbox": l["bbox"], "text": l.get("text_guess", ""), "visible": l["visible"]}
        for l in layers if l["kind"] == "text"
    ]
    result["image_layers"] = [
        {"name": l["name"], "kind": l["kind"], "bbox": l["bbox"], "w": l["w"], "h": l["h"], "visible": l["visible"]}
        for l in layers if l["kind"] in ("smartobject", "pixel", "shape") and l["w"] > 0 and l["h"] > 0
    ]
    return result


# ---------- 模板分析：猜角色 + 查风险 ----------




def _area(b):
    return max(0, b[2] - b[0]) * max(0, b[3] - b[1])


def _overlap(a, b):
    ox = min(a[2], b[2]) - max(a[0], b[0])
    oy = min(a[3], b[3]) - max(a[1], b[1])
    return (ox, oy) if (ox > 0 and oy > 0) else None


NUM = re.compile(r"^[¥￥$]?\s*[\d,]+(?:\.\d+)?$")
CJK = re.compile(r"[\u4e00-\u9fff]")


def _is_number(t):
    txt = (t.get("text") or "").strip()
    return bool(NUM.match(txt.replace(" ", ""))) if txt else False


def analyse(res):
    """按「几何 + 文案」两道信号猜每个图层承担的角色，并列出会出排版事故的地方。

    文案是从 TySh 描述符里读出来的真值，所以能可靠区分「3980」和「直降」。
    """
    W, H = res["size"]
    canvas = W * H
    texts = [dict(t) for t in res["text_layers"] if t["visible"] and _area(t["bbox"]) > 0]
    for t in texts:
        t["h"] = t["bbox"][3] - t["bbox"][1]
        t["w"] = t["bbox"][2] - t["bbox"][0]
        t["cy"] = (t["bbox"][1] + t["bbox"][3]) / 2
        t["num"] = _is_number(t)
        t["wide"] = "   " in (t.get("text") or "")   # 靠层内空格撑宽的整行文案
    texts.sort(key=lambda t: t["bbox"][1])

    roles = {}

    # 主标题：上半部分、非纯数字、字高最大
    upper = [t for t in texts if t["cy"] < H * 0.55 and not t["num"]]
    title = max(upper, key=lambda t: (t["h"], t["w"])) if upper else None
    if title:
        roles[title["name"]] = "title"

    # 副标题：紧跟主标题下方、非纯数字、字高更小
    if title:
        tb = title["bbox"]
        below = [t for t in texts
                 if t["name"] != title["name"] and not t["num"]
                 and t["bbox"][1] >= tb[3] - 2
                 and t["bbox"][1] - tb[3] < (tb[3] - tb[1]) * 2.5
                 and t["h"] < title["h"]]
        if below:
            roles[min(below, key=lambda t: t["bbox"][1])["name"]] = "subtitle"

    # 价格：先找货币符号层（文案就是 ￥/¥/$ 的那块小字），
    # 它右边紧邻的数字就是价格——这条比「字高最大」稳，因为折扣数字常常比售价还大
    lower_num = [t for t in texts if t["num"] and t["cy"] > H * 0.5]
    price = None
    syms = [t for t in texts if (t.get("text") or "").strip() in ("￥", "¥", "$", "＄")]
    for sym in syms:
        right = [t for t in lower_num if t["bbox"][0] >= sym["bbox"][2] - 6]
        if not right:
            continue
        cand = min(right, key=lambda t: t["bbox"][0] - sym["bbox"][2])
        if cand["bbox"][0] - sym["bbox"][2] <= 60:
            price = cand
            break
    if price is None and lower_num:
        price = max(lower_num, key=lambda t: (t["h"], t["w"]))
    if price:
        roles[price["name"]] = "price"
        # 折扣数字：同一条价格带上的另一个数字层（「直降」这类中文标签天然被排除）
        band = [t for t in lower_num
                if t["name"] != price["name"]
                and abs(t["cy"] - price["cy"]) < price["h"] * 1.8]
        if band:
            roles[max(band, key=lambda t: t["w"])["name"]] = "cut"

    # 图片占位：只认完整落在画布内、位于中部、面积够大的层。
    # 底部那条通常是价格面板而不是产品位，用纵向区间排掉。
    imgs = []
    for l in res["image_layers"]:
        if not l["visible"]:
            continue
        b = l["bbox"]
        if b[0] < -2 or b[1] < -2 or b[2] > W + 2 or b[3] > H + 2:
            continue
        a = _area(b)
        if not (0.05 * canvas <= a <= 0.70 * canvas):
            continue
        if b[1] < H * 0.04 or b[3] > H * 0.86:
            continue
        imgs.append(l)
    photo = None
    if imgs:
        so = [l for l in imgs if l["kind"] == "smartobject"]
        pool = sorted(so or imgs, key=lambda l: (_area(l["bbox"]), -l["bbox"][1]), reverse=True)
        photo = pool[0]
        roles[photo["name"]] = "photo"

    # ---- 风险检查 ----
    risks = []
    for t in texts:
        b = t["bbox"]
        if b[0] < 2 or b[2] > W - 2 or b[1] < 2 or b[3] > H - 2:
            risks.append(f"「{t['name']}」已贴到画布边缘，换长文案会溢出（脚本会自动缩字，但有下限）")
    for i in range(len(texts)):
        for j in range(i + 1, len(texts)):
            a, b = texts[i], texts[j]
            if a["wide"] or b["wide"]:
                continue          # 靠空格撑宽的整行文案，框重叠是假象
            ov = _overlap(a["bbox"], b["bbox"])
            if ov and ov[0] > 3 and ov[1] > 3:
                risks.append(f"「{a['name']}」与「{b['name']}」在模板里就重叠 {ov[0]}×{ov[1]}px，换字后会撞")
    if photo:
        for t in texts:
            ov = _overlap(t["bbox"], photo["bbox"])
            if ov and ov[0] > 3 and ov[1] > 3:
                risks.append(f"「{t['name']}」压在图片位「{photo['name']}」上 {ov[0]}×{ov[1]}px，"
                             f"换图后会被盖住（脚本会按 imageGap 把图往下让）")
    for i in range(len(texts) - 1):
        a, b = texts[i], texts[i + 1]
        gap = b["bbox"][1] - a["bbox"][3]
        if -2 <= gap < 6:
            risks.append(f"「{a['name']}」与「{b['name']}」模板里只隔 {gap}px，几乎没有余量")
    if photo:
        pa = _area(photo["bbox"])
        peers = [l["name"] for l in imgs
                 if l["name"] != photo["name"] and 0.5 * pa <= _area(l["bbox"]) <= 2 * pa]
        if peers:
            risks.append(f"还有同尺寸图片位 {peers}，这个模板像是多产品版式；"
                         f"本工具一行只填一张图，多出来的位置会保留模板原图")

    # 配置是按图层名定位的：重名时只会命中第一个，恢复时也会张冠李戴，
    # 而且出图不报错，只能靠肉眼发现
    names = [l["name"] for l in res["layers"] if l["kind"] not in ("group", "group_end")]
    dup = [n for n, c in Counter(names).items() if c > 1 and n.strip()]
    if dup:
        shown = "、".join(dup[:5]) + ("…" if len(dup) > 5 else "")
        risks.append(f"有 {len(dup)} 组重名图层（{shown}）：配置按名字定位，只会填第一个；"
                     f"先在 PSD 里改成唯一名字，否则有一层会被漏掉")

    hidden_text = [t["name"] for t in res["text_layers"] if not t["visible"]]
    if hidden_text:
        risks.append(f"有 {len(hidden_text)} 个隐藏文本层不参与替换（{ '、'.join(hidden_text[:3]) }），"
                     f"确认不是你想要填的那一层")

    return roles, photo, risks, [l["name"] for l in imgs if photo and l["name"] != photo["name"]][:3]


COLUMN = {"title": "商品名称+型号", "subtitle": "商品重要参数",
          "price": "活动价", "cut": "$直降", "photo": "LOGO及商品图片"}

# 同一件事在不同公司表格里的叫法差别很大，光靠字符串相似度会漏
ALIAS = {
    "商品名称+型号": ("商品名称", "产品名称", "商品名", "产品名", "型号", "品名", "名称"),
    "商品重要参数": ("商品重要参数", "重要参数", "卖点", "参数", "规格", "产品卖点", "核心卖点"),
    "活动价": ("活动价", "促销价", "到手价", "售价", "现价", "特价", "价格"),
    "LOGO及商品图片": ("LOGO及商品图片", "商品图片", "产品图片", "产品图", "商品图", "主图", "图片"),
}


def match_column(field, header):
    """把配置里猜的列名换成表格里真实存在的列名，返回 (列名, 是否改过)。"""
    if field in header or field.startswith("$"):
        return field, False
    for alias in ALIAS.get(field, ()):
        for h in header:
            if alias == h:
                return h, True
    for alias in ALIAS.get(field, ()):
        for h in header:
            if alias in h or h in alias:
                return h, True
    close = difflib.get_close_matches(field, header, n=1, cutoff=0.35)
    if close:
        return close[0], True
    return field, False


def remap_config(cfg, header):
    """整份配置对齐到真实表头。返回改动清单。"""
    changes = []
    for t in cfg.get("texts", []):
        old = t.get("from", "")
        new, moved = match_column(old, header)
        if moved:
            t["from"] = new
            changes.append((t.get("layer", ""), old, new))
    for im in cfg.get("images", []):
        old = im.get("from", "")
        new, moved = match_column(old, header)
        if moved:
            im["from"] = new
            changes.append((im.get("layer", ""), old, new))
    return changes


def _find_divider(res, price_box):
    """价格右边常有一条竖分隔线：细长形状、紧挨着价格。认出来才能自动配 push。"""
    thin = []
    for l in res["image_layers"]:
        if not l["visible"]:
            continue
        b = l["bbox"]
        w, h = b[2] - b[0], b[3] - b[1]
        if w > 14 or h < 20:
            continue
        if price_box[2] - 12 <= b[0] <= price_box[2] + 90 and b[1] < price_box[3] and b[3] > price_box[1]:
            thin.append(l)
    return min(thin, key=lambda l: abs(l["bbox"][0] - price_box[2])) if thin else None


def build_config(res, psd_path):
    roles, photo, risks, _cands = analyse(res)
    by_name = {t["name"]: t for t in res["text_layers"]}

    # 价格旁边有竖线 → 自动配 push 规则，价格变长先推线再缩字
    push = []
    price_name = next((n for n, r in roles.items() if r == "price"), "")
    if price_name:
        div = _find_divider(res, by_name[price_name]["bbox"])
        if div:
            rule = {"text": price_name, "divider": div["name"], "gap": 16, "maxPull": 0}
            right = [t for t in res["text_layers"]
                     if t["visible"] and t["bbox"][0] > div["bbox"][2] and t["name"] != price_name]
            if right:
                nearest = min(right, key=lambda t: t["bbox"][0])
                rule["limitFrom"] = nearest["name"]
                rule["limitFromGap"] = 12
            push.append(rule)

    texts = []
    for t in res["text_layers"]:
        role = roles.get(t["name"])
        if not role:
            continue
        item = {"layer": t["name"], "from": COLUMN[role]}
        if role in ("price", "cut"):
            item["number"] = True
        if role == "title":
            item["align"] = "auto"
        if role == "subtitle":
            item["align"] = "center"
        if role == "price" and push:
            item["overflow"] = "push"
        texts.append(item)

    images = []
    if photo:
        images.append({"layer": photo["name"], "from": COLUMN["photo"], "mode": "cover"})

    cfg = {
        "template": Path(psd_path).name,
        "xlsx": "产品表.xlsx",
        "out": "出图",
        "format": "jpg",
        "quality": 10,
        "naming": "{序号}_{商品名称+型号}",
        "imageGap": 14,
        "texts": texts,
    }
    if push:
        cfg["push"] = push
    cfg["images"] = images
    return cfg, roles, photo, risks


def write_report(res, psd_path, html_path):
    """可视化模板体检报告：把识别出的角色画在原画布上，配风险清单和下一步命令。
    设计师看一眼前就能判断这个模板能不能直接套版。"""
    import html as _html

    roles, photo, risks, _ = analyse(res)
    W, H = res["size"][0], res["size"][1]
    S = min(520.0 / max(W, 1), 520.0 / max(H, 1))
    vw, vh = W * S, H * S
    role_c = {"title": "#e11d48", "subtitle": "#2563eb", "price": "#059669", "cut": "#7c3aed"}
    role_n = {"title": "主标题", "subtitle": "副标题", "price": "价格", "cut": "折扣"}

    def box(b, color, width=1.4, dash="", fill="none", op=1.0):
        x, y = b[0] * S, b[1] * S
        w, h = max(1.0, (b[2] - b[0]) * S), max(1.0, (b[3] - b[1]) * S)
        d = f' stroke-dasharray="{dash}"' if dash else ""
        return (f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" '
                f'fill="{fill}" fill-opacity="{op}" stroke="{color}" stroke-width="{width}"{d}/>')

    parts = []
    for t in res["text_layers"]:
        if not t["visible"]:
            continue
        role = roles.get(t["name"])
        c = role_c.get(role, "#cbd5e1")
        parts.append(box(t["bbox"], c, 1.6 if role else 1.0, "" if role else "3 3",
                         c if role else "none", 0.10 if role else 0.0))
        if role:
            x, y = t["bbox"][0] * S, t["bbox"][1] * S
            parts.append(f'<text x="{x + 3:.1f}" y="{max(11, y - 3):.1f}" font-size="10" '
                         f'fill="{c}" font-weight="600">{role_n.get(role, role)}</text>')
    if photo:
        b = photo["bbox"]
        parts.append(box(b, "#f59e0b", 2.0, "", "#f59e0b", 0.12))
        parts.append(f'<text x="{b[0] * S + 3:.1f}" y="{max(12, b[1] * S + 12):.1f}" '
                     f'font-size="10" fill="#b45309" font-weight="600">图位</text>')

    rows = []
    for t in res["text_layers"]:
        if not t["visible"]:
            continue
        role = roles.get(t["name"], "")
        b = t["bbox"]
        rows.append(
            "<tr><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>".format(
                _html.escape(t["name"][:28]),
                f"{b[0]},{b[1]}",
                f"{b[2] - b[0]}×{b[3] - b[1]}",
                f'<span class="tag">{role_n.get(role, role)}</span>' if role else '<span class="tag gray">未识别</span>',
                _html.escape(str(t.get("text", ""))[:24])))
    if photo:
        b = photo["bbox"]
        rows.append(
            "<tr><td>{}</td><td>{},{}</td><td>{}×{}</td>"
            "<td><span class=\"tag orange\">图位</span></td><td>{}</td></tr>".format(
                _html.escape(photo["name"][:28]), b[0], b[1],
                b[2] - b[0], b[3] - b[1], _html.escape(str(photo.get("kind", "smartobject")))))

    risk_html = "".join(f"<li>{_html.escape(str(r))}</li>" for r in risks) or \
                "<li class='ok'>没有发现明显风险，可以直接套版</li>"
    name = _html.escape(Path(psd_path).name)

    doc = f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>模板体检 · {name}</title>
<style>
 body{{margin:0;background:#f8fafc;color:#0f172a;font:14px/1.6 -apple-system,"Segoe UI","Microsoft YaHei",sans-serif}}
 .wrap{{max-width:1040px;margin:0 auto;padding:28px 22px 48px}}
 h1{{font-size:20px;margin:0 0 4px}} .sub{{color:#64748b;font-size:13px;margin-bottom:20px}}
 .grid{{display:grid;grid-template-columns:560px 1fr;gap:22px;align-items:start}}
 @media(max-width:900px){{.grid{{grid-template-columns:1fr}}}}
 .card{{background:#fff;border:1px solid #e2e8f0;border-radius:10px;padding:14px}}
 h2{{font-size:13px;letter-spacing:.04em;color:#475569;margin:0 0 10px;text-transform:uppercase}}
 table{{width:100%;border-collapse:collapse;font-size:12px}}
 th,td{{text-align:left;padding:5px 6px;border-bottom:1px solid #f1f5f9;vertical-align:top}}
 th{{color:#64748b;font-weight:600}}
 .tag{{display:inline-block;padding:0 6px;border-radius:9px;background:#e0e7ff;color:#3730a3;font-size:11px;white-space:nowrap}}
 td:nth-child(4){{white-space:nowrap}} td:nth-child(2),td:nth-child(3){{white-space:nowrap;color:#64748b}}
 td:first-child{{max-width:130px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}}
 .tag.gray{{background:#f1f5f9;color:#94a3b8}} .tag.orange{{background:#fef3c7;color:#b45309}}
 ul{{margin:0;padding-left:18px}} li{{margin-bottom:6px;font-size:13px}} li.ok{{color:#059669}}
 code{{background:#f1f5f9;padding:1px 5px;border-radius:4px;font-size:12px}}
 .canvas{{background:#fff;border:1px solid #e2e8f0;border-radius:10px;padding:10px;text-align:center}}
</style></head><body><div class="wrap">
<h1>模板体检报告</h1>
<div class="sub">{name} · {W}×{H}px · 共 {res.get('layer_count', 0)} 层</div>
<div class="grid">
 <div>
  <div class="canvas">
   <svg viewBox="0 0 {vw:.1f} {vh:.1f}" width="{vw:.0f}" height="{vh:.0f}" style="background:#fff">
    <rect x="0" y="0" width="{vw:.1f}" height="{vh:.1f}" fill="#fff" stroke="#94a3b8" stroke-width="1"/>
    {''.join(parts)}
   </svg>
  </div>
  <div class="card" style="margin-top:14px">
   <h2>这个模板的风险</h2><ul>{risk_html}</ul>
  </div>
 </div>
 <div class="card">
  <h2>角色识别</h2>
  <table><tr><th>图层</th><th>位置</th><th>尺寸</th><th>角色</th><th>原文</th></tr>
  {''.join(rows)}</table>
  <p style="color:#64748b;font-size:12px;margin:12px 0 0">
   红=主标题 蓝=副标题 绿=价格 紫=折扣 橙=图位；虚线框是没参与套版的层。
   色块位置就是它在画布上的真实位置，越界会一眼看出来。</p>
 </div>
</div>
<div class="card" style="margin-top:18px">
 <h2>下一步</h2>
 <p style="font-size:13px">① 生成配置：<code>python scripts/psd_probe.py 模板.psd --suggest 配置.json --xlsx 产品表.xlsx</code><br>
 ② 校验列名：<code>python scripts/run_batch.py 配置.json --dry-run</code><br>
 ③ 出样张：<code>python scripts/run_batch.py 配置.json --limit 1</code></p>
</div>
</div></body></html>"""
    Path(html_path).write_text(doc, encoding="utf-8")
    return roles, photo, risks


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("psd")
    ap.add_argument("--out", default="")
    ap.add_argument("--suggest", default="", help="生成套版配置骨架到这个文件")
    ap.add_argument("--xlsx", default="",
                    help="同时给产品表时，自动把配置里的 from 换成表里真实的列名")
    ap.add_argument("--report", default="",
                    help="生成可视化模板体检报告 HTML（角色色块 + 风险清单）")
    a = ap.parse_args()
    if not Path(a.psd).exists():
        raise SystemExit(f"找不到文件：{a.psd}")
    res = parse(a.psd)

    if a.report:
        roles_r, _photo_r, risks_r = write_report(res, a.psd, a.report)
        got = [v for v in roles_r.values()]
        print(f"体检报告：{a.report}")
        print(f"  识别到 {len(got)} 个可套版角色，风险 {len(risks_r)} 条")
        print("  用浏览器打开即可，图上直接标了每个角色的位置")
        if not a.suggest:
            return

    if a.suggest:
        cfg, roles, photo, risks = build_config(res, a.psd)
        if a.xlsx:
            if not Path(a.xlsx).exists():
                print(f"找不到产品表 {a.xlsx}，from 保持默认列名")
            else:
                try:
                    import xlsx_read
                    data = xlsx_read.extract(a.xlsx, "", "")
                    changes = remap_config(cfg, data["header"])
                    cfg["xlsx"] = Path(a.xlsx).name
                    print(f"已按产品表「{data['sheet']}」的列名对齐 {len(changes)} 处：")
                    for layer, old, new in changes:
                        print(f"  {layer[:16]:<18} {old} -> {new}")
                    if not changes:
                        print("  （配置里的列名在表里都能找到，没改动）")
                except SystemExit as e:
                    print("读产品表失败，from 保持默认：", e)
                except Exception as e:
                    print("读产品表失败，from 保持默认：", e)
        # 配置里的相对路径按「配置所在目录」解析，所以这里写相对配置文件的路径，
        # 整个文件夹搬到别人电脑上照样能跑
        base = Path(a.suggest).resolve().parent
        try:
            cfg["template"] = os.path.relpath(str(Path(a.psd).resolve()), str(base)).replace("\\", "/")
        except Exception:
            cfg["template"] = str(a.psd).replace("\\", "/")
        if a.xlsx and Path(a.xlsx).exists():
            try:
                cfg["xlsx"] = os.path.relpath(str(Path(a.xlsx).resolve()), str(base)).replace("\\", "/")
            except Exception:
                cfg["xlsx"] = a.xlsx

        Path(a.suggest).write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"画布 {res['size'][0]}x{res['size'][1]}，文本层 {len(res['text_layers'])}，图片层 {len(res['image_layers'])}")
        print("\n角色猜测：")
        for t in res["text_layers"]:
            role = roles.get(t["name"], "-")
            print(f"  {t['name'][:30]:<32} {str(t['bbox']):<26} -> {role}")
        if photo:
            print(f"  图片占位：{photo['name']} {photo['bbox']}")
        print(f"\n已生成配置骨架：{a.suggest}")
        print("下一步：把 from 改成你表格里的列名，再 run_batch.py 跑 --dry-run 校验")
        if risks:
            print(f"\n模板自身风险 {len(risks)} 条：")
            for r in risks:
                print("  -", r)
        else:
            print("\n模板自身没有明显排版风险")
        return

    txt = json.dumps(res, ensure_ascii=False, indent=2)
    if a.out:
        Path(a.out).write_text(txt, encoding="utf-8")
        print(f"OK {res['size']} {res['color_mode']} 图层={res['layer_count']} 文本={len(res['text_layers'])} 图片={len(res['image_layers'])} -> {a.out}")
    else:
        print(txt)


if __name__ == "__main__":
    main()
