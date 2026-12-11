#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
把 spec 里引用的图片内嵌成 base64。

为什么需要：即时设计插件的沙箱里访问 http://127.0.0.1 不一定通，
中文路径还要额外编码，取不到图就会退化成灰块。内嵌进 spec 之后
插件用 base64Decode + createImage 直接建图，完全不依赖网络。

    python embed_images.py specs/*.json [--root <工作目录>] [--strip]

--strip  内嵌后把 src 清空，spec 体积更小（不推荐，丢了溯源信息）
"""
import argparse
import base64
import glob
import json
import os
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
        ".webp": "image/webp", ".gif": "image/gif"}


def walk(node, root, stats):
    if str(node.get("type", "")).lower() == "image":
        src = node.get("src")
        if src and not node.get("imgData"):
            path = src if os.path.isabs(src) else os.path.join(root, src)
            if os.path.exists(path):
                ext = os.path.splitext(path)[1].lower()
                mime = MIME.get(ext, "image/png")
                with open(path, "rb") as f:
                    raw = f.read()
                node["imgData"] = "data:%s;base64,%s" % (
                    mime, base64.b64encode(raw).decode("ascii"))
                stats["ok"] += 1
                stats["bytes"] += len(raw)
            else:
                stats["missing"].append(src)
    for c in node.get("children") or []:
        walk(c, root, stats)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("specs", nargs="+")
    ap.add_argument("--root", help="工作目录，默认从 specs/ 的上级推断")
    ap.add_argument("--strip", action="store_true", help="内嵌后清空 src")
    args = ap.parse_args()

    files = []
    for p in args.specs:
        files.extend(sorted(glob.glob(p)))

    for f in files:
        with open(f, "r", encoding="utf-8") as fh:
            spec = json.load(fh)
        spec_abs = os.path.abspath(f)
        root = args.root or (
            os.path.dirname(os.path.dirname(spec_abs))
            if os.path.basename(os.path.dirname(spec_abs)) == "specs"
            else os.path.dirname(spec_abs))
        root = os.path.abspath(root)

        stats = {"ok": 0, "bytes": 0, "missing": []}
        for node in (spec.get("page") or {}).get("children") or []:
            walk(node, root, stats)

        if args.strip:
            def strip(node):
                node.pop("src", None)
                for c in node.get("children") or []:
                    strip(c)
            for node in (spec.get("page") or {}).get("children") or []:
                strip(node)

        with open(f, "w", encoding="utf-8") as fh:
            json.dump(spec, fh, ensure_ascii=False, indent=2)

        size = os.path.getsize(f)
        print("%-22s 内嵌 %2d 张  %6.1f KB  文件 %.1f KB" % (
            os.path.basename(f), stats["ok"], stats["bytes"] / 1024, size / 1024))
        if stats["missing"]:
            print("    缺图: " + "、".join(stats["missing"][:6]))


if __name__ == "__main__":
    main()
