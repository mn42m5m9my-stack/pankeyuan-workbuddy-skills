#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
示意图体检工具 —— 让 AI 读图时有据可依，而不是靠猜。

子命令：
    info     尺寸 / 主色板 / 四角色值
    grid     叠加坐标网格与刻度（AI 靠这张图读坐标）
    sample   采样若干点或区域的平均色
    scan     沿一条线扫描颜色跳变，定位卡片/分割线边界
    crop     裁一块出来（可放大），用于看细节或切图
    boxes    在指定区域内做行列投影，找出色块边界

所有结果同时写 JSON 到文件（--json），避免终端编码问题。
"""
import argparse
import json
import os
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

from PIL import Image, ImageDraw, ImageFont


def load(path):
    im = Image.open(path)
    if im.mode in ("RGBA", "LA", "P"):
        im = im.convert("RGBA")
        bg = Image.new("RGB", im.size, (255, 255, 255))
        bg.paste(im, mask=im.split()[-1])
        return bg
    return im.convert("RGB")


def hexof(rgb):
    return "#%02X%02X%02X" % (int(rgb[0]), int(rgb[1]), int(rgb[2]))


def find_font(size):
    cands = [
        "C:/Windows/Fonts/arialbd.ttf",
        "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/msyhbd.ttc",
        "C:/Windows/Fonts/msyh.ttc",
        "/System/Library/Fonts/Helvetica.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ]
    for c in cands:
        if os.path.exists(c):
            try:
                return ImageFont.truetype(c, size)
            except Exception:
                continue
    return ImageFont.load_default()


def emit(payload, json_path=None, human=None):
    if json_path:
        os.makedirs(os.path.dirname(os.path.abspath(json_path)) or ".", exist_ok=True)
        with open(json_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
    if human:
        print(human)
    else:
        print(json.dumps(payload, ensure_ascii=False, indent=2))


# ----------------------------------------------------------------------
# info
# ----------------------------------------------------------------------
def cmd_info(args):
    im = load(args.image)
    w, h = im.size

    # 主色板：量化到 N 色后按面积排序
    small = im.resize((min(w, 400), int(min(w, 400) * h / w))) if w > 400 else im
    q = small.quantize(colors=args.colors, method=Image.MEDIANCUT).convert("RGB")
    counts = {}
    for px in q.getdata():
        counts[px] = counts.get(px, 0) + 1
    total = sum(counts.values())
    palette = []
    for rgb, cnt in sorted(counts.items(), key=lambda kv: -kv[1])[: args.colors]:
        palette.append({"hex": hexof(rgb), "pct": round(cnt * 100.0 / total, 1)})

    corners = {
        "leftTop": hexof(im.getpixel((1, 1))),
        "rightTop": hexof(im.getpixel((w - 2, 1))),
        "leftBottom": hexof(im.getpixel((1, h - 2))),
        "rightBottom": hexof(im.getpixel((w - 2, h - 2))),
        "center": hexof(im.getpixel((w // 2, h // 2))),
    }

    payload = {"image": os.path.abspath(args.image), "width": w, "height": h,
               "palette": palette, "corners": corners}

    human = [
        "尺寸: %d x %d   (比例 %.3f)" % (w, h, w / h),
        "主色板:",
    ]
    for p in palette:
        human.append("  %s  %5.1f%%" % (p["hex"], p["pct"]))
    human.append("取样点: " + ", ".join("%s=%s" % (k, v) for k, v in corners.items()))
    emit(payload, args.json, "\n".join(human))


# ----------------------------------------------------------------------
# grid
# ----------------------------------------------------------------------
def cmd_grid(args):
    im = load(args.image).convert("RGB")
    w, h = im.size
    step = args.step
    canvas = Image.new("RGB", (w + 44, h + 28), (255, 255, 255))
    canvas.paste(im, (44, 0))

    d = ImageDraw.Draw(canvas, "RGBA")
    f_small = find_font(10)
    f_tick = find_font(11)

    # 细网格
    x = 0
    while x <= w:
        major = (x % (step * 2) == 0)
        color = (255, 0, 128, 70) if major else (0, 120, 255, 34)
        d.line([(44 + x, 0), (44 + x, h)], fill=color, width=1)
        x += step
    y = 0
    while y <= h:
        major = (y % (step * 2) == 0)
        color = (255, 0, 128, 70) if major else (0, 120, 255, 34)
        d.line([(44, y), (44 + w, y)], fill=color, width=1)
        y += step

    # 刻度数字（每 step*2 标一次，避免拥挤）
    step_label = max(step, args.label_step)
    x = 0
    while x <= w:
        tw = d.textlength(str(x), font=f_tick)
        d.rectangle([44 + x - tw / 2 - 2, h + 2, 44 + x + tw / 2 + 2, h + 14], fill=(255, 255, 255))
        d.text((44 + x - tw / 2, h + 2), str(x), font=f_tick, fill=(210, 0, 90))
        x += step_label
    y = 0
    while y <= h:
        tw = d.textlength(str(y), font=f_tick)
        d.rectangle([2, y - 6, 40, y + 6], fill=(255, 255, 255))
        d.text((40 - tw, y - 6), str(y), font=f_tick, fill=(210, 0, 90))
        y += step_label

    # 外框
    d.rectangle([44, 0, 44 + w - 1, h - 1], outline=(255, 0, 128, 160), width=1)

    out = args.out or (os.path.splitext(args.image)[0] + "_grid.png")
    canvas.save(out)
    emit({"out": os.path.abspath(out), "width": canvas.size[0], "height": canvas.size[1],
          "grid_step": step, "offset_x": 44},
         args.json, "网格图已保存: %s  (每格 %dpx，红线为 %dpx)" % (out, step, step * 2))


# ----------------------------------------------------------------------
# sample
# ----------------------------------------------------------------------
def cmd_sample(args):
    im = load(args.image)
    w, h = im.size
    results = []
    for token in args.points.split():
        parts = token.split(",")
        if len(parts) < 2:
            continue
        x, y = int(float(parts[0])), int(float(parts[1]))
        r = int(parts[2]) if len(parts) > 2 else 0
        x = max(0, min(w - 1, x))
        y = max(0, min(h - 1, y))
        if r > 0:
            box = (max(0, x - r), max(0, y - r), min(w, x + r + 1), min(h, y + r + 1))
            crop = im.crop(box)
            px = list(crop.getdata())
            n = len(px)
            avg = tuple(sum(p[i] for p in px) // n for i in range(3))
            results.append({"point": [x, y], "radius": r, "hex": hexof(avg),
                            "rgb": list(avg), "mode": "avg"})
        else:
            px = im.getpixel((x, y))
            results.append({"point": [x, y], "hex": hexof(px), "rgb": list(px), "mode": "point"})
    emit({"samples": results}, args.json,
         "\n".join("%d,%d -> %s" % (s["point"][0], s["point"][1], s["hex"]) for s in results))


# ----------------------------------------------------------------------
# scan
# ----------------------------------------------------------------------
def diff(a, b):
    return abs(a[0] - b[0]) + abs(a[1] - b[1]) + abs(a[2] - b[2])


def cmd_scan(args):
    im = load(args.image)
    w, h = im.size
    threshold = args.threshold
    hits = []

    if args.rect:
        x1, y1, x2, y2 = [int(v) for v in args.rect.split(",")]
    else:
        x1, y1, x2, y2 = 0, 0, w, h

    # axis=y 表示沿竖直方向扫描（固定 x，找 y 方向的分界）
    # axis=x 表示沿水平方向扫描（固定 y，找 x 方向的分界）
    if args.axis == "y":
        for x in range(x1, min(x2, w)):
            prev = None
            for y in range(y1, min(y2, h)):
                px = im.getpixel((x, y))
                if prev is not None and diff(px, prev) > threshold:
                    hits.append({"x": x, "y": y, "from": hexof(prev), "to": hexof(px)})
                prev = px
    else:
        for y in range(y1, min(y2, h)):
            prev = None
            for x in range(x1, min(x2, w)):
                px = im.getpixel((x, y))
                if prev is not None and diff(px, prev) > threshold:
                    hits.append({"x": x, "y": y, "from": hexof(prev), "to": hexof(px)})
                prev = px

    # 聚合同一坐标的跳变
    agg = {}
    for hit in hits:
        key = hit["y"] if args.axis == "y" else hit["x"]
        agg.setdefault(key, []).append(hit)
    lines = []
    for key in sorted(agg):
        g = agg[key]
        lines.append({"at": key, "count": len(g),
                      "span": sorted(set(i["x"] if args.axis == "y" else i["y"] for i in g))[:2],
                      "sample": g[0]["to"]})

    payload = {"axis": args.axis, "rect": [x1, y1, x2, y2],
               "threshold": threshold, "lines": lines[:120]}
    human = ["沿 %s 轴扫描，跳变 %d 处" % (args.axis, len(lines))]
    for ln in lines[:40]:
        human.append("  %-6d 跨度 %s  %s" % (ln["at"], ln["span"], ln["sample"]))
    emit(payload, args.json, "\n".join(human))


# ----------------------------------------------------------------------
# crop
# ----------------------------------------------------------------------
def cmd_crop(args):
    im = load(args.image)
    x, y, ww, hh = [int(v) for v in args.rect.split(",")]
    box = (x, y, x + ww, y + hh)
    part = im.crop(box)
    if args.scale and args.scale != 1:
        part = part.resize((int(part.width * args.scale), int(part.height * args.scale)),
                           Image.LANCZOS)
    out = args.out or "crop_%d_%d.png" % (x, y)
    part.save(out)
    emit({"out": os.path.abspath(out), "rect": [x, y, ww, hh], "scale": args.scale or 1},
         args.json, "已裁切: %s  (%dx%d%s)" % (out, part.width, part.height,
                                              " 放大%.1fx" % args.scale if args.scale and args.scale != 1 else ""))


# ----------------------------------------------------------------------
# boxes —— 区域内行列投影找色块边界
# ----------------------------------------------------------------------
def cmd_boxes(args):
    im = load(args.image)
    w, h = im.size
    x1, y1, x2, y2 = [int(v) for v in args.rect.split(",")]
    x2, y2 = min(x2, w), min(y2, h)
    region = im.crop((x1, y1, x2, y2))
    rw, rh = region.size
    px = region.load()

    # 每行/每列与首行首列的差异，找边界
    def row_sig(y):
        s = [0, 0, 0]
        for x in range(0, rw, max(1, rw // 40)):
            p = px[x, y]
            s[0] += p[0]; s[1] += p[1]; s[2] += p[2]
        n = len(range(0, rw, max(1, rw // 40)))
        return tuple(v // n for v in s)

    def col_sig(x):
        s = [0, 0, 0]
        for y in range(0, rh, max(1, rh // 40)):
            p = px[x, y]
            s[0] += p[0]; s[1] += p[1]; s[2] += p[2]
        n = len(range(0, rh, max(1, rh // 40)))
        return tuple(v // n for v in s)

    rows, cols = [], []
    prev = None
    for y in range(rh):
        sig = row_sig(y)
        if prev is not None and diff(sig, prev) > args.threshold:
            rows.append({"at": y1 + y, "color": hexof(sig)})
        prev = sig
    prev = None
    for x in range(rw):
        sig = col_sig(x)
        if prev is not None and diff(sig, prev) > args.threshold:
            cols.append({"at": x1 + x, "color": hexof(sig)})
        prev = sig

    payload = {"rect": [x1, y1, x2, y2], "row_edges": rows[:60], "col_edges": cols[:60]}
    human = ["水平边界: " + ", ".join(str(r["at"]) for r in rows[:30]),
             "垂直边界: " + ", ".join(str(c["at"]) for c in cols[:30])]
    emit(payload, args.json, "\n".join(human))


# ----------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser(description="示意图体检工具")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("info"); p.add_argument("image"); p.add_argument("--json")
    p.add_argument("--colors", type=int, default=12); p.set_defaults(func=cmd_info)

    p = sub.add_parser("grid"); p.add_argument("image"); p.add_argument("--out")
    p.add_argument("--step", type=int, default=25); p.add_argument("--label-step", type=int, default=50)
    p.add_argument("--json"); p.set_defaults(func=cmd_grid)

    p = sub.add_parser("sample"); p.add_argument("image"); p.add_argument("--points", required=True)
    p.add_argument("--json"); p.set_defaults(func=cmd_sample)

    p = sub.add_parser("scan"); p.add_argument("image"); p.add_argument("--axis", choices=["x", "y"], default="y")
    p.add_argument("--rect"); p.add_argument("--threshold", type=int, default=24)
    p.add_argument("--json"); p.set_defaults(func=cmd_scan)

    p = sub.add_parser("crop"); p.add_argument("image"); p.add_argument("--rect", required=True)
    p.add_argument("--out"); p.add_argument("--scale", type=float, default=1)
    p.add_argument("--json"); p.set_defaults(func=cmd_crop)

    p = sub.add_parser("boxes"); p.add_argument("image"); p.add_argument("--rect", required=True)
    p.add_argument("--threshold", type=int, default=18)
    p.add_argument("--json"); p.set_defaults(func=cmd_boxes)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
