#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""海报换届 - 执行入口。

读 probe.py 生成的配置，把新一届的时间/地址/主题/二维码批量套进
所有 PSD / AI，导出成图，并另存一份改好的源文件。

用法：
    python run.py 换届.json --dry-run     # 只核对，不开应用
    python run.py 换届.json --limit 1     # 先出一个文件看效果
    python run.py 换届.json               # 全量
    python run.py 换届.json --only 01.psd,02.ai

不做的事：不退出 Photoshop / Illustrator，不碰你没让它处理的文件。
"""
import argparse
import json
import os
import sys
import time
from pathlib import Path

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

sys.path.insert(0, str(Path(__file__).parent))
import bridge  # noqa: E402

HERE = Path(__file__).parent


# --------------------------------------------------------------------------
def load_cfg(path):
    path = Path(path).expanduser().resolve()
    raw = path.read_text(encoding="utf-8-sig")
    cfg = json.loads(raw)
    base = path.parent

    def resolve(p, must=False):
        if not p:
            return p
        q = Path(p)
        if not q.is_absolute():
            q = base / q
        return q

    cfg["_base"] = base
    cfg["out"] = str(resolve(cfg.get("out") or "换届输出"))
    if cfg.get("qrcode"):
        cfg["qrcode"] = str(resolve(cfg["qrcode"]))
    for t in cfg.get("targets") or []:
        t["_abs"] = str(resolve(t["file"]))
        if t.get("image"):
            t["image"] = str(resolve(t["image"]))
    return cfg


def validate(cfg, quiet=False):
    """返回 (problems, warnings)。problems 会让执行停下来。"""
    problems, warns = [], []
    tg = cfg.get("targets") or []
    if not tg:
        problems.append("配置里没有 targets。先跑 probe.py 生成。")

    files = {}
    for t in tg:
        files.setdefault(t["_abs"], []).append(t)

    values = cfg.get("values") or {}
    qr = cfg.get("qrcode") or ""

    # every file must exist
    for f in files:
        if not Path(f).exists():
            problems.append("源文件不存在：%s" % f)

    # every text target needs a new value somewhere
    empty = []
    for t in tg:
        if t.get("kind") not in ("text", "so_text"):
            continue
        new = (t.get("new") or "").strip() or (values.get(t.get("field")) or "").strip()
        if not new:
            empty.append(t)
    if empty:
        names = sorted({(t.get("field") or "(未指定字段)") for t in empty})
        warns.append(
            "%d 处文字没有新值，将被跳过：字段 %s" % (len(empty), "、".join(names))
        )

    # every image target needs a source
    no_img = []
    for t in tg:
        if t.get("kind") != "image":
            continue
        if not (t.get("image") or qr):
            no_img.append(t)
    if no_img:
        warns.append("%d 处图片位没有给新图（配置里的 qrcode 为空），将被跳过" % len(no_img))

    # the 15-poster shape: field appearing in several files is normal, but a
    # field whose OLD values differ while the new value is shared deserves a look
    by_field = {}
    for t in tg:
        if t.get("kind") not in ("text", "so_text"):
            continue
        fn = t.get("field")
        if not fn:
            continue
        by_field.setdefault(fn, set()).add((t.get("old") or "").strip())
    for fn, olds in by_field.items():
        old_docs = {o for o in olds if o}
        if len(old_docs) > 1 and len(fn) > 0:
            warns.append(
                "字段「%s」在不同文件里原文案不一致（%d 种），会统一改成同一个新值：%s"
                % (fn, len(old_docs), " / ".join(sorted(old_docs)[:3]))
            )
    return problems, warns


def build_jobs(cfg, file_path, targets):
    values = cfg.get("values") or {}
    qr = cfg.get("qrcode") or ""
    overrides = cfg.get("overrides") or {}

    text_jobs, image_jobs, skipped = [], [], []
    for t in targets:
        key = "%s::%s" % (Path(t["_abs"]).name, t.get("field") or t.get("layer") or "")

        if t.get("kind") in ("text", "so_text"):
            new = (overrides.get(key) or t.get("new") or values.get(t.get("field")) or "").strip()
            if not new:
                skipped.append(("text", t, "没有新值"))
                continue
            job = {"field": t.get("field") or t.get("layer") or "text", "new": new}
            for k in ("layer", "old", "idx", "maxWidth", "maxHeight", "maxGrow",
                      "wrap", "maxLines", "shrinkFloor"):
                if t.get(k) not in (None, ""):
                    job[k] = t[k]
            if t.get("kind") == "so_text":
                job["smartObject"] = True
                if t.get("innerLayer"):
                    job["innerLayer"] = t["innerLayer"]
            text_jobs.append(job)

        else:
            img = overrides.get(key) or t.get("image") or qr
            if not img:
                skipped.append(("image", t, "没有给新图"))
                continue
            if not Path(img).exists():
                skipped.append(("image", t, "图片不存在：%s" % img))
                continue
            job = {"image": img}
            for k in ("layer", "idx", "idxKind", "oldFile", "mode", "mask", "hide", "forcePlace"):
                if t.get(k) not in (None, ""):
                    job[k] = t[k]
            image_jobs.append(job)

    return text_jobs, image_jobs, skipped


def engine_for(path):
    ext = Path(path).suffix.lower()
    if ext == ".psd":
        return "ps"
    if ext in (".ai", ".ait"):
        return "ai"
    return ""


# --------------------------------------------------------------------------
def print_plan(cfg, files, verbose=True):
    values = cfg.get("values") or {}
    qr = cfg.get("qrcode") or ""
    print("\n" + "=" * 74)
    print("执行计划")
    print("=" * 74)
    print("输出目录：%s" % cfg["out"])
    print("格式    ：%s   源文件副本：%s" % (
        (cfg.get("format") or "jpg").upper(),
        "保存" if cfg.get("saveSource") else "不保存"))
    if values:
        print("\n字段新值：")
        for k, v in values.items():
            print("   %-8s %s" % (k, v if v else "（空，将跳过）"))
    if qr:
        print("\n二维码  ：%s" % qr)

    print("\n文件（%d 个）：" % len(files))
    for f, targets in files:
        tx = [t for t in targets if t.get("kind") == "text"]
        so = [t for t in targets if t.get("kind") == "so_text"]
        im = [t for t in targets if t.get("kind") == "image"]
        print("   %-40s  %d 文字  %d 智能对象内  %d 图片" % (
            Path(f).name[:40], len(tx), len(so), len(im)))


def main():
    ap = argparse.ArgumentParser(description="按配置批量换届海报")
    ap.add_argument("cfg", help="probe.py 生成的配置 json")
    ap.add_argument("--dry-run", action="store_true", help="只核对配置，不打开应用")
    ap.add_argument("--limit", type=int, default=0, help="只处理前 N 个文件")
    ap.add_argument("--only", default="", help="只处理指定文件（逗号分隔，文件名即可）")
    ap.add_argument("--format", default="", help="覆盖配置里的输出格式 jpg/png")
    ap.add_argument("--no-source", action="store_true", help="不另存源文件副本")
    args = ap.parse_args()

    if not Path(args.cfg).exists():
        print("配置文件不存在：%s" % args.cfg)
        return 2

    cfg = load_cfg(args.cfg)
    if args.format:
        cfg["format"] = args.format
    if args.no_source:
        cfg["saveSource"] = False

    problems, warns = validate(cfg)

    # group targets by file
    grouped = {}
    for t in cfg.get("targets") or []:
        grouped.setdefault(t["_abs"], []).append(t)

    files = [(f, ts) for f, ts in grouped.items()]
    if args.only:
        want = {x.strip().lower() for x in args.only.split(",") if x.strip()}
        files = [(f, ts) for f, ts in files if Path(f).name.lower() in want]
    if args.limit > 0:
        files = files[:args.limit]

    # Two sources with the same stem (a.psd + a.ai) would write the same jpg
    # and the second would silently overwrite the first.
    stem_count = {}
    for f, _ in files:
        stem_count.setdefault(Path(f).stem, []).append(f)
    base_name = {}
    for stem, group in stem_count.items():
        if len(group) > 1:
            for f in group:
                base_name[f] = "%s_%s" % (stem, Path(f).suffix.lstrip(".").lower())
        else:
            base_name[group[0]] = stem

    print_plan(cfg, files)
    dup = {k: v for k, v in stem_count.items() if len(v) > 1}
    if dup:
        print("\n同名文件（已自动加扩展名后缀区分）：")
        for stem, group in dup.items():
            print("   %s → %s" % (stem, ", ".join(base_name[f] for f in group)))

    if warns:
        print("\n注意：")
        for w in warns:
            print("   · %s" % w)
    if problems:
        print("\n无法执行：")
        for p in problems:
            print("   ✗ %s" % p)
        return 3

    if args.dry_run:
        print("\n--dry-run：只核对，未打开应用、未改任何文件。")
        return 0

    # 应用
    engines = {engine_for(f) for f, _ in files}
    engines.discard("")
    for app in sorted(engines):
        ok, msg = bridge.ensure_running(app, launch=True)
        print("\n   " + msg)
        if not ok:
            print("\n启动失败，无法继续。")
            return 4

    # 执行
    out_root = Path(cfg["out"])
    out_root.mkdir(parents=True, exist_ok=True)
    report = {"config": str(args.cfg), "started": time.strftime("%Y-%m-%d %H:%M:%S"),
              "format": cfg.get("format"), "files": [], "skipped": []}

    print("\n" + "=" * 74)
    print("开始执行")
    print("=" * 74)

    t_start = time.time()
    for i, (f, targets) in enumerate(files, 1):
        name = Path(f).name
        eng = engine_for(f)
        print("\n[%d/%d] %s" % (i, len(files), name))

        if not eng:
            print("   跳过：不支持的格式")
            report["skipped"].append({"file": name, "why": "unsupported format"})
            continue

        text_jobs, image_jobs, skipped = build_jobs(cfg, f, targets)
        for kind, t, why in skipped:
            print("   · 跳过 %s「%s」：%s" % (kind, t.get("field") or t.get("layer") or "?", why))
            report["skipped"].append({"file": name, "field": t.get("field"), "why": why})

        if not text_jobs and not image_jobs:
            print("   没有可执行的改动，跳过")
            continue

        print("   改 %d 处文字，换 %d 张图" % (len(text_jobs), len(image_jobs)))

        base = base_name.get(f) or Path(f).stem
        ext = ".png" if str(cfg.get("format")).lower() == "png" else ".jpg"
        src_ext = Path(f).suffix
        ctx = {
            "mode": "apply",
            "openPath": f,
            "closeAfter": True,
            "outDir": str(out_root),
            "format": cfg.get("format") or "jpg",
            "quality": cfg.get("quality") or 10,
            "baseName": base,
            "saveSource": str(out_root / (base + src_ext)) if cfg.get("saveSource") else "",
            "textJobs": text_jobs,
            "imageJobs": image_jobs,
        }

        jsx = (HERE / ("ps_engine.jsx" if eng == "ps" else "ai_engine.jsx")).read_text(encoding="ascii")
        # str.isalnum() is True for Chinese characters, which would push the
        # filename into the jsx source path and trip the ASCII guard
        tag = "%s_%s_%s" % (eng, "".join(c for c in base if c.isascii() and c.isalnum())[:16] or "f", i)
        ok, data = bridge.run_jsx(eng, jsx, ctx, timeout=1800, verbose=False, engine_tag=tag)

        entry = {"file": name, "engine": eng, "ok": bool(ok)}
        if not ok:
            print("   ✗ 失败：%s" % str(data)[:300])
            entry["error"] = str(data)
            report["files"].append(entry)
            continue

        d = data if isinstance(data, dict) else {}
        entry.update({
            "exported": d.get("exported"),
            "savedSource": d.get("savedSource", ""),
            "texts": d.get("texts") or [],
            "images": d.get("images") or [],
            "exports": d.get("exports") or [],
            "warnings": d.get("warnings") or [],
            "errors": d.get("errors") or [],
        })

        for t in d.get("texts") or []:
            flag = ""
            if t.get("severe"):
                flag = "  ⚠ 缩到 %d%%" % round((t.get("shrinkRatio") or 1) * 100)
            elif t.get("wrapped"):
                flag = "  (自动换 %d 行)" % t["wrapped"]
            elif t.get("shrunk"):
                flag = "  (微缩至 %d%%)" % round((t.get("shrinkRatio") or 1) * 100)
            print("   · %-10s %s%s" % (t.get("field", "")[:10], (t.get("new") or "")[:26], flag))
        for im in d.get("images") or []:
            print("   · 图片 %-12s 已替换（%s）" % ((im.get("name") or "?")[:12], im.get("method", "")))
        for ex in d.get("exports") or []:
            print("   → %s" % ex.get("name"))
        for w in d.get("warnings") or []:
            if "shrank to" not in w:
                print("   ⚠ %s" % w)
        for e in d.get("errors") or []:
            print("   ✗ %s" % e)

        report["files"].append(entry)

    # 汇总
    ok_n = len([x for x in report["files"] if x.get("ok") and not x.get("error")])
    err_n = len([x for x in report["files"] if x.get("error") or x.get("errors")])
    export_n = sum(len(x.get("exports") or []) for x in report["files"])
    warn_n = sum(len([w for w in (x.get("warnings") or [])]) for x in report["files"])
    severe = []
    for x in report["files"]:
        for t in x.get("texts") or []:
            if t.get("severe"):
                severe.append((x["file"], t.get("field"), round((t.get("shrinkRatio") or 1) * 100)))

    report["summary"] = {
        "files": len(files), "ok": ok_n, "errors": err_n,
        "exports": export_n, "warnings": warn_n,
        "seconds": round(time.time() - t_start, 1),
        "severeShrinks": severe,
    }

    rp = out_root / "换届报告.json"
    rp.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n" + "=" * 74)
    print("完成：%d 个文件，导出 %d 张，错误 %d，警告 %d，耗时 %.1fs" % (
        len(files), export_n, err_n, warn_n, time.time() - t_start))
    if severe:
        print("\n字号缩得比较多的地方（建议改短文案或开 wrap）：")
        for f, field, pct in severe[:10]:
            print("   - %-30s %-8s → %d%%" % (f[:30], field, pct))
    print("\n报告：%s" % rp)
    print("成图：%s" % out_root)
    return 0 if err_n == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
