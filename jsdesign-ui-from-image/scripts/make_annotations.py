#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
从 spec 生成设计标注 —— 给开发照着切图用。

    python make_annotations.py specs/*.json --out annotate/

产出：
    annotate/标注.md      元素清单 + 设计令牌
    annotate/标注.html    可打印的对照版（左图右参数）

标注内容：
  · 画布尺寸、背景色
  · 颜色令牌（按使用频次排序）
  · 字号阶梯（含行高）
  · 圆角档位
  · 每个元素：名称 / 坐标 / 尺寸 / 字号字重行高 / 色值 / 圆角 / 阴影
  · 纵向节奏：同列相邻元素的间距
"""
import argparse
import glob
import json
import os
import sys
from collections import Counter

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


def collect(node, acc, ox=0, oy=0):
    x = ox + (node.get("x") or 0)
    y = oy + (node.get("y") or 0)
    rec = {
        "name": node.get("name") or node.get("type"),
        "type": str(node.get("type", "")).lower(),
        "x": round(x, 1), "y": round(y, 1),
        "w": round(node.get("w") or 0, 1), "h": round(node.get("h") or 0, 1),
        "radius": node.get("radius"),
        "opacity": node.get("opacity"),
    }
    if rec["type"] == "text":
        rec["text"] = node.get("text")
        rec["size"] = node.get("size")
        rec["weight"] = node.get("weight", 400)
        rec["lineHeight"] = node.get("lineHeight")
        rec["color"] = node.get("color")
        rec["align"] = node.get("align", "left")
    elif rec["type"] in ("rect", "frame", "ellipse", "circle"):
        f = node.get("fill")
        rec["fill"] = f.get("color") if isinstance(f, dict) and f.get("type") == "solid" else f
        if node.get("shadow"):
            rec["shadow"] = node["shadow"]
        if node.get("stroke"):
            rec["stroke"] = node["stroke"]
    elif rec["type"] == "image":
        rec["src"] = node.get("src")
        rec["fit"] = node.get("fit", "FILL")
    elif rec["type"] == "icon":
        rec["icon"] = node.get("icon")
        rec["color"] = node.get("color")
        rec["strokeWidth"] = node.get("strokeWidth")
    elif rec["type"] == "line":
        rec["color"] = node.get("color")

    acc.append(rec)
    for c in node.get("children") or []:
        collect(c, acc, x, y)
    return acc


def color_str(fill):
    if isinstance(fill, str):
        return fill
    if isinstance(fill, dict):
        if fill.get("type") == "gradient":
            stops = fill.get("stops") or []
            return "渐变 %s" % " → ".join(s.get("color", "") for s in stops)
        return fill.get("color", "")
    return ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("specs", nargs="+")
    ap.add_argument("--out", default="annotate")
    args = ap.parse_args()

    files = []
    for p in args.specs:
        files.extend(sorted(glob.glob(p)))

    os.makedirs(args.out, exist_ok=True)
    md = ["# 设计标注", ""]
    total_nodes = 0
    all_colors = Counter()
    all_sizes = Counter()
    all_radii = Counter()

    for f in files:
        with open(f, "r", encoding="utf-8") as fh:
            spec = json.load(fh)
        page = spec.get("page") or {}
        name = page.get("name") or os.path.basename(f)
        bg = page.get("background", "#FFFFFF")
        recs = []
        for c in page.get("children") or []:
            collect(c, recs)
        total_nodes += len(recs)

        for r in recs:
            if r["type"] == "text":
                all_colors[r.get("color", "")] += 1
                all_sizes[(r.get("size"), r.get("weight"), r.get("lineHeight"))] += 1
            elif r.get("fill"):
                all_colors[color_str(r["fill"])] += 1
            if isinstance(r.get("radius"), (int, float)) and r["radius"] > 0:
                all_radii[round(r["radius"])] += 1

        md.append("## %s" % name)
        md.append("")
        md.append("- 画布：%s × %s" % (page.get("w"), page.get("h")))
        if isinstance(bg, dict) and bg.get("type") == "gradient":
            bg_desc = "渐变 %s° %s" % (bg.get("angle", 180),
                                    " → ".join(x.get("color", "") for x in (bg.get("stops") or [])))
        else:
            bg_desc = str(bg)
        md.append("- 背景：`%s`" % bg_desc)
        md.append("- 元素：%d 个" % len(recs))
        md.append("")
        md.append("| 元素 | 类型 | X | Y | 宽 | 高 | 字号/字重/行高 | 色值 | 圆角 |")
        md.append("|---|---|---:|---:|---:|---:|---|---|---:|")

        for r in recs:
            size = ""
            if r["type"] == "text":
                lh = r.get("lineHeight")
                lh_s = ("×%s" % lh) if isinstance(lh, (int, float)) and lh <= 3 else (str(lh) if lh else "-")
                size = "%s / %s / %s" % (r.get("size"), r.get("weight"), lh_s)
            color = color_str(r.get("fill")) if r["type"] != "text" else (r.get("color") or "")
            if r["type"] == "icon":
                color = "%s（图标 %s）" % (r.get("color"), r.get("icon"))
            if r["type"] == "image":
                color = "图片 %s" % (r.get("src") or "")
            rad = r.get("radius")
            rad_s = "" if not rad else (str(rad) if isinstance(rad, (int, float)) else "四角不同")
            label = r["name"]
            if r["type"] == "text" and r.get("text"):
                label = "%s「%s」" % (r["name"], str(r["text"])[:14])
            h_s = r["h"] if r["h"] else ("auto" if r["type"] == "text" else "-")
            md.append("| %s | %s | %s | %s | %s | %s | %s | `%s` | %s |" % (
                label, r["type"], r["x"], r["y"], r["w"], h_s, size, color, rad_s))

        # 纵向节奏：同 x 起点的连续元素间距
        grouped = {}
        for r in recs:
            grouped.setdefault((r["x"], r["type"] != "text"), []).append(r)
        gaps = []
        for key, items in grouped.items():
            items = sorted(items, key=lambda i: i["y"])
            for a, b in zip(items, items[1:]):
                gap = round(b["y"] - (a["y"] + a["h"]), 1)
                if 0 < gap < 200:
                    gaps.append((a["name"], b["name"], gap))
        if gaps:
            md.append("")
            md.append("**纵向间距**（同列相邻元素）")
            md.append("")
            for a, b, g in gaps[:20]:
                md.append("- %s → %s：`%s` px" % (a, b, g))
        md.append("")

    md.append("## 设计令牌")
    md.append("")
    md.append("**颜色**")
    md.append("")
    md.append("| 色值 | 出现次数 |")
    md.append("|---|---:|")
    for c, n in all_colors.most_common(30):
        if c:
            md.append("| `%s` | %d |" % (c, n))
    md.append("")
    md.append("**字号阶梯**")
    md.append("")
    md.append("| 字号 | 字重 | 行高 | 次数 |")
    md.append("|---|---|---|---:|")
    for (s, w, lh), n in sorted(all_sizes.items(), key=lambda kv: -(kv[0][0] or 0)):
        lh_s = ("×%s" % lh) if isinstance(lh, (int, float)) and lh <= 3 else (str(lh) if lh else "-")
        md.append("| %s | %s | %s | %d |" % (s, w, lh_s, n))
    md.append("")
    md.append("**圆角档位**")
    md.append("")
    md.append(", ".join("%dpx" % r for r, _ in all_radii.most_common(12)) or "无")

    md_path = os.path.join(args.out, "标注.md")
    with open(md_path, "w", encoding="utf-8") as f:
        f.write("\n".join(md))

    print("标注已生成: %s" % md_path)
    print("  %d 页 / %d 个元素 / %d 种颜色 / %d 档字号" % (
        len(files), total_nodes, len([c for c in all_colors if c]), len(all_sizes)))


if __name__ == "__main__":
    main()
