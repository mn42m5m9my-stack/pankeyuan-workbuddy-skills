#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
spec 校验与规整 —— 在送进插件之前把能自动修的都修掉。

    python validate_spec.py <spec.json> [--fix] [--snap 1] [--json out.json]

检查：
  · 节点 type 是否合法、必填字段是否齐全
  · 坐标/尺寸是否越出画布、是否为负
  · 颜色格式是否可解析
  · 字号是否落在合理区间
  · 文本缺宽度、图片缺 src
修正（--fix 时）：
  · 坐标取整/吸附到栅格
  · radius:"full" 换算成实际值
  · 文本自动补 w / 默认 autoResize
  · 数字字段统一成 number
"""
import argparse
import json
import os
import re
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

VALID_TYPES = {"frame", "group", "rect", "rectangle", "text", "image", "icon",
               "line", "ellipse", "circle"}

HEX_RE = re.compile(r"^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")


class Report:
    def __init__(self):
        self.errors = []
        self.warns = []
        self.fixes = []

    def err(self, path, msg):
        self.errors.append({"path": path, "message": msg})

    def warn(self, path, msg):
        self.warns.append({"path": path, "message": msg})

    def fix(self, path, msg):
        self.fixes.append({"path": path, "message": msg})


def color_ok(v):
    if v is None:
        return True
    if isinstance(v, str):
        return bool(HEX_RE.match(v.strip()))
    if isinstance(v, dict):
        if v.get("type") == "gradient":
            stops = v.get("stops") or []
            if len(stops) < 2:
                return False
            return all(color_ok(s.get("color")) for s in stops)
        if v.get("type") == "solid":
            return color_ok(v.get("color"))
        return False
    return False


def snap_num(v, grid):
    if not isinstance(v, (int, float)):
        return v
    if grid <= 1:
        return int(round(v))
    return int(round(v / grid) * grid)


def walk(node, path, canvas_w, canvas_h, rep, fix, grid):
    if not isinstance(node, dict):
        rep.err(path, "节点不是对象")
        return
    t = str(node.get("type", "")).lower()
    if not t:
        rep.err(path, "缺少 type")
        return
    if t not in VALID_TYPES:
        rep.err(path, "未知 type: %s" % node.get("type"))
        return

    label = node.get("name") or t
    p = "%s[%s]" % (path, label)

    # 数值规整
    for key in ("x", "y", "w", "h", "radius", "size", "letterSpacing", "opacity", "rotation"):
        v = node.get(key)
        if isinstance(v, str) and re.match(r"^-?\d+(\.\d+)?$", v.strip()):
            node[key] = float(v)
            if fix:
                rep.fix(p, "%s 从字符串转数字" % key)
        if isinstance(node.get(key), float) and fix:
            node[key] = snap_num(node[key], grid)

    # 越界检查（只对顶层坐标，嵌套的用父级坐标系没法在这里判断）
    if path.count("/") <= 1:
        x = node.get("x") or 0
        y = node.get("y") or 0
        w = node.get("w") or 0
        h = node.get("h") or 0
        if x < -2 or y < -2:
            rep.warn(p, "坐标为负 (%s,%s)，可能是有意做出血" % (x, y))
        if w and x + w > canvas_w + 2:
            rep.warn(p, "右边界超出画布 %.0fpx" % (x + w - canvas_w))
        if h and y + h > canvas_h + 2:
            rep.warn(p, "下边界超出画布 %.0fpx" % (y + h - canvas_h))

    # 颜色
    if not color_ok(node.get("fill")):
        rep.err(p, "fill 颜色格式不对: %s" % node.get("fill"))
    if node.get("stroke") and not color_ok(node["stroke"].get("color")):
        rep.err(p, "stroke.color 格式不对")
    if t == "text" and not color_ok(node.get("color")):
        rep.err(p, "text.color 格式不对: %s" % node.get("color"))
    if t == "line" and not color_ok(node.get("color")):
        rep.err(p, "line.color 格式不对")

    # 类型专项
    if t == "text":
        if not node.get("text"):
            rep.err(p, "文本内容为空")
        if not node.get("w"):
            if fix:
                node["w"] = canvas_w - 2 * (node.get("x") or 0)
                rep.fix(p, "缺 w，按画布宽度补 %s" % node["w"])
            else:
                rep.warn(p, "缺 w，文本宽度不确定")
        size = node.get("size")
        if not isinstance(size, (int, float)):
            rep.err(p, "缺 size")
        elif size < 16:
            rep.warn(p, "字号 %.0f 偏小（750 宽画布下正文一般 ≥24）" % size)
        elif size > 96:
            rep.warn(p, "字号 %.0f 偏大" % size)
        if fix and not node.get("lineHeight"):
            node["lineHeight"] = 1.4
            rep.fix(p, "补默认行高 1.4")
    elif t == "image":
        if not node.get("src") and not node.get("url"):
            rep.err(p, "图片缺 src")
        if not node.get("w") or not node.get("h"):
            rep.err(p, "图片缺 w/h")
    elif t == "icon":
        if not node.get("icon") and not node.get("svg"):
            rep.err(p, "图标缺 icon 或 svg")
        if fix:
            node.setdefault("w", 32)
            node.setdefault("h", 32)
    elif t == "line":
        if fix and not node.get("h"):
            node["h"] = 1
            rep.fix(p, "线高补 1px")
    elif t == "rect":
        if not node.get("w") or not node.get("h"):
            rep.err(p, "矩形缺 w/h")

    # radius: "full"
    if node.get("radius") == "full" and fix and node.get("w") and node.get("h"):
        node["radius"] = min(node["w"], node["h"]) / 2
        rep.fix(p, 'radius:"full" -> %.1f' % node["radius"])

    for i, child in enumerate(node.get("children") or []):
        walk(child, p + "/" + str(i), canvas_w, canvas_h, rep, fix, grid)


def stats(node, acc):
    t = str(node.get("type", "")).lower()
    acc["nodes"] += 1
    acc["types"][t] = acc["types"].get(t, 0) + 1
    if t == "text":
        if node.get("size"):
            acc["sizes"].add(round(float(node["size"])))
        if isinstance(node.get("color"), str):
            acc["colors"].add(node["color"].upper())
    if isinstance(node.get("fill"), str):
        acc["colors"].add(node["fill"].upper())
    elif isinstance(node.get("fill"), dict):
        for s in node["fill"].get("stops") or []:
            if isinstance(s.get("color"), str):
                acc["colors"].add(s["color"].upper())
    if isinstance(node.get("radius"), (int, float)) and node["radius"] > 0:
        acc["radii"].add(round(float(node["radius"])))
    for c in node.get("children") or []:
        stats(c, acc)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("spec")
    ap.add_argument("--fix", action="store_true", help="就地修正并把结果写回")
    ap.add_argument("--snap", type=int, default=1, help="坐标吸附栅格，1=取整，4=按4对齐")
    ap.add_argument("--out", help="修正后写到新文件")
    ap.add_argument("--json", help="校验报告写到文件")
    args = ap.parse_args()

    with open(args.spec, "r", encoding="utf-8") as f:
        spec = json.load(f)

    page = spec.get("page") or {}
    cw = page.get("w") or (spec.get("meta", {}).get("canvas", {}) or {}).get("w") or 750
    ch = page.get("h") or (spec.get("meta", {}).get("canvas", {}) or {}).get("h") or 1624

    rep = Report()
    children = page.get("children")
    if not isinstance(children, list):
        rep.err("/page", "children 不是数组")
        children = []
    for i, child in enumerate(children):
        walk(child, "/page/" + str(i), cw, ch, rep, args.fix, args.snap)

    acc = {"nodes": 0, "types": {}, "sizes": set(), "colors": set(), "radii": set()}
    for child in children:
        stats(child, acc)

    summary = {
        "file": os.path.abspath(args.spec),
        "canvas": [cw, ch],
        "page_name": page.get("name"),
        "nodes": acc["nodes"],
        "types": acc["types"],
        "font_sizes": sorted(acc["sizes"]),
        "colors": sorted(acc["colors"]),
        "radii": sorted(acc["radii"]),
        "errors": rep.errors,
        "warnings": rep.warns,
        "fixes": rep.fixes,
    }

    if args.fix:
        target = args.out or args.spec
        with open(target, "w", encoding="utf-8") as f:
            json.dump(spec, f, ensure_ascii=False, indent=2)
        summary["written"] = os.path.abspath(target)

    if args.json:
        os.makedirs(os.path.dirname(os.path.abspath(args.json)) or ".", exist_ok=True)
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(summary, f, ensure_ascii=False, indent=2)

    print("画布 %dx%d · %d 层" % (cw, ch, acc["nodes"]))
    print("类型: " + ", ".join("%s:%d" % (k, v) for k, v in sorted(acc["types"].items())))
    print("字号: " + (", ".join(str(s) for s in sorted(acc["sizes"])) or "无"))
    print("颜色: " + (", ".join(sorted(acc["colors"])[:16]) or "无"))
    print("圆角: " + (", ".join(str(s) for s in sorted(acc["radii"])) or "无"))
    print("-" * 50)
    if rep.errors:
        print("错误 %d:" % len(rep.errors))
        for e in rep.errors[:40]:
            print("  ✗ %s  %s" % (e["path"], e["message"]))
    if rep.warns:
        print("提醒 %d:" % len(rep.warns))
        for w in rep.warns[:40]:
            print("  ! %s  %s" % (w["path"], w["message"]))
    if rep.fixes:
        print("已修 %d:" % len(rep.fixes))
        for fx in rep.fixes[:40]:
            print("  · %s  %s" % (fx["path"], fx["message"]))
    if not (rep.errors or rep.warns):
        print("无问题")
    if summary.get("written"):
        print("已写入: %s" % summary["written"])


if __name__ == "__main__":
    main()
