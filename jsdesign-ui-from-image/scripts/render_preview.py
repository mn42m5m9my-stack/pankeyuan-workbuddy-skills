#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
spec 预览渲染 —— 用和插件一致的逻辑把图层树画成 PNG。

用途：
  1. 送进即时设计之前先看效果，避免盲改
  2. 和原示意图并排比对，量化还原偏差
  3. 批量出图做方案预览

    python render_preview.py spec.json --out preview.png
    python render_preview.py spec.json --compare img/01.png --out preview.png

--compare 会额外生成 *_diff.png（原图 | 还原 | 叠加差异）。
"""
import argparse
import json
import math
import os
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

from PIL import Image, ImageDraw, ImageFilter, ImageFont

SERIF_FONTS = [
    "C:/Windows/Fonts/georgia.ttf",
    "C:/Windows/Fonts/times.ttf",
    "C:/Windows/Fonts/georgiab.ttf",
]
FONT_CANDIDATES = {
    300: ["C:/Windows/Fonts/msyhl.ttc", "C:/Windows/Fonts/NotoSansSC-VF.ttf"],
    400: ["C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/NotoSansSC-VF.ttf"],
    500: ["C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/NotoSansSC-VF.ttf"],
    600: ["C:/Windows/Fonts/msyhbd.ttc", "C:/Windows/Fonts/NotoSansSC-VF.ttf"],
    700: ["C:/Windows/Fonts/msyhbd.ttc", "C:/Windows/Fonts/NotoSansSC-VF.ttf"],
    900: ["C:/Windows/Fonts/msyhbd.ttc", "C:/Windows/Fonts/NotoSansSC-VF.ttf"],
}
FALLBACK_FONTS = [
    "C:/Windows/Fonts/simhei.ttf",
    "C:/Windows/Fonts/Deng.ttf",
    "/System/Library/Fonts/PingFang.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
]

_font_cache = {}


def get_font(size, weight=400, family=None):
    key = (int(size), int(weight), family or "")
    if key in _font_cache:
        return _font_cache[key]
    w = min(FONT_CANDIDATES, key=lambda k: abs(k - weight))
    cands = []
    if family and ("serif" in str(family).lower() or "georgia" in str(family).lower()
                   or "playfair" in str(family).lower() or "times" in str(family).lower()):
        cands = SERIF_FONTS[:1] if weight < 600 else [SERIF_FONTS[2], SERIF_FONTS[0]]
    for path in cands + FONT_CANDIDATES[w] + FALLBACK_FONTS:
        if os.path.exists(path):
            try:
                f = ImageFont.truetype(path, max(1, int(size)))
                _font_cache[key] = f
                return f
            except Exception:
                continue
    f = ImageFont.load_default()
    _font_cache[key] = f
    return f


def hex_rgb(h, default=(0, 0, 0)):
    if not isinstance(h, str):
        return default
    s = h.strip().lstrip("#")
    if len(s) == 3:
        s = s[0] * 2 + s[1] * 2 + s[2] * 2
    if len(s) == 8:
        s = s[:6]
    if len(s) != 6:
        return default
    try:
        return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
    except ValueError:
        return default


def alpha_of(h, default=255):
    if isinstance(h, str):
        s = h.strip().lstrip("#")
        if len(s) == 8:
            try:
                return int(s[6:8], 16)
            except ValueError:
                return default
    return default


def lerp_stops(stops, t):
    t = max(0.0, min(1.0, t))
    if not stops:
        return (0, 0, 0)
    if t <= stops[0]["at"]:
        return hex_rgb(stops[0]["color"])
    if t >= stops[-1]["at"]:
        return hex_rgb(stops[-1]["color"])
    for i in range(len(stops) - 1):
        a, b = stops[i], stops[i + 1]
        if a["at"] <= t <= b["at"]:
            span = (b["at"] - a["at"]) or 1e-6
            k = (t - a["at"]) / span
            ca, cb = hex_rgb(a["color"]), hex_rgb(b["color"])
            return tuple(int(ca[j] + (cb[j] - ca[j]) * k) for j in range(3))
    return hex_rgb(stops[-1]["color"])


def gradient_layer(w, h, stops, angle):
    """angle 为 CSS 语义（0=向上，90=向右，135=向右下），与 spec 一致"""
    w, h = max(1, int(w)), max(1, int(h))
    sw, sh = max(2, min(80, w)), max(2, min(80, h))
    img = Image.new("RGB", (sw, sh))
    px = img.load()
    rad = math.radians((angle or 0) - 90)  # 转成屏幕方向：0=右，90=下
    dx, dy = math.cos(rad), math.sin(rad)
    span = abs(dx) * 0.5 + abs(dy) * 0.5
    for y in range(sh):
        v = (y / (sh - 1) - 0.5) if sh > 1 else 0.0
        for x in range(sw):
            u = (x / (sw - 1) - 0.5) if sw > 1 else 0.0
            t = ((u * dx + v * dy) / span + 1) / 2 if span > 1e-6 else 0.5
            px[x, y] = lerp_stops(stops, t)
    return img.resize((w, h), Image.LANCZOS)


def fill_layer(w, h, radius, fill):
    """返回 RGB 图层 + 圆角遮罩"""
    if isinstance(fill, dict) and fill.get("type") == "gradient":
        layer = gradient_layer(w, h, fill.get("stops") or [], fill.get("angle", 0))
    else:
        c = hex_rgb(fill if isinstance(fill, str) else (fill or {}).get("color", "#000000"))
        layer = Image.new("RGB", (max(1, int(w)), max(1, int(h))), c)
    mask = rounded_mask(w, h, radius)
    return layer, mask


def rounded_mask(w, h, radius):
    w, h = max(1, int(w)), max(1, int(h))
    mask = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(mask)
    if isinstance(radius, dict):
        # 四角不一致时用统一最小半径近似
        vals = [v for v in radius.values() if isinstance(v, (int, float))]
        r = min(vals) if vals else 0
    elif isinstance(radius, (int, float)):
        r = radius
    else:
        r = 0
    r = max(0, min(r, min(w, h) / 2))
    if r <= 0.5:
        d.rectangle([0, 0, w - 1, h - 1], fill=255)
    else:
        d.rounded_rectangle([0, 0, w - 1, h - 1], radius=r, fill=255)
    return mask


def paste_shape(canvas, box, radius, fill, opacity=1.0, stroke=None):
    x, y, w, h = [int(round(v)) for v in box]
    if w <= 0 or h <= 0:
        return
    layer, mask = fill_layer(w, h, radius, fill)
    rgba = layer.convert("RGBA")
    # 8 位色值（#RRGGBBAA）里的 alpha 要乘进去，否则半透明底色会变成实色
    fill_alpha = (alpha_of(fill) / 255.0) if isinstance(fill, str) else 1.0
    total = max(0.0, min(1.0, (opacity if isinstance(opacity, (int, float)) else 1) * fill_alpha))
    if total < 1:
        rgba.putalpha(mask.point(lambda v: int(v * total)))
    else:
        rgba.putalpha(mask)

    if stroke and stroke.get("color") and (stroke.get("width") or 0) > 0:
        sw = max(1, int(round(stroke.get("width", 1))))
        d = ImageDraw.Draw(rgba)
        sr, sg, sb = hex_rgb(stroke["color"])
        sa = alpha_of(stroke["color"])
        r = radius if isinstance(radius, (int, float)) else 0
        d.rounded_rectangle([sw // 2, sw // 2, w - 1 - sw // 2, h - 1 - sw // 2],
                            radius=max(0, r - sw // 2), outline=(sr, sg, sb, sa), width=sw)

    canvas.alpha_composite(rgba, (x, y))


def draw_shadow(canvas, box, radius, shadow):
    if not shadow:
        return
    x, y, w, h = [int(round(v)) for v in box]
    if w <= 0 or h <= 0:
        return
    sh = shadow
    layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    r, g, b = hex_rgb(sh.get("color", "#000000"))
    a = alpha_of(sh.get("color", "#000000"))
    ox, oy = int(sh.get("x", 0)), int(sh.get("y", 0))
    rad = radius if isinstance(radius, (int, float)) else 0
    d.rounded_rectangle([x + ox, y + oy, x + ox + w, y + oy + h],
                        radius=max(0, rad), fill=(r, g, b, a))
    blur = max(0, sh.get("blur", 0)) / 2.0
    if blur > 0:
        layer = layer.filter(ImageFilter.GaussianBlur(blur))
    canvas.alpha_composite(layer)


def wrap_text(draw, text, font, max_w):
    """英文按单词断，中文按字符断，混排时逐词尝试"""
    lines = []
    for para in str(text).split("\n"):
        if not para:
            lines.append("")
            continue
        # 拆成"词"：连续的英文/数字算一个词，中文按单字，空格单独保留
        tokens = []
        buf = ""
        for ch in para:
            if ch == " ":
                if buf:
                    tokens.append(buf)
                    buf = ""
                tokens.append(" ")
            elif ord(ch) > 0x2E80:  # 中日韩字符
                if buf:
                    tokens.append(buf)
                    buf = ""
                tokens.append(ch)
            else:
                buf += ch
        if buf:
            tokens.append(buf)

        cur = ""
        for tk in tokens:
            trial = cur + tk
            if draw.textlength(trial.rstrip(), font=font) <= max_w or not cur.strip():
                cur = trial
            else:
                lines.append(cur.rstrip())
                cur = tk if tk != " " else ""
        lines.append(cur.rstrip())
    return lines


def draw_text(canvas, box, node):
    x, y, w = box[0], box[1], box[2]
    text = node.get("text", "")
    size = float(node.get("size", 28))
    weight = int(node.get("weight", 400))
    color = node.get("color", "#000000")
    align = str(node.get("align", "left")).lower()
    lh_raw = node.get("lineHeight", 1.4)
    lh = size * lh_raw if isinstance(lh_raw, (int, float)) and lh_raw <= 3 else (
        lh_raw if isinstance(lh_raw, (int, float)) else size * 1.4)
    opacity = node.get("opacity", 1)
    font = get_font(size, weight, node.get("fontFamily"))

    tmp = Image.new("RGBA", (10, 10))
    td = ImageDraw.Draw(tmp)
    auto = str(node.get("autoResize", "HEIGHT")).upper()
    if auto == "WIDTH_AND_HEIGHT":
        # 宽度自适应：只按显式换行符断行，不按 w 折行
        lines = [ln for ln in str(text).split("\n")]
    else:
        lines = wrap_text(td, text, font, max(1, w))
    if auto == "WIDTH_AND_HEIGHT":
        real_w = max([td.textlength(ln, font=font) for ln in lines] + [10])
        w = max(w, real_w)

    line_h = max(lh, size * 0.8)
    total_h = max(1, int(len(lines) * line_h + size * 0.6))
    layer = Image.new("RGBA", (max(1, int(w)), total_h), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    grad = node.get("fill") if isinstance(node.get("fill"), dict) else None
    r, g, b = hex_rgb(color)
    a = int(alpha_of(color) * (opacity if isinstance(opacity, (int, float)) else 1))
    mask = Image.new("L", layer.size, 0) if grad else None
    md = ImageDraw.Draw(mask) if grad else None
    for i, line in enumerate(lines):
        lw = d.textlength(line, font=font)
        if align == "center":
            tx = (w - lw) / 2
        elif align == "right":
            tx = w - lw
        else:
            tx = 0
        ty = i * line_h
        if grad:
            md.text((tx, ty), line, font=font, fill=255)
        else:
            d.text((tx, ty), line, font=font, fill=(r, g, b, a))
    if grad:
        paint = gradient_layer(max(1, int(w)), total_h,
                              grad.get("stops") or [], grad.get("angle", 0))
        paint.putalpha(mask.point(lambda v: int(v * a / 255.0)))
        layer.alpha_composite(paint)
    canvas.alpha_composite(layer, (int(x), int(y)))


def draw_image(canvas, box, node, base_dir):
    x, y, w, h = [int(round(v)) for v in box]
    if w <= 0 or h <= 0:
        return
    src = node.get("src")
    path = None
    if src:
        cand = src if os.path.isabs(src) else os.path.join(base_dir, src)
        if os.path.exists(cand):
            path = cand
    if not path:
        paste_shape(canvas, box, node.get("radius", 0), "#F2F3F5", node.get("opacity", 1))
        d = ImageDraw.Draw(canvas)
        d.line([x + w * 0.1, y + h * 0.1, x + w * 0.9, y + h * 0.9], fill=(210, 214, 222, 160), width=2)
        d.line([x + w * 0.9, y + h * 0.1, x + w * 0.1, y + h * 0.9], fill=(210, 214, 222, 160), width=2)
        return
    try:
        im = Image.open(path)
        if im.mode != "RGBA":
            im = im.convert("RGBA")
    except Exception:
        return
    # FILL：按目标比例居中裁剪
    fit = node.get("fit", "FILL")
    if fit == "FILL":
        sr, tr = im.width / im.height, w / h
        if sr > tr:
            nw = int(im.height * tr)
            im = im.crop(((im.width - nw) // 2, 0, (im.width + nw) // 2, im.height))
        else:
            nh = int(im.width / tr)
            im = im.crop((0, (im.height - nh) // 2, im.width, (im.height + nh) // 2))
    im = im.resize((w, h), Image.LANCZOS)
    mask = rounded_mask(w, h, node.get("radius", 0))
    a = im.split()[-1]
    combined = Image.composite(a, Image.new("L", (w, h), 0), mask)
    im.putalpha(combined)
    op = node.get("opacity", 1)
    if isinstance(op, (int, float)) and op < 1:
        im.putalpha(im.split()[-1].point(lambda v: int(v * op)))
    canvas.alpha_composite(im, (x, y))


_ICONS_CACHE = None


def load_icons():
    """从 plugin/code.js 里读 ICONS，保证预览和插件用的是同一份图标数据"""
    global _ICONS_CACHE
    if _ICONS_CACHE is not None:
        return _ICONS_CACHE
    import re as _re
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "plugin", "code.js")
    table = {}
    try:
        src = open(p, encoding="utf-8").read()
        i = src.find("var ICONS")
        j = src.find("\n};", i)
        seg = src[i:j]
        for m in _re.finditer(r"([A-Za-z][A-Za-z0-9_]*)\s*:\s*'([^']*)'", seg):
            table[m.group(1)] = m.group(2)
    except Exception:
        pass
    _ICONS_CACHE = table
    return table


def draw_icon(canvas, box, node):
    x, y, w, h = [int(round(v)) for v in box]
    color = hex_rgb(node.get("color", "#86909C"))
    a = alpha_of(node.get("color", "#86909C"))
    name = str(node.get("icon", ""))
    svg = load_icons().get(name)
    if svg:
        try:
            import svg_icon
            strokes, closed = svg_icon.parse_svg(svg)
            scale = min(w, h) / 24.0
            ox = x + (w - 24 * scale) / 2.0
            oy = y + (h - 24 * scale) / 2.0
            lw = max(1, int(round(float(node.get("strokeWidth", 2)) * scale)))
            layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
            dr = ImageDraw.Draw(layer)
            col = (color[0], color[1], color[2], a)
            for k, poly in enumerate(strokes):
                pts = [(ox + px * scale, oy + py * scale) for (px, py) in poly]
                if len(pts) < 2:
                    continue
                if closed[k]:
                    pts = pts + [pts[0]]
                dr.line(pts, fill=col, width=lw, joint="curve")
                # 圆角端点：在每个拐点补一个圆
                r = lw / 2.0
                for (px_, py_) in pts:
                    dr.ellipse([px_ - r, py_ - r, px_ + r, py_ + r], fill=col)
            if node.get("opacity", 1) < 1:
                al = layer.split()[-1].point(lambda v: int(v * node.get("opacity", 1)))
                layer.putalpha(al)
            canvas.alpha_composite(layer)
            return
        except Exception:
            pass
    # 兜底：圆角方块占位
    d = ImageDraw.Draw(canvas)
    r = max(2, int(min(w, h) * 0.18))
    inset = int(min(w, h) * 0.06)
    d.rounded_rectangle([x + inset, y + inset, x + w - inset, y + h - inset],
                        radius=r, outline=(color[0], color[1], color[2], a), width=2)
    f = get_font(max(8, min(w, h) * 0.3), 400)
    tw = d.textlength(name[:2], font=f)
    d.text((x + (w - tw) / 2, y + h / 2 - min(w, h) * 0.2), name[:2],
           font=f, fill=(color[0], color[1], color[2], a))


def render_node(canvas, node, ox, oy, base_dir, clip_box=None):
    t = str(node.get("type", "")).lower()
    x = ox + float(node.get("x", 0) or 0)
    y = oy + float(node.get("y", 0) or 0)
    w = float(node.get("w", 0) or 0)
    h = float(node.get("h", 0) or 0)
    opacity = node.get("opacity", 1)
    if node.get("visible") is False:
        return
    box = (x, y, w, h)

    if t in ("rect", "rectangle"):
        if node.get("shadow"):
            draw_shadow(canvas, box, node.get("radius", 0), node["shadow"])
        paste_shape(canvas, box, node.get("radius", 0), node.get("fill"), opacity, node.get("stroke"))
        for c in node.get("children") or []:
            render_node(canvas, c, x, y, base_dir)
        return

    if t in ("frame", "group"):
        if node.get("shadow"):
            draw_shadow(canvas, box, node.get("radius", 0), node["shadow"])
        if node.get("fill"):
            paste_shape(canvas, box, node.get("radius", 0), node.get("fill"), opacity, node.get("stroke"))
        inner = canvas
        if node.get("clip") is not False and w > 0 and h > 0:
            # 裁剪：渲染到独立图层再贴回
            sub = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
            for c in node.get("children") or []:
                render_node(sub, c, x, y, base_dir)
            mask = Image.new("L", canvas.size, 0)
            md = ImageDraw.Draw(mask)
            r = node.get("radius", 0) if isinstance(node.get("radius", 0), (int, float)) else 0
            md.rounded_rectangle([int(x), int(y), int(x + w), int(y + h)],
                                 radius=max(0, int(r)), fill=255)
            sub.putalpha(Image.composite(sub.split()[-1], Image.new("L", canvas.size, 0), mask))
            canvas.alpha_composite(sub)
        else:
            for c in node.get("children") or []:
                render_node(canvas, c, x, y, base_dir)
        return

    if t == "text":
        draw_text(canvas, box, node)
        return

    if t == "image":
        draw_image(canvas, box, node, base_dir)
        return

    if t == "icon":
        draw_icon(canvas, box, node)
        return

    if t == "line":
        paste_shape(canvas, (x, y, w, max(1, h)), node.get("radius", 0),
                    node.get("color", "#E5E6EB"), opacity)
        return

    if t in ("ellipse", "circle"):
        if node.get("shadow"):
            draw_shadow(canvas, box, min(w, h) / 2, node["shadow"])
        paste_shape(canvas, box, min(w, h) / 2, node.get("fill"), opacity, node.get("stroke"))
        for c in node.get("children") or []:
            render_node(canvas, c, x, y, base_dir)
        return


def render(spec, base_dir):
    page = spec.get("page") or {}
    w = int(page.get("w") or 750)
    h = int(page.get("h") or 1624)
    canvas = Image.new("RGBA", (w, h), (255, 255, 255, 255))
    bg = page.get("background")
    if bg:
        paste_shape(canvas, (0, 0, w, h), 0, bg)
    for node in page.get("children") or []:
        render_node(canvas, node, 0, 0, base_dir)
    return canvas


def make_compare(original_path, rendered, out_path):
    orig = Image.open(original_path).convert("RGB")
    rend = rendered.convert("RGB")
    if orig.size != rend.size:
        orig = orig.resize(rend.size, Image.LANCZOS)
    gap = 24
    canvas = Image.new("RGB", (orig.width * 2 + gap, orig.height + 28), (245, 246, 248))
    canvas.paste(orig, (0, 28))
    canvas.paste(rend, (orig.width + gap, 28))
    d = ImageDraw.Draw(canvas)
    f = get_font(14, 600)
    d.text((8, 4), "原图", font=f, fill=(60, 66, 78))
    d.text((orig.width + gap + 8, 4), "还原", font=f, fill=(60, 66, 78))
    cmp_path = out_path.replace(".png", "_cmp.png")
    canvas.save(cmp_path)

    # 差异热力图
    diff = Image.new("RGB", rend.size)
    dp = diff.load()
    op = orig.convert("RGB").load()
    rp = rend.load()
    total = 0
    for yy in range(rend.height):
        for xx in range(rend.width):
            a, b = op[xx, yy], rp[xx, yy]
            dd = abs(a[0] - b[0]) + abs(a[1] - b[1]) + abs(a[2] - b[2])
            total += dd
            v = min(255, dd)
            dp[xx, yy] = (255, 255 - v, 255 - v) if dd > 40 else (245, 245, 245)
    diff_path = out_path.replace(".png", "_heat.png")
    diff.save(diff_path)
    return diff_path, total / (rend.width * rend.height * 3)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("spec")
    ap.add_argument("--out", default="preview.png")
    ap.add_argument("--compare", help="原示意图，生成并排对比与差异热力图")
    args = ap.parse_args()

    with open(args.spec, "r", encoding="utf-8") as f:
        spec = json.load(f)

    base_dir = os.path.dirname(os.path.abspath(args.spec))
    # spec 通常在 specs/ 下，切图相对工作区根目录
    if not os.path.isdir(os.path.join(base_dir, "assets")) and \
       os.path.isdir(os.path.join(os.path.dirname(base_dir), "assets")):
        base_dir = os.path.dirname(base_dir)

    img = render(spec, base_dir)
    os.makedirs(os.path.dirname(os.path.abspath(args.out)) or ".", exist_ok=True)
    img.convert("RGB").save(args.out)
    print("预览已生成: %s  (%dx%d)" % (args.out, img.width, img.height))

    if args.compare and os.path.exists(args.compare):
        heat, score = make_compare(args.compare, img, args.out)
        print("对比图: %s" % args.out.replace(".png", "_cmp.png"))
        print("差异热力图: %s" % heat)
        print("平均色差: %.1f / 255  (低于 12 算贴合)" % score)


if __name__ == "__main__":
    main()
