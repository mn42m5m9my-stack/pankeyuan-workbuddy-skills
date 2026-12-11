#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""海报换届 - 探测入口。

扫一个目录下的所有 PSD / AI，读出每个文件的文字层、图片层、画板，
自动猜出「时间 / 地址 / 主题 / 届次 / 二维码」分别是哪一层，
生成一份待填的配置骨架。

用法：
    python probe.py 源文件目录 --out 换届.json
    python probe.py 源文件目录 --no-open        # 只看文件名，不动 PS/AI
    python probe.py 单个文件.psd --out 换届.json

设计原则：探测阶段**只读**。文件打开后不保存、直接关闭；
如果某个文件在探测前就已经被你打开着，则完全不碰它（不关闭）。
"""
import argparse
import json
import os
import re
import sys
from pathlib import Path

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

sys.path.insert(0, str(Path(__file__).parent))
import bridge  # noqa: E402

HERE = Path(__file__).parent
PSD_EXT = {".psd"}
AI_EXT = {".ai", ".ait"}
UNSUPPORTED = {".psb": "PSB 超大画布不支持，请另存为 PSD",
               ".eps": "EPS 不支持，请用 AI 源文件",
               ".pdf": "PDF 不支持，请用 AI 或 PSD 源文件",
               ".jpg": "位图不支持（文字已栅格化，无法改字）",
               ".png": "位图不支持（文字已栅格化，无法改字）"}


# --------------------------------------------------------------------------
# 字段识别
# --------------------------------------------------------------------------
RE_DATE = re.compile(
    r"\d{4}\s*[年.\-/]\s*\d{1,2}"            # 2026年12月 / 2026.12
    r"|\d{1,2}\s*月\s*\d{1,2}"               # 12月4
    r"|\d{1,2}\s*[:：]\s*\d{2}"              # 09:30
    r"|\d{1,2}\s*[-~～—到]\s*\d{1,2}\s*[日号]"  # 4-6日
)
RE_EDITION = re.compile(r"第\s*[0-9一二三四五六七八九十百]+\s*届")
RE_ADDR = re.compile(
    r"(省|市|区|县|镇|路|街|道|号|馆|中心|大厦|广场|酒店|会展|展馆|国际|机场|车站)"
)
RE_PRICE = re.compile(r"(票价|价格|￥|¥|\d+\s*元|免费|门票)")
RE_ORG = re.compile(r"(主办|承办|协办|支持单位|指导单位|主办方|承办方)")
# short captions that LABEL the value next to them -- never the poster title
RE_LABEL = re.compile(
    r"^(抽奖|活动|举办|开展|展出|展期|时间|地点|地址|日期|场馆|展馆|主办|承办|协办|"
    r"扫码|预约|咨询|电话|票价|门票|福利|奖品|规则)"
)


def classify(text, size, max_size, canvas_w, second_size=0):
    """给一段文字猜一个字段名。返回 (field, confidence)。"""
    t = (text or "").strip()
    if not t:
        return "", 0.0
    flat = re.sub(r"\s+", "", t)

    if RE_DATE.search(flat):
        # a pure date line is a strong signal
        if len(flat) <= 30:
            return "时间", 0.9
        return "时间", 0.6
    if RE_EDITION.search(flat):
        # "第12届" alone is the edition number; "第12届<BRAND_A>" is the title
        if len(flat) <= 6:
            return "届次", 0.85
        if len(flat) <= 26:
            return "主题", 0.8
    if RE_LABEL.match(flat) and len(flat) <= 8:
        return "标签", 0.85
    if RE_PRICE.search(flat) and len(flat) <= 20:
        return "票价", 0.7
    if RE_ORG.search(flat):
        return "主办单位", 0.7
    if RE_ADDR.search(flat) and len(flat) >= 5 and len(flat) <= 40:
        return "地址", 0.65
    if max_size > 0 and size >= max_size * 0.92 and 4 <= len(flat) <= 24:
        # when every layer is the same size there is no typographic title here;
        # the real headline is probably an image, so do not invent one
        if second_size > 0 and size < second_size * 1.25:
            return "", 0.0
        return "主题", 0.7
    if len(flat) <= 12:
        return "副标题", 0.3
    return "", 0.0


def is_qr_like(w, h, canvas_w, canvas_h):
    """接近正方形、尺寸不大 —— 二维码 / LOGO 的共同特征。"""
    if not w or not h or not canvas_w:
        return False, ""
    ar = w / h if h else 0
    if not (0.82 <= ar <= 1.22):
        return False, "not square (%.2f)" % ar
    short = min(canvas_w, canvas_h)
    if short <= 0:
        return False, ""
    ratio = max(w, h) / short
    if ratio < 0.04:
        return False, "too small"
    if ratio > 0.42:
        return False, "too big"
    return True, ""


# --------------------------------------------------------------------------
# 探测单个文件
# --------------------------------------------------------------------------
def probe_one(path, engine, verbose=True):
    """返回 (ok, payload, message)"""
    jsx_file = HERE / ("ps_engine.jsx" if engine == "ps" else "ai_engine.jsx")
    jsx = jsx_file.read_text(encoding="ascii")
    tag = "probe_%s_%s" % (engine, re.sub(r"[^0-9A-Za-z]", "", path.stem)[:18] or "f")
    ok, data = bridge.run_jsx(
        engine, jsx,
        {"mode": "probe", "openPath": str(path), "closeAfter": True},
        timeout=600, verbose=verbose, engine_tag=tag,
    )
    if not ok:
        return False, None, data if isinstance(data, str) else str(data)
    if not isinstance(data, dict):
        return False, None, "engine returned non-object payload"
    if not data.get("ok", True):
        return False, None, data.get("fatal") or "engine reported failure"
    return True, data, ""


# --------------------------------------------------------------------------
# 组装
# --------------------------------------------------------------------------
def targets_from_psd(path, data, relname=None):
    """从 PSD 探测结果里抽出可改的层。"""
    out = []
    rel = relname or path.name
    canvas = data.get("canvas") or {}
    cw, ch = canvas.get("w", 0), canvas.get("h", 0)
    layers = data.get("layers") or []

    texts = [l for l in layers if l.get("kind") == "LayerKind.TEXT" and l.get("text")]
    sizes = sorted({l.get("size") or 0 for l in texts}, reverse=True)
    max_size = sizes[0] if sizes else 0
    second_size = sizes[1] if len(sizes) > 1 else 0

    for l in texts:
        field, conf = classify(l.get("text"), l.get("size") or 0, max_size, cw, second_size)
        out.append({
            "file": rel,
            "engine": "ps",
            "kind": "text",
            "field": field,
            "confidence": conf,
            "layer": l.get("name"),
            "old": l.get("text"),
            "size": l.get("size"),
            "box": l.get("box"),
            "just": l.get("justification"),
            "new": "",
        })

    # smart objects that hold live text: editable without touching a pixel
    for l in layers:
        so = l.get("smartObject") or {}
        if l.get("kind") != "LayerKind.SMARTOBJECT" or not so.get("ok"):
            continue
        if so.get("linked"):
            # editing a linked object rewrites a shared external file
            continue
        inners = so.get("texts") or []
        if not inners:
            continue
        inner_sizes = sorted({i.get("size") or 0 for i in inners}, reverse=True)
        imax = inner_sizes[0] if inner_sizes else 0
        isec = inner_sizes[1] if len(inner_sizes) > 1 else 0
        for it in inners:
            field, conf = classify(it.get("contents"), it.get("size") or 0, imax, cw, isec)
            out.append({
                "file": rel,
                "engine": "ps",
                "kind": "so_text",
                "field": field or "智能对象文字",
                "confidence": max(conf, 0.5),
                "layer": l.get("name"),
                "innerLayer": it.get("name"),
                "old": it.get("contents"),
                "size": it.get("size"),
                "box": it.get("box"),
                "soSize": so.get("size"),
                "new": "",
            })

    # image slots
    for l in layers:
        if l.get("kind") not in ("LayerKind.SMARTOBJECT", "LayerKind.NORMAL"):
            continue
        if l.get("isGroup"):
            continue
        hit, why = is_qr_like(l.get("w"), l.get("h"), cw, ch)
        if not hit:
            continue
        name = l.get("name") or ""
        so = l.get("smartObject") or {}
        if l.get("kind") == "LayerKind.SMARTOBJECT" and so.get("ok") and (so.get("texts") or []):
            continue          # it is a text container, not a picture slot
        looks_named = bool(re.search(r"(二维码|QR|qr|码|logo|LOGO)", name))
        out.append({
            "file": rel,
            "engine": "ps",
            "kind": "image",
            "field": "二维码" if (looks_named or l.get("kind") == "LayerKind.SMARTOBJECT") else "图片",
            "confidence": 0.85 if looks_named else (0.5 if l.get("kind") == "LayerKind.SMARTOBJECT" else 0.3),
            "layer": name,
            "old": "",
            "box": l.get("box"),
            "w": l.get("w"), "h": l.get("h"),
            "new": "",
        })
    return out


def targets_from_ai(path, data, relname=None):
    out = []
    rel = relname or path.name
    doc = data.get("doc") or {}
    arts = data.get("artboards") or []
    cw = doc.get("w") or (arts[0].get("w") if arts else 0)
    ch = doc.get("h") or (arts[0].get("h") if arts else 0)

    texts = data.get("texts") or []
    sizes = sorted({t.get("size") or 0 for t in texts}, reverse=True)
    max_size = sizes[0] if sizes else 0
    second_size = sizes[1] if len(sizes) > 1 else 0

    for i, t in enumerate(texts):
        field, conf = classify(t.get("contents"), t.get("size") or 0, max_size, cw, second_size)
        out.append({
            "file": rel,
            "engine": "ai",
            "kind": "text",
            "field": field,
            "confidence": conf,
            "layer": t.get("name") or "",
            "idx": i,
            "old": t.get("contents"),
            "size": t.get("size"),
            "box": t.get("bb"),
            "new": "",
        })

    for i, p in enumerate(data.get("placed") or []):
        hit, why = is_qr_like(p.get("w"), p.get("h"), cw, ch)
        if not hit:
            continue
        name = p.get("name") or ""
        looks_named = bool(re.search(r"(二维码|QR|qr|码)", name))
        out.append({
            "file": rel,
            "engine": "ai",
            "kind": "image",
            "field": "二维码" if looks_named else "图片",
            "confidence": 0.9 if looks_named else 0.45,
            "layer": name,
            "idx": i,
            "idxKind": "placed",
            "old": (p.get("file") or "").split("\\")[-1].split("/")[-1],
            "oldFile": p.get("file") or "",
            "box": p.get("bb"),
            "w": p.get("w"), "h": p.get("h"),
            "new": "",
        })
    for i, r in enumerate(data.get("raster") or []):
        hit, why = is_qr_like(r.get("w"), r.get("h"), cw, ch)
        if not hit:
            continue
        name = r.get("name") or ""
        looks_named = bool(re.search(r"(二维码|QR|qr|码)", name))
        out.append({
            "file": rel,
            "engine": "ai",
            "kind": "image",
            "field": "二维码" if looks_named else "图片",
            "confidence": 0.85 if looks_named else 0.4,
            "layer": name,
            "idx": i,
            "idxKind": "raster",
            "old": "",
            "box": r.get("bb"),
            "w": r.get("w"), "h": r.get("h"),
            "new": "",
        })
    return out


def summarize_file(path, engine, data):
    if engine == "ps":
        doc = data.get("doc") or {}
        canvas = data.get("canvas") or {}
        layers = data.get("layers") or []
        texts = [l for l in layers if l.get("kind") == "LayerKind.TEXT"]
        return {
            "name": path.name, "engine": "PSD",
            "size": "%dx%d" % (canvas.get("w", 0), canvas.get("h", 0)),
            "texts": len(texts), "layers": len(layers),
            "artboards": 1,
        }
    doc = data.get("doc") or {}
    arts = data.get("artboards") or []
    return {
        "name": path.name, "engine": "AI",
        "size": "%dx%d" % (arts[0].get("w", 0) if arts else 0, arts[0].get("h", 0) if arts else 0),
        "texts": len(data.get("texts") or []),
        "layers": len((data.get("texts") or []) + (data.get("placed") or []) + (data.get("raster") or [])),
        "artboards": len(arts),
        "artboard_sizes": ["%dx%d" % (a.get("w", 0), a.get("h", 0)) for a in arts],
    }


# --------------------------------------------------------------------------
# 标题处理策略
# --------------------------------------------------------------------------
def classify_title_strategy(layers, canvas):
    """分成「可整块替换的独立标题位」和「与背景融合、动不了」两类。

    判据是图层占画布的面积比：
      > 0.90  -> 覆盖整张画布，标题和背景焊死在同一层，拆不开
      0.03~0.5 且位于画面上半部、宽扁 -> 像是一个独立的标题位
    中间地带不猜，留给人工确认。
    """
    cw = (canvas or {}).get("w") or 0
    ch = (canvas or {}).get("h") or 0
    standalone, merged, unsure = [], [], []
    if cw <= 0 or ch <= 0:
        return standalone, merged, unsure

    for l in layers:
        kind = (l.get("kind") or "").replace("LayerKind.", "")
        if kind not in ("NORMAL", "SMARTOBJECT"):
            continue
        if not l.get("visible", True):
            continue
        ar = l.get("areaRatio")
        if ar is None:
            w, h = l.get("w") or 0, l.get("h") or 0
            ar = (w * h) / float(cw * ch) if cw and ch else 0
        w = l.get("w") or 1
        h = l.get("h") or 1
        cy = l.get("cy") or 0
        ratio = w / float(h) if h else 0

        if ar > 0.90:
            merged.append(l)
        elif 0.02 <= ar <= 0.55:
            if cy < ch * 0.58 and ratio > 1.6:
                standalone.append(l)
            elif ar < 0.10:
                unsure.append(l)
        else:
            unsure.append(l)
    return standalone, merged, unsure


def report_title_strategy(file_layers, file_canvas, file_summaries):
    """打印「标题能不能动」的判定，直接对应两条处理规则。"""
    print("\n" + "=" * 74)
    print("标题位判定")
    print("=" * 74)
    if not any(s["engine"] == "PSD" for s in file_summaries):
        print("   （本次没有 PSD 文件，跳过）")
        return
    shown = False
    for s in file_summaries:
        fname = s["name"]
        layers = file_layers.get(fname) or []
        canvas = file_canvas.get(fname) or {}
        sa, mg, un = classify_title_strategy(layers, canvas)
        if not sa and not mg:
            continue
        shown = True
        print("   %s" % fname)
        if sa:
            # a dedicated headline layer exists: the full-canvas layer below it
            # is just the background, not a merged headline
            for l in sa[:4]:
                print("      [可即梦重做] %-20s 占画布 %.1f%%  %dx%d" % (
                    (l.get("name") or "")[:20], (l.get("areaRatio") or 0) * 100,
                    l.get("w") or 0, l.get("h") or 0))
        elif mg:
            print("      [融合·不动]  %-20s 覆盖整张画布，拆不出独立标题层" % (
                (mg[0].get("name") or "")[:20],))
            print("      -> 按规则：这张标题不动")
    if not shown:
        print("   （没找到可能是标题的独立图层）")


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description="探测海报源文件，生成换届配置骨架")
    ap.add_argument("src", help="源文件或目录")
    ap.add_argument("--out", default="换届配置.json", help="输出配置路径")
    ap.add_argument("--no-open", action="store_true", help="不打开文件，只列清单")
    ap.add_argument("--ext", default="", help="只处理指定扩展名，逗号分隔，如 psd,ai")
    args = ap.parse_args()

    src = Path(args.src).expanduser().resolve()
    if not src.exists():
        print("路径不存在：%s" % src)
        return 2

    if src.is_file():
        files = [src]
        root = src.parent
    else:
        root = src
        files = []
        for p in sorted(root.rglob("*")):
            if p.is_file() and p.suffix.lower() in (PSD_EXT | AI_EXT | set(UNSUPPORTED)):
                files.append(p)

    if args.ext:
        want = {"." + e.strip().lstrip(".").lower() for e in args.ext.split(",") if e.strip()}
        files = [f for f in files if f.suffix.lower() in want]

    if not files:
        print("目录里没找到 PSD / AI 文件：%s" % root)
        return 2

    print("=" * 74)
    print("扫描到 %d 个文件  ·  %s" % (len(files), root))
    print("=" * 74)

    usable, skipped = [], []
    for f in files:
        ext = f.suffix.lower()
        if ext in UNSUPPORTED:
            skipped.append((f, UNSUPPORTED[ext]))
            continue
        usable.append((f, "ps" if ext in PSD_EXT else "ai"))

    if skipped:
        print("\n跳过 %d 个不支持的文件：" % len(skipped))
        for f, why in skipped:
            print("   - %-40s  %s" % (f.name, why))

    if args.no_open:
        print("\n--no-open：只列文件，未打开应用。")
        for f, eng in usable:
            print("   [%s] %s" % (eng.upper(), f.name))
        return 0

    # 应用启动
    print()
    for app in ("ps", "ai"):
        need = any(e == app for _, e in usable)
        if not need:
            continue
        if not bridge._com_alive(app):
            ok, msg = bridge.ensure_running(app, launch=True)
            print("   " + msg)
            if not ok:
                print("\n启动失败，无法继续。")
                return 3
        else:
            print("   %s 已连接（复用正在运行的实例）" % bridge.APP_NAMES[app])

    out_path = Path(args.out)
    if not out_path.is_absolute():
        out_path = Path.cwd() / out_path
    out_dir = out_path.parent

    print("\n开始探测（只读，不改文件）：")
    all_targets = []
    file_summaries = []
    failures = []
    FILE_LAYERS = {}
    FILE_CANVAS = {}

    for idx, (f, eng) in enumerate(usable, 1):
        print("  [%d/%d] %-44s" % (idx, len(usable), f.name[:44]), end="  ", flush=True)
        ok, data, msg = probe_one(f, eng, verbose=False)
        if not ok:
            print("失败")
            failures.append((f.name, msg))
            continue
        s = summarize_file(f, eng, data)
        # paths in the config are resolved against the config's own folder,
        # so they must be relative to THAT, not to the scanned root
        try:
            relname = os.path.relpath(str(f), str(out_dir)).replace("\\", "/")
        except Exception:
            relname = f.name
        ts = (targets_from_psd(f, data, relname) if eng == "ps"
              else targets_from_ai(f, data, relname))
        n_text = len([t for t in ts if t["kind"] == "text"])
        n_so = len([t for t in ts if t["kind"] == "so_text"])
        n_img = len([t for t in ts if t["kind"] == "image"])
        # a file whose only live text lives inside smart objects is still editable
        if s["texts"] == 0 and n_so == 0:
            s["no_text"] = True
        all_targets.extend(ts)
        if eng == "ps":
            FILE_LAYERS[f.name] = data.get("layers") or []
            FILE_CANVAS[f.name] = data.get("canvas") or {}
        line = "%s  %-11s %d 文字 / %d 图片位" % (s["engine"], s["size"], n_text, n_img)
        if n_so:
            line += "  +%d 智能对象内文字(可改)" % n_so
        if s.get("artboards", 1) > 1:
            line += "  %d 画板" % s["artboards"]
        if s.get("no_text"):
            line += "   << 没有可编辑文字，已转曲或栅格化，改不了"
        print(line)
        file_summaries.append(s)

    if failures:
        print("\n探测失败 %d 个：" % len(failures))
        for name, msg in failures:
            print("   - %s\n     %s" % (name, str(msg)[:300].replace("\n", "\n     ")))

    if not all_targets:
        # 没有可改文字恰恰是「标题要整块重做」的典型情况，判定必须照样给出
        report_title_strategy(FILE_LAYERS, FILE_CANVAS, file_summaries)
        dead = [s for s in file_summaries if s.get("no_text")]
        print("\n没有探测到任何可改的文字层。")
        if dead:
            print("以下文件没有可编辑文字，需要回原设计稿改，或把文字重排成文字层：")
            for s in dead:
                print("   - %s" % s["name"])
        else:
            print("源文件里没有文字层，也可能是图层被全部锁定或隐藏。")
        return 4

    # 字段聚合
    fields = {}
    for t in all_targets:
        if t["kind"] not in ("text", "so_text"):
            continue
        fn = t.get("field") or ""
        if fn and fn != "标签":
            fields.setdefault(fn, 0)
            fields[fn] += 1

    # 配置
    def clean(t):
        return {k: v for k, v in t.items() if k not in ("confidence",) and v != ""}

    # Only secondary lines may wrap. A time or an address split across two
    # lines reads worse than the same line shrunk by 8%: wrapping is right for
    # supporting copy, wrong for the facts people scan for.
    WRAPPABLE = {"副标题", "说明", "备注", "主办单位", "协办单位", "支持单位", "票价说明"}
    for t in all_targets:
        if t.get("kind") != "text":
            continue
        if t.get("field") in WRAPPABLE:
            t["wrap"] = True
            t["maxLines"] = 2

    # "标签" is the small caption on a plaque ("venue", "date"): its VALUE sits
    # in the layer next to it. Changing the label is rare, so it parks in
    # _unknown instead of cluttering targets.
    known = [t for t in all_targets if t.get("field") and t.get("field") != "标签"]
    unknown = [t for t in all_targets if not t.get("field") or t.get("field") == "标签"]

    cfg = {
        "_说明": ("填好 values 里的新值即可开跑。targets 是已识别出的层；"
                  "_unknown 是没认出来的文字/图片，需要改的话把它整条复制进 targets 并补上 field。"),
        "out": "换届输出",
        "format": "jpg",
        "quality": 10,
        "saveSource": True,
        "values": {k: "" for k in sorted(fields, key=lambda x: -fields[x])},
        "targets": [clean(t) for t in known],
        "_unknown": [clean(t) for t in unknown],
    }
    if "二维码" in {t.get("field") for t in all_targets if t["kind"] == "image"}:
        cfg["qrcode"] = ""   # 一张二维码图片，所有未单独指定的图片位都用它

    out_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")

    # 报告
    print("\n" + "=" * 74)
    print("字段识别结果")
    print("=" * 74)
    if fields:
        for fn, cnt in sorted(fields.items(), key=lambda x: -x[1]):
            print("   %-8s 出现在 %d 处" % (fn, cnt))
    else:
        print("   （没认出标准字段，所有文字都会列进 targets，请手工指定 field）")

    unknown = [t for t in all_targets if t["kind"] == "text" and not t.get("field")]
    if unknown:
        print("\n未归类的文字 %d 处（需要你确认要不要改）：" % len(unknown))
        for t in unknown[:15]:
            print("   - %-28s %r" % (t["file"][:28], (t["old"] or "")[:36]))
        if len(unknown) > 15:
            print("   … 另有 %d 处" % (len(unknown) - 15))

    so_targets = [t for t in all_targets if t["kind"] == "so_text"]
    if so_targets:
        print("\n智能对象内部可改文字 %d 处（字体/描边/投影原样保留）：" % len(so_targets))
        for t in so_targets[:12]:
            print("   - %-18s %-10s %r" % (
                (t.get("layer") or "")[:18], (t.get("field") or "")[:10], (t.get("old") or "")[:34]))

    report_title_strategy(FILE_LAYERS, FILE_CANVAS, file_summaries)

    imgs = [t for t in all_targets if t["kind"] == "image"]
    if imgs:
        print("\n图片位候选 %d 处：" % len(imgs))
        for t in imgs[:12]:
            print("   - %-24s %-6s %sx%s  可信度 %.0f%%" % (
                (t.get("layer") or "(未命名)")[:24], t["field"],
                t.get("w"), t.get("h"), (t.get("confidence") or 0) * 100))

    print("\n配置已写入：%s" % out_path)
    print("\n下一步：")
    print("   1. 打开这个 json，把 values 里的字段填上新一届的值")
    print("   2. python run.py 换届配置.json --dry-run    # 核对")
    print("   3. python run.py 换届配置.json --limit 1    # 先出一张看效果")
    print("   4. python run.py 换届配置.json              # 全量")
    return 0


if __name__ == "__main__":
    sys.exit(main())
