#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
从示意图里按图层的裁切框导出图片资源，并回写 spec 的 src。

    python crop_assets.py specs/01-home.json --image img/01-home.png --outdir assets/01

spec 里图片节点这样写：

    { "type": "image", "name": "首图", "x": 40, "y": 352, "w": 670, "h": 300,
      "crop": [40, 352, 670, 300], "src": "assets/01/cover.png", "radius": 28 }

crop 是原图坐标系里的矩形 [x, y, w, h]；脚本按它裁切、存到 src 指定位置。
没写 crop 的节点会跳过（说明是纯色占位，不需要切图）。

额外选项：
    --scale 2        输出 2 倍图（高清屏用）
    --trim           自动裁掉四周纯色边（白底产品图常用）
    --trim-threshold 8   trim 的色差阈值
"""
import argparse
import json
import os
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

from PIL import Image, ImageChops


def find_images(node, acc):
    if str(node.get("type", "")).lower() == "image":
        acc.append(node)
    for c in node.get("children") or []:
        find_images(c, acc)
    return acc


def trim_border(im, threshold):
    """裁掉四周与角落同色的边缘"""
    if im.mode != "RGB":
        im = im.convert("RGB")
    w, h = im.size
    corners = [im.getpixel((0, 0)), im.getpixel((w - 1, 0)),
               im.getpixel((0, h - 1)), im.getpixel((w - 1, h - 1))]
    # 用左上角作为参考底色
    bg = Image.new("RGB", im.size, corners[0])
    diff = ImageChops.difference(im, bg).convert("L")
    mask = diff.point(lambda v: 255 if v > threshold else 0)
    box = mask.getbbox()
    if not box:
        return im
    return im.crop(box)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("spec")
    ap.add_argument("--image", required=True, help="原示意图")
    ap.add_argument("--outdir", help="切图输出目录，默认 assets/<spec 文件名>")
    ap.add_argument("--scale", type=float, default=1)
    ap.add_argument("--trim", action="store_true")
    ap.add_argument("--trim-threshold", type=int, default=8)
    ap.add_argument("--write", action="store_true", help="把 src 回写到 spec")
    args = ap.parse_args()

    with open(args.spec, "r", encoding="utf-8") as f:
        spec = json.load(f)

    src_img = Image.open(args.image)
    if src_img.mode != "RGBA":
        src_img = src_img.convert("RGBA")
    iw, ih = src_img.size

    stem = os.path.splitext(os.path.basename(args.spec))[0]
    outdir = args.outdir or os.path.join("assets", stem)
    spec_dir = os.path.dirname(os.path.abspath(args.spec))
    root = os.path.dirname(spec_dir) if os.path.basename(spec_dir) == "specs" else spec_dir

    images = find_images(spec.get("page") or {}, [])
    done, skipped = [], []
    for node in images:
        crop = node.get("crop")
        if not crop or len(crop) != 4:
            skipped.append(node.get("name") or "未命名")
            continue
        x, y, w, h = [int(round(v)) for v in crop]
        x, y = max(0, x), max(0, y)
        w, h = min(w, iw - x), min(h, ih - y)
        if w <= 0 or h <= 0:
            skipped.append((node.get("name") or "未命名") + "(裁切框非法)")
            continue

        part = src_img.crop((x, y, x + w, y + h))
        if args.trim:
            part = trim_border(part, args.trim_threshold)
        if args.scale != 1:
            part = part.resize((int(part.width * args.scale), int(part.height * args.scale)),
                               Image.LANCZOS)

        name = os.path.basename(node.get("src") or "")
        if not name:
            name = "%s-%d.png" % (stem, len(done) + 1)
        node["src"] = "assets/%s/%s" % (stem, name)

        abs_out = os.path.join(root, node["src"])
        os.makedirs(os.path.dirname(abs_out), exist_ok=True)
        part.save(abs_out)
        done.append({"name": node.get("name"), "file": node["src"],
                     "size": [part.width, part.height], "from": [x, y, w, h]})

    if args.write:
        with open(args.spec, "w", encoding="utf-8") as f:
            json.dump(spec, f, ensure_ascii=False, indent=2)

    print("切图 %d 张 → %s" % (len(done), os.path.join(root, "assets", stem)))
    for d in done:
        print("  · %-12s %-28s %dx%d  (原图 %d,%d,%d,%d)" %
              (d["name"], d["file"], d["size"][0], d["size"][1], *d["from"]))
    if skipped:
        print("跳过 %d 个图片节点（未标 crop）：%s" % (len(skipped), "、".join(skipped)))
    if args.write:
        print("已回写 src 到 %s" % args.spec)


if __name__ == "__main__":
    main()
