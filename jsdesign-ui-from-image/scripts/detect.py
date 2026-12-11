#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
版面自动测量 —— 别再目测了，让程序报数。

原理：对每一行像素，取该行的中位色当作「背景色」，再找出与背景差异超过
阈值的连续列区间。连续若干行有相似区间，就合并成一个「内容带」。
每个带给出精确的 y 起止、x 起止、主色、填充率——写 spec 时直接抄。

    python detect.py 图.png --rect 45,212,302,1010 --json out/bands.json
    python detect.py 图.png --rect 45,212,302,1010 --min-h 6 --tol 20

参数含义：
    --tol     与背景的色差阈值（默认 18，照片区可调高到 30）
    --min-h   最小行带高度，过滤噪点（默认 4）
    --gap     上下两个带之间允许的空隙，小于它认为是一体的（默认 2）
"""
import argparse
import json
import os
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

from PIL import Image


def hexof(rgb):
    return "#%02X%02X%02X" % (int(rgb[0]), int(rgb[1]), int(rgb[2]))


def median_color(seq):
    n = len(seq)
    if not n:
        return (0, 0, 0)
    r = sorted(p[0] for p in seq)[n // 2]
    g = sorted(p[1] for p in seq)[n // 2]
    b = sorted(p[2] for p in seq)[n // 2]
    return (r, g, b)


def analyze(im, rect, tol, min_h, gap):
    x1, y1, w, h = rect
    x2, y2 = x1 + w, y1 + h
    im = im.convert("RGB")
    W, H = im.size
    x1, y1 = max(0, x1), max(0, y1)
    x2, y2 = min(W, x2), min(H, y2)
    allpx = list(im.getdata())

    rows = []
    for y in range(y1, y2):
        base = y * W
        row = allpx[base + x1: base + x2]
        if not row:
            continue
        bg = median_color(row)
        # 找出与背景差异大的列
        first = last = -1
        count = 0
        for i, p in enumerate(row):
            if abs(p[0] - bg[0]) + abs(p[1] - bg[1]) + abs(p[2] - bg[2]) > tol:
                if first < 0:
                    first = i
                last = i
                count += 1
        if first < 0:
            rows.append(None)
        else:
            cover = count / len(row)
            rows.append((first + x1, last + x1, bg, cover))

    # 合并连续行
    bands = []
    cur = None
    for i, r in enumerate(rows):
        y = y1 + i
        if r is None:
            if cur and (y - cur["y2"]) > gap:
                bands.append(cur)
                cur = None
            continue
        if cur is None:
            cur = {"y1": y, "y2": y + 1, "x1": r[0], "x2": r[1],
                   "cover": r[3], "bg": r[2]}
        else:
            cur["y2"] = y + 1
            cur["x1"] = min(cur["x1"], r[0])
            cur["x2"] = max(cur["x2"], r[1])
            cur["cover"] = max(cur["cover"], r[3])
    if cur:
        bands.append(cur)

    out = []
    for b in bands:
        bh = b["y2"] - b["y1"]
        if bh < min_h:
            continue
        out.append({
            "y": b["y1"] - y1,
            "h": bh,
            "x": b["x1"] - x1,
            "w": b["x2"] - b["x1"] + 1,
            "abs": [b["x1"], b["y1"], b["x2"] - b["x1"] + 1, bh],
            "cover": round(b["cover"], 2),
            "bg": hexof(b["bg"]),
        })
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("image")
    ap.add_argument("--rect", required=True, help="x,y,w,h（屏幕区域）")
    ap.add_argument("--tol", type=int, default=18)
    ap.add_argument("--min-h", type=int, default=4)
    ap.add_argument("--gap", type=int, default=2)
    ap.add_argument("--json")
    args = ap.parse_args()

    rect = [int(v) for v in args.rect.split(",")]
    im = Image.open(args.image)
    bands = analyze(im, rect, args.tol, args.min_h, args.gap)

    if args.json:
        os.makedirs(os.path.dirname(os.path.abspath(args.json)) or ".", exist_ok=True)
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump({"rect": rect, "bands": bands}, f, ensure_ascii=False, indent=1)

    print("共 %d 个内容带（坐标相对屏幕左上角）" % len(bands))
    print("%-5s %-5s %-5s %-5s %-6s %s" % ("y", "h", "x", "w", "填充", "背景"))
    for b in bands:
        print("%-5d %-5d %-5d %-5d %-6.2f %s" % (b["y"], b["h"], b["x"], b["w"], b["cover"], b["bg"]))


if __name__ == "__main__":
    main()
