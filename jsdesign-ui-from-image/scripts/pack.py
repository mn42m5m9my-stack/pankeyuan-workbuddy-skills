#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""打成 WorkBuddy 开放平台能解析的技能包。

    python scripts/pack.py -o ../../技能包_v1.2.0.zip

平台的硬规则（踩过）：
  · 只接受「根目录 / 二级目录 / 文件」——路径最多两段，再深就报「目录层级超限」
  · SKILL.md 必须在 zip 根目录，不能套一层技能名目录
  · 整个包 ≤ 3MB
  · 图标不在包里，是表单另传（512×512，≤500KB）

所以这里会：
  · 以技能目录为根平铺，不生成外层目录
  · 跳过三级以上路径（默认跳过 test/demo 这类流水线产物）
  · 清掉 __pycache__ / *.pyc / mock-report.json
  · 打完后自检层级、体积和 SKILL.md 是否在根
"""
import argparse
import os
import sys
import zipfile

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

MAX_BYTES = 3 * 1024 * 1024
SKIP_DIRS = {"__pycache__", ".git", ".idea", ".vscode", "demo"}
SKIP_FILES = {"mock-report.json", ".DS_Store", "Thumbs.db"}
SKIP_EXT = {".pyc", ".pyo"}


def build(src, out, max_depth=2):
    entries, skipped = [], []
    for root, dirs, files in os.walk(src):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for f in sorted(files):
            if f in SKIP_FILES or os.path.splitext(f)[1] in SKIP_EXT:
                skipped.append(f)
                continue
            full = os.path.join(root, f)
            rel = os.path.relpath(full, src).replace("\\", "/")
            if len(rel.split("/")) > max_depth:
                skipped.append(rel)
                continue
            entries.append((full, rel))

    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for full, rel in entries:
            z.write(full, rel)
    return entries, skipped


def check(out):
    z = zipfile.ZipFile(out)
    names = z.namelist()
    problems = []
    if "SKILL.md" not in names:
        problems.append("根目录没有 SKILL.md")
    deep = [n for n in names if len(n.split("/")) > 2]
    if deep:
        problems.append("有 %d 个条目超过两级：%s" % (len(deep), deep[:3]))
    if z.testzip() is not None:
        problems.append("zip 损坏")
    size = os.path.getsize(out)
    if size > MAX_BYTES:
        problems.append("超过 3MB（%.1f MB）" % (size / 1024.0 / 1024.0))
    return names, problems, size


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument("--src", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    ap.add_argument("--max-depth", type=int, default=2)
    args = ap.parse_args()

    entries, skipped = build(args.src, args.out, args.max_depth)
    names, problems, size = check(args.out)

    print("技能包: %s" % args.out)
    print("  %d 个文件 / %.0f KB / 最深 %d 级"
          % (len(names), size / 1024.0, max(len(n.split("/")) for n in names)))
    if skipped:
        print("  跳过 %d 项：%s%s" % (len(skipped), ", ".join(skipped[:4]),
                                     " …" if len(skipped) > 4 else ""))
    if problems:
        print("  校验失败：")
        for p in problems:
            print("    ✗ " + p)
        sys.exit(1)
    print("  ✓ 结构符合平台要求")


if __name__ == "__main__":
    main()
