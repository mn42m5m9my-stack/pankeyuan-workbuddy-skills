#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
文字行检测 + 字号反推 —— 把「估字号」变成「量字号」。

原理（不依赖 OCR，因为 spec 里已经知道每段写的是什么）：
  1. 逐行算与「行中位色」的差异密度
  2. 密度在 2%~75% 之间的连续行 = 文字行（纯色块密度接近 0 或接近 100）
  3. 每行内找差异像素的 x 范围 → 得到该行的精确包围盒
  4. 用「行宽 / 字符数」和「行高 / 0.72」取较小值，反推字号

    python lines.py img/luckin.jpg --rect 0,0,883,1920 --json out/lines.json

输出每行的 y、高、x、宽、前景色、密度。写 spec 时按这些数字填。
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


def median(seq):
    n = len(seq)
    if not n:
        return (0, 0, 0)
    return tuple(sorted(p[i] for p in seq)[n // 2] for i in range(3))


def analyze(im, rect, tol, min_h, max_h, gap):
    x1, y1, w, h = rect
    x2, y2 = x1 + w, y1 + h
    im = im.convert("RGB")
    W, H = im.size
    x1, y1 = max(0, x1), max(0, y1)
    x2, y2 = min(W, x2), min(H, y2)
    px = list(im.getdata())

    rows = []
    for y in range(y1, y2):
        row = px[y * W + x1: y * W + x2]
        if len(row) < 10:
            rows.append(None)
            continue
        bg = median(row)
        first = last = -1
        cnt = 0
        # 前景色取差异最大的像素（用于报告文字颜色）
        best = None
        bestd = 0
        for i, p in enumerate(row):
            d = abs(p[0] - bg[0]) + abs(p[1] - bg[1]) + abs(p[2] - bg[2])
            if d > tol:
                if first < 0:
                    first = i
                last = i
                cnt += 1
                if d > bestd:
                    bestd = d
                    best = p
        density = cnt / float(len(row))
        if first < 0 or density < 0.02 or density > 0.75:
            rows.append(None)
        else:
            rows.append((first + x1, last + x1, density, bg, best or bg))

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
                   "density": r[2], "bg": r[3], "fg": r[4]}
        else:
            cur["y2"] = y + 1
            cur["x1"] = min(cur["x1"], r[0])
            cur["x2"] = max(cur["x2"], r[1])
            cur["density"] = max(cur["density"], r[2])
            cur["fg"] = r[4]
    if cur:
        bands.append(cur)

    # 行内按列切分成独立词块：同一行往往有多个不相干的元素
    def split_cols(b):
        y1b, y2b = b["y1"], b["y2"]
        cols = []
        for x in range(b["x1"], b["x2"] + 1):
            hit = False
            bg = b["bg"]
            for y in range(y1b, y2b):
                p = px[y * W + x]
                if abs(p[0] - bg[0]) + abs(p[1] - bg[1]) + abs(p[2] - bg[2]) > tol:
                    hit = True
                    break
            cols.append(hit)
        segs = []
        start = -1
        blanks = 0
        for i, h in enumerate(cols):
            if h:
                if start < 0:
                    start = i
                blanks = 0
            else:
                if start >= 0:
                    blanks += 1
                    if blanks > 25:  # 空白超过 25px 认为断开
                        segs.append((start, i - blanks))
                        start = -1
                        blanks = 0
        if start >= 0:
            segs.append((start, len(cols) - 1))
        return [(b["x1"] + a, b["x1"] + c) for a, c in segs if (c - a) >= 6]

    out = []
    for b in bands:
        bh = b["y2"] - b["y1"]
        if bh < min_h or bh > max_h:
            continue
        for sx, ex in split_cols(b):
            out.append({
                "y": b["y1"], "h": bh,
                "x": sx, "w": ex - sx + 1,
                "density": round(b["density"], 2),
                "bg": hexof(b["bg"]), "fg": hexof(b["fg"]),
            })
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("image")
    ap.add_argument("--rect", default=None, help="x,y,w,h，默认全图")
    ap.add_argument("--tol", type=int, default=40)
    ap.add_argument("--min-h", type=int, default=8)
    ap.add_argument("--max-h", type=int, default=90)
    ap.add_argument("--gap", type=int, default=2)
    ap.add_argument("--json")
    args = ap.parse_args()

    im = Image.open(args.image)
    rect = [int(v) for v in args.rect.split(",")] if args.rect else [0, 0, im.width, im.height]
    lines = analyze(im, rect, args.tol, args.min_h, args.max_h, args.gap)

    if args.json:
        os.makedirs(os.path.dirname(os.path.abspath(args.json)) or ".", exist_ok=True)
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump({"rect": rect, "lines": lines}, f, ensure_ascii=False, indent=1)

    print("检测到 %d 个文字行" % len(lines))
    print("%-6s %-5s %-6s %-5s %-6s %-9s %s" % ("y", "h", "x", "w", "密度", "文字色", "建议字号(中文)"))
    for ln in lines:
        sug = round(ln["w"] / max(1, ln["w"] * 0 + 1))  # 占位，具体字数由调用方给
        print("%-6d %-5d %-6d %-5d %-6.2f %-9s %s" % (
            ln["y"], ln["h"], ln["x"], ln["w"], ln["density"], ln["fg"],
            round(min(ln["h"] / 0.72, ln["w"] / 2), 1)))


if __name__ == "__main__":
    main()
