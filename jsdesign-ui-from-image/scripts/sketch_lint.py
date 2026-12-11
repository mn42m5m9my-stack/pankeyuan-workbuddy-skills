#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""sketch 文件体检：把 .sketch 拆开回读，检查结构和几何是否自洽。

    python sketch_lint.py 首页.sketch [--spec specs/01-首页.json]

检查项：
  1. 所有 JSON 能被 UTF-8 解析
  2. 每个 MSJSONFileReference 指向的条目真实存在
  3. 每种 _class 必填字段齐全、frame 四个数字合法
  4. 文字层有内容 / 字号 / 字体
  5. 与 spec 对比图层数、画板尺寸、（可选）同名图层坐标
"""
import argparse
import json
import sys
import zipfile

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

REQUIRED = {
    "document": ["pages", "assets", "do_objectID"],
    "page": ["layers", "name", "frame", "style"],
    "artboard": ["layers", "name", "frame", "backgroundColor", "hasBackgroundColor"],
    "group": ["layers", "name", "frame", "style"],
    "shapeGroup": ["layers", "name", "frame", "style", "windingRule"],
    "rectangle": ["points", "frame", "isClosed"],
    "oval": ["points", "frame", "isClosed"],
    "shapePath": ["points", "frame", "isClosed"],
    "text": ["attributedString", "frame", "style", "textBehaviour"],
    "bitmap": ["image", "frame", "style"],
}

problems = []
notes = []


def bad(msg):
    problems.append(msg)


def check_frame(lay, path):
    f = lay.get("frame")
    if not isinstance(f, dict):
        bad("%s 缺 frame" % path)
        return None
    for k in ("x", "y", "width", "height"):
        v = f.get(k)
        if not isinstance(v, (int, float)):
            bad("%s frame.%s 不是数字：%r" % (path, k, v))
            return None
        if v != v:  # NaN
            bad("%s frame.%s 是 NaN" % (path, k))
            return None
    return (f["x"], f["y"], f["width"], f["height"])


def walk(lay, path, stats, refs, ox=0.0, oy=0.0):
    cls = lay.get("_class")
    name = lay.get("name")
    stats[cls] = stats.get(cls, 0) + 1
    p = "%s/%s" % (path, name)
    req = REQUIRED.get(cls)
    if req is None:
        bad("%s 未知 _class：%r" % (p, cls))
    else:
        for k in req:
            if k not in lay:
                bad("%s 缺字段 %s" % (p, k))
    fr = check_frame(lay, p)
    abs_box = None
    if fr:
        abs_box = (ox + fr[0], oy + fr[1], fr[2], fr[3])

    if cls == "text":
        a = lay.get("attributedString") or {}
        s = a.get("string")
        if not s:
            bad("%s 文字为空" % p)
        attrs = (a.get("attributes") or [{}])[0].get("attributes") or {}
        fd = (attrs.get("MSAttributedStringFontAttribute") or {}).get("attributes") or {}
        if not fd.get("name"):
            bad("%s 缺字体名" % p)
        if not isinstance(fd.get("size"), (int, float)) or not fd.get("size"):
            bad("%s 字号非法：%r" % (p, fd.get("size")))
        if "MSAttributedStringColorAttribute" not in attrs:
            bad("%s 缺文字颜色" % p)

    if cls == "bitmap":
        ref = (lay.get("image") or {}).get("_ref")
        if not ref:
            bad("%s 缺 image._ref" % p)
        else:
            refs.append((p, ref))

    if cls in ("rectangle", "oval", "shapePath"):
        pts = lay.get("points")
        if not isinstance(pts, list) or len(pts) < 2:
            bad("%s 点数不足：%r" % (p, len(pts) if isinstance(pts, list) else pts))
        else:
            for i, cp in enumerate(pts[:64]):
                for k in ("point", "curveFrom", "curveTo"):
                    if k not in cp:
                        bad("%s 点%d 缺 %s" % (p, i, k))

    for c in lay.get("layers") or []:
        walk(c, p, stats, refs,
             abs_box[0] if abs_box else ox,
             abs_box[1] if abs_box else oy)
    return abs_box


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("sketch")
    ap.add_argument("--spec", default=None, help="对照 spec，检查几何")
    args = ap.parse_args()

    z = zipfile.ZipFile(args.sketch)
    names = set(z.namelist())
    entries = [n for n in z.namelist() if n.endswith(".json")]
    for n in entries:
        try:
            json.loads(z.read(n).decode("utf-8"))
        except Exception as e:
            bad("%s 解析失败：%s" % (n, e))

    doc = json.loads(z.read("document.json").decode("utf-8"))
    pages = []
    for ref in doc.get("pages") or []:
        r = ref.get("_ref")
        if not r:
            bad("document.pages 里有空引用")
            continue
        if r + ".json" not in names:
            bad("document 引用了不存在的页面：%s" % r)
            continue
        pages.append(json.loads(z.read(r + ".json").decode("utf-8")))

    stats, refs = {}, []
    for pg in pages:
        walk(pg, "", stats, refs)

    for p, ref in refs:
        if ref not in names:
            bad("%s 引用的图片不存在：%s" % (p, ref))

    # ---------- 和 spec 对账 ----------
    if args.spec:
        spec = json.loads(open(args.spec, encoding="utf-8").read())
        page = spec.get("page") or spec
        sw = float(page.get("w") or 750)
        sh = float(page.get("h") or 1624)
        ab = (pages[0]["layers"] or [None])[0] if pages else None
        if not ab:
            bad("文件里没有画板")
        else:
            f = ab["frame"]
            if abs(f["width"] - sw) > 0.5 or abs(f["height"] - sh) > 0.5:
                bad("画板尺寸不符：sketch %sx%s vs spec %sx%s"
                    % (f["width"], f["height"], sw, sh))
            notes.append("画板 %s × %s（与 spec 一致）" % (f["width"], f["height"]))
            # 收集 spec 里带 name 的图层坐标
            want, got = {}, {}

            def collect(nodes, ox, oy):
                for n in nodes or []:
                    x = ox + float(n.get("x", 0) or 0)
                    y = oy + float(n.get("y", 0) or 0)
                    if n.get("name"):
                        want.setdefault(n["name"], []).append((x, y))
                    collect(n.get("children"), x, y)

            collect(page.get("children"), 0, 0)

            def grab(lay, ox=0.0, oy=0.0):
                f2 = lay.get("frame") or {}
                ax, ay = ox + f2.get("x", 0), oy + f2.get("y", 0)
                nm = lay.get("name")
                if nm in want:
                    got.setdefault(nm, []).append((ax, ay))
                for c in lay.get("layers") or []:
                    grab(c, ax, ay)

            for c in ab.get("layers") or []:
                grab(c)

            miss = [k for k in want if k not in got]
            if miss:
                notes.append("spec 里有 %d 个命名图层没找到同名层（可能是嵌套后改名）" % len(miss))
            off = []
            for k, pts in want.items():
                g = sorted(got.get(k) or [])
                if len(g) != len(pts):
                    off.append("%s 层数 %d≠%d" % (k, len(g), len(pts)))
                    continue
                for (sx, sy), (gx, gy) in zip(sorted(pts), g):
                    if abs(gx - sx) > 1.5 or abs(gy - sy) > 1.5:
                        off.append("%s Δ(%.1f, %.1f)" % (k, gx - sx, gy - sy))
                        break
            if off:
                bad("坐标偏差 >1.5px 的图层 %d 个：%s" % (len(off), "；".join(off[:5])))
            else:
                notes.append("命名图层坐标全部对齐（%d 个名字 / %d 层）"
                             % (len(got), sum(len(v) for v in got.values())))

    # ---------- 输出 ----------
    print("=" * 56)
    print("  %s" % args.sketch)
    print("=" * 56)
    print("  条目 %d 个，其中 JSON %d 个，图片 %d 张"
          % (len(names), len(entries), len([n for n in names if n.startswith("images/")])))
    print("  图层统计：" + ", ".join("%s=%d" % (k, v) for k, v in sorted(stats.items())))
    for n in notes:
        print("  ✓ " + n)
    if problems:
        print("-" * 56)
        print("  发现 %d 个问题：" % len(problems))
        for p in problems[:25]:
            print("    ✗ " + p)
        if len(problems) > 25:
            print("    … 还有 %d 条" % (len(problems) - 25))
        sys.exit(1)
    print("=" * 56)
    print("  结构校验通过")


if __name__ == "__main__":
    main()
