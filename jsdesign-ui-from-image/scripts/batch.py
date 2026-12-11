#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
批量流水线 —— 一次跑完所有页的校验、切图、预览与色差比对。

    python batch.py --root <工作目录> [--fix] [--no-crop] [--json report.json]

工作目录约定：
    <root>/specs/*.json     页面 spec
    <root>/img/*.png        对应原图（spec 的 meta.source 指向它）
    <root>/assets/          切图输出
    <root>/preview/         预览与对比图

输出一张汇总表：每页图层数、问题数、平均色差。色差最高的几页会标出来，
只需要人工复核这几页，不用逐页看。
"""
import argparse
import glob
import json
import os
import subprocess
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))


def run(cmd):
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=".", help="工作目录")
    ap.add_argument("--fix", action="store_true", help="校验时自动修正并写回")
    ap.add_argument("--no-crop", action="store_true", help="跳过切图")
    ap.add_argument("--no-compare", action="store_true", help="跳过与原图比色差")
    ap.add_argument("--json", help="报告写到文件")
    args = ap.parse_args()

    root = os.path.abspath(args.root)
    specs = sorted(glob.glob(os.path.join(root, "specs", "*.json")))
    if not specs:
        print("没找到 spec：%s/specs/*.json" % root)
        sys.exit(1)

    py = sys.executable or "python"
    rows = []

    print("=" * 74)
    print("  批量流水线 · %d 页" % len(specs))
    print("=" * 74)

    for spec_path in specs:
        name = os.path.splitext(os.path.basename(spec_path))[0]
        with open(spec_path, "r", encoding="utf-8") as f:
            spec = json.load(f)
        meta = spec.get("meta") or {}
        page = spec.get("page") or {}
        src = meta.get("source")
        src_path = None
        if src:
            cand = src if os.path.isabs(src) else os.path.join(root, src)
            if os.path.exists(cand):
                src_path = cand

        row = {
            "page": page.get("name") or name,
            "spec": os.path.relpath(spec_path, root),
            "nodes": 0,
            "errors": 0,
            "warnings": 0,
            "diff": None,
            "source": src_path and os.path.relpath(src_path, root),
            "ok": True,
        }

        # 1) 校验
        cmd = [py, os.path.join(HERE, "validate_spec.py"), spec_path,
               "--json", os.path.join(root, "preview", name + ".check.json")]
        if args.fix:
            cmd.append("--fix")
        code, out = run(cmd)
        if code != 0:
            row["ok"] = False
            row["note"] = "校验失败"
        else:
            try:
                with open(os.path.join(root, "preview", name + ".check.json"), "r", encoding="utf-8") as f:
                    chk = json.load(f)
                row["nodes"] = chk.get("nodes", 0)
                row["errors"] = len(chk.get("errors") or [])
                row["warnings"] = len(chk.get("warnings") or [])
            except Exception:
                pass

        # 2) 切图
        if not args.no_crop and src_path:
            cmd = [py, os.path.join(HERE, "crop_assets.py"), spec_path,
                   "--image", src_path, "--write"]
            code, out = run(cmd)
            if code != 0:
                row["note"] = (row.get("note") or "") + " 切图失败"

        # 3) 预览 + 色差
        os.makedirs(os.path.join(root, "preview"), exist_ok=True)
        out_png = os.path.join(root, "preview", name + ".png")
        cmd = [py, os.path.join(HERE, "render_preview.py"), spec_path, "--out", out_png]
        if src_path and not args.no_compare:
            cmd += ["--compare", src_path]
        code, out = run(cmd)
        if code != 0:
            row["ok"] = False
            row["note"] = (row.get("note") or "") + " 预览失败"
        else:
            for line in out.splitlines():
                if "平均色差" in line:
                    try:
                        row["diff"] = float(line.split(":")[1].split("/")[0].strip())
                    except Exception:
                        pass

        rows.append(row)
        diff_s = ("%.1f" % row["diff"]) if row["diff"] is not None else "  -"
        flag = "OK " if row["ok"] else "ERR"
        print("  [%s] %-14s %3d 层  错误%d  提醒%d  色差 %s" % (
            flag, row["page"], row["nodes"], row["errors"], row["warnings"], diff_s))

    # 汇总
    diffs = [(r["diff"], r["page"]) for r in rows if r["diff"] is not None]
    print("-" * 74)
    if diffs:
        avg = sum(d for d, _ in diffs) / len(diffs)
        worst = sorted(diffs, reverse=True)[:3]
        print("  平均色差 %.1f   最差: %s" % (
            avg, "  ".join("%s %.1f" % (p, d) for d, p in worst)))
        over = [p for d, p in diffs if d > 12]
        if over:
            print("  超过 12 需要复核: " + "、".join(over))
        else:
            print("  全部贴合（阈值 12）")
    bad = [r["page"] for r in rows if not r["ok"] or r["errors"] > 0]
    if bad:
        print("  有硬错误的页: " + "、".join(bad))
    else:
        print("  无硬错误")

    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump({"pages": rows}, f, ensure_ascii=False, indent=2)
        print("  报告: %s" % args.json)


if __name__ == "__main__":
    main()
