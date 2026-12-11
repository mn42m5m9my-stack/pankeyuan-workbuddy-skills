#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
文字框校准 —— 消掉「文字错位」的根因。

思路：spec 里每段文字的内容、颜色、大致位置都是已知的（人写的），
缺的只是「精确的字号与原点」。于是在原图上按大致位置找同色像素的包围盒，
反推字号、修正 x/y。

    python calibrate.py specs/01-会员卡.json --image img/luckin.jpg --write

判定字号的两条线：
    中文：字号 ≈ 包围盒宽度 / 字符数
    其它：字号 ≈ 包围盒高度 / 0.72
取两者中较小的，避免个别字（如「。」「¥」）把宽度带偏。

只处理有明确 color 的 text；找不到可靠包围盒的保持原样并报告。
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

CJK = lambda ch: ord(ch) > 0x2E80


def parse_hex(h):
    s = str(h or "#000000").lstrip("#")
    if len(s) == 3:
        s = s[0] * 2 + s[1] * 2 + s[2] * 2
    if len(s) == 8:
        s = s[:6]
    try:
        return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
    except ValueError:
        return 0, 0, 0


def find_bbox(px, W, H, box, target, tol, min_pixels):
    """在 box 内找与 target 颜色相近的像素包围盒"""
    x1, y1, x2, y2 = box
    x1, y1 = max(0, x1), max(0, y1)
    x2, y2 = min(W, x2), min(H, y2)
    if x2 <= x1 or y2 <= y1:
        return None
    fx = fy = -1
    lx = ly = -1
    count = 0
    tr, tg, tb = target
    for y in range(y1, y2):
        base = y * W
        for x in range(x1, x2):
            p = px[base + x]
            if abs(p[0] - tr) + abs(p[1] - tg) + abs(p[2] - tb) <= tol:
                if fx < 0:
                    fx = x
                lx = x
                if fy < 0:
                    fy = y
                ly = y
                count += 1
    if count < min_pixels or fx < 0:
        return None
    return fx, fy, lx, ly, count


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("spec")
    ap.add_argument("--image", required=True)
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--tol", type=int, default=90)
    ap.add_argument("--pad", type=int, default=26, help="在原 spec 坐标外扩多少像素再搜索")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()

    with open(args.spec, "r", encoding="utf-8") as f:
        spec = json.load(f)

    im = Image.open(args.image).convert("RGB")
    W, H = im.size
    px = list(im.getdata())

    page = spec["page"]
    scale = W / float(page.get("w") or W)   # 原图 / 画布
    inv = 1.0 / scale

    fixed = []
    skipped = []

    def walk(node):
        if not isinstance(node, dict):
            return
        if str(node.get("type")) == "text":
            text = str(node.get("text") or "")
            plain = text.replace("\n", "")
            if not plain.strip():
                return
            # 画布坐标 -> 原图坐标
            cx1 = int(node.get("x", 0) * inv) - args.pad
            cy1 = int(node.get("y", 0) * inv) - args.pad
            cx2 = int((node.get("x", 0) + node.get("w", 100)) * inv) + args.pad
            cy2 = int((node.get("y", 0) + max(node.get("size", 20) * 2, 30)) * inv) + args.pad
            target = parse_hex(node.get("color"))
            res = find_bbox(px, W, H, (cx1, cy1, cx2, cy2), target, args.tol,
                            max(10, int(len(plain) * 3)))
            if not res:
                skipped.append(node.get("name"))
                return
            fx, fy, lx, ly, cnt = res
            bw = lx - fx + 1
            bh = ly - fy + 1

            chars = len(plain.replace(" ", ""))
            size_by_w = bw / max(1, chars) if chars else bh / 0.72
            size_by_h = bh / 0.72
            new_size = min(size_by_w, size_by_h)
            # 单字符（如「×」「¥」）宽度不可靠，只用高度
            if chars <= 1:
                new_size = size_by_h
            # 大写字高比中文小，按高度反推会偏大，压回去一点
            new_size = max(8, new_size * 0.96)

            old_size = node.get("size", 0)
            node["size"] = round(new_size * scale, 1)
            node["x"] = round(fx * scale, 1)
            node["y"] = round(fy * scale, 1)
            if args.verbose:
                print("  %-18s 字号 %5.1f -> %5.1f   x %6.1f -> %6.1f  y %6.1f -> %6.1f"
                      % (node.get("name"), old_size, node["size"],
                         node.get("x_old", 0), node["x"], 0, node["y"]))
            fixed.append({"name": node.get("name"), "old_size": old_size,
                          "new_size": node["size"], "chars": chars})
            return
        for c in node.get("children") or []:
            walk(c)

    for c in page.get("children") or []:
        walk(c)

    if args.write:
        with open(args.spec, "w", encoding="utf-8") as f:
            json.dump(spec, f, ensure_ascii=False, indent=2)

    print("校准 %d 段文字，跳过 %d 段（找不到包围盒）" % (len(fixed), len(skipped)))
    if skipped:
        print("  跳过: " + "、".join([s for s in skipped if s][:12]))
    changed = [f for f in fixed if abs(f["new_size"] - (f["old_size"] or 0)) > (f["old_size"] or 1) * 0.25]
    if changed:
        print("  字号变化超过 25%% 的 %d 段：" % len(changed))
        for c in changed[:10]:
            print("    %-18s %.0f -> %.0f" % (c["name"], c["old_size"] or 0, c["new_size"]))
    if args.write:
        print("已写回 %s" % args.spec)


if __name__ == "__main__":
    main()
