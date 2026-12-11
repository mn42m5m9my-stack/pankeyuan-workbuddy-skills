#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 .sketch 反渲染成 PNG —— 不装 Sketch 也能看到文件里到底有什么。

    python sketch_preview.py 首页.sketch --out preview.png

用途：验证导出的 .sketch 是否真的承载了设计（图层位置、填充、图片、文字），
而不是只看 JSON 结构对不对。渲染是近似实现（字体用系统字体代替）。
"""
import argparse
import io
import json
import os
import sys
import zipfile

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

from PIL import Image, ImageDraw

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from render_preview import (  # noqa: E402
    get_font, hex_rgb, alpha_of, gradient_layer, rounded_mask, draw_shadow,
)


def color_of(c, default=255):
    if not isinstance(c, dict):
        return (0, 0, 0, default)
    return (int(round(c.get("red", 0) * 255)),
            int(round(c.get("green", 0) * 255)),
            int(round(c.get("blue", 0) * 255)),
            int(round(c.get("alpha", 1) * 255)))


def fills_to_paint(style, w, h):
    """style.fills -> RGBA 图层（支持纯色和线性渐变）"""
    for f in (style or {}).get("fills") or []:
        if not f.get("isEnabled", True):
            continue
        if f.get("fillType") == 0:
            layer = Image.new("RGBA", (max(1, w), max(1, h)), color_of(f.get("color")))
            return layer
        if f.get("fillType") == 1:
            g = f.get("gradient") or {}
            stops = []
            for st in g.get("stops") or []:
                c = color_of(st.get("color"))
                stops.append({"at": st.get("position", 0),
                              "color": "#%02X%02X%02X" % (c[0], c[1], c[2])})
            # Sketch 的 from/to 是单位坐标，换算成 CSS 角度
            import math
            fx, fy = _pt(g.get("from", "{0.5, 0}"))
            tx, ty = _pt(g.get("to", "{0.5, 1}"))
            ang = math.degrees(math.atan2(tx - fx, -(ty - fy))) % 360
            return gradient_layer(max(1, w), max(1, h), stops, ang)
    return None


def _pt(s):
    s = str(s).strip("{}")
    parts = [p.strip() for p in s.split(",")]
    try:
        return float(parts[0]), float(parts[1])
    except Exception:
        return 0.0, 0.0


def shadow_alpha(style):
    for s in (style or {}).get("shadows") or []:
        if s.get("isEnabled", True):
            c = color_of(s.get("color"))
            return (c[0], c[1], c[2], c[3]), s
    return None, None


def draw_shape(canvas, box, lay):
    x, y, w, h = [int(round(v)) for v in box]
    if w <= 0 or h <= 0:
        return
    style = lay.get("style") or {}
    rad = 0
    for c in lay.get("layers") or []:
        if c.get("_class") in ("rectangle", "oval"):
            if c.get("_class") == "oval":
                rad = min(w, h) // 2
            else:
                rad = int(round(c.get("fixedRadius") or 0))
            break
    col, sh = shadow_alpha(style)
    if sh:
        draw_shadow(canvas, (x, y, w, h), rad,
                    {"color": "#%02X%02X%02X%02X" % col,
                     "x": sh.get("offsetX", 0), "y": sh.get("offsetY", 4),
                     "blur": sh.get("blurRadius", 8), "spread": sh.get("spread", 0)})
    paint = fills_to_paint(style, w, h)
    if paint is None:
        return
    mask = rounded_mask(w, h, rad)
    canvas.paste(paint, (x, y), mask)


def draw_path_group(canvas, box, lay):
    """图标：group 里若干 shapePath，用 border 当描边"""
    x, y = box[0], box[1]
    w, h = box[2], box[3]
    style = lay.get("style") or {}
    borders = [b for b in style.get("borders") or [] if b.get("isEnabled", True)]
    if not borders:
        return
    b = borders[0]
    c = color_of(b.get("color"))
    tw = max(1, int(round(b.get("thickness", 2))))
    layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    for ch in lay.get("layers") or []:
        pts = []
        for cp in ch.get("points") or []:
            px, py = _pt(cp.get("point"))
            pts.append((x + px * w, y + py * h))
        if len(pts) < 2:
            continue
        if ch.get("isClosed"):
            pts = pts + [pts[0]]
        d.line(pts, fill=c, width=tw, joint="curve")
        r = tw / 2.0
        for (px, py) in pts:
            d.ellipse([px - r, py - r, px + r, py + r], fill=c)
    canvas.alpha_composite(layer)


def draw_text(canvas, box, lay):
    x, y, w, h = box
    a = lay.get("attributedString") or {}
    s = a.get("string") or ""
    if not s:
        return
    attrs = ((a.get("attributes") or [{}])[0].get("attributes") or {})
    fd = (attrs.get("MSAttributedStringFontAttribute") or {}).get("attributes") or {}
    size = float(fd.get("size") or 28)
    color = color_of(attrs.get("MSAttributedStringColorAttribute"))
    para = attrs.get("paragraphStyle") or {}
    align = para.get("alignment", 0)
    lh = para.get("maximumLineHeight") or size * 1.4
    font = get_font(size, 400)
    d = ImageDraw.Draw(canvas)
    for i, line in enumerate(s.split("\n")):
        lw = d.textlength(line, font=font)
        if align == 2:
            tx = x + (w - lw) / 2.0
        elif align == 1:
            tx = x + w - lw
        else:
            tx = x
        d.text((tx, y + i * lh), line, font=font, fill=color)


def draw_bitmap(canvas, box, lay, z):
    ref = (lay.get("image") or {}).get("_ref")
    if not ref or ref not in z.namelist():
        return
    im = Image.open(io.BytesIO(z.read(ref))).convert("RGBA")
    w, h = int(round(box[2])), int(round(box[3]))
    if w <= 0 or h <= 0:
        return
    im = im.resize((w, h), Image.LANCZOS)
    rad = float(lay.get("fixedRadius") or 0)
    if rad > 0:
        canvas.paste(im, (int(round(box[0])), int(round(box[1]))),
                     rounded_mask(w, h, int(rad)))
    else:
        canvas.alpha_composite(im, (int(round(box[0])), int(round(box[1]))))


def render_sketch(path):
    z = zipfile.ZipFile(path)
    doc = json.loads(z.read("document.json").decode("utf-8"))
    page_ref = doc["pages"][0]["_ref"]
    page = json.loads(z.read(page_ref + ".json").decode("utf-8"))

    artboards = [l for l in page.get("layers") or [] if l.get("_class") == "artboard"]
    if not artboards:
        raise SystemExit("文件里没有画板")
    ab = artboards[0]
    W = int(round(ab["frame"]["width"]))
    H = int(round(ab["frame"]["height"]))
    bg = color_of(ab.get("backgroundColor")) if ab.get("hasBackgroundColor") else (255, 255, 255, 255)
    canvas = Image.new("RGBA", (W, H), bg)

    def walk(lay, ox, oy):
        f = lay.get("frame") or {}
        x, y = ox + f.get("x", 0), oy + f.get("y", 0)
        w, h = f.get("width", 0), f.get("height", 0)
        cls = lay.get("_class")
        if cls == "bitmap":
            draw_bitmap(canvas, (x, y, w, h), lay, z)
        elif cls == "shapeGroup":
            draw_shape(canvas, (x, y, w, h), lay)
        elif cls == "group":
            kids = lay.get("layers") or []
            if kids and all(k.get("_class") == "shapePath" for k in kids):
                draw_path_group(canvas, (x, y, w, h), lay)
            else:
                for k in kids:
                    walk(k, x, y)
        elif cls == "text":
            draw_text(canvas, (x, y, w, h), lay)

    for l in ab.get("layers") or []:
        walk(l, 0, 0)
    return canvas.convert("RGB")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("sketch")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    im = render_sketch(args.sketch)
    os.makedirs(os.path.dirname(os.path.abspath(args.out)) or ".", exist_ok=True)
    im.save(args.out)
    print("已渲染: %s (%dx%d)" % (args.out, im.size[0], im.size[1]))


if __name__ == "__main__":
    main()
