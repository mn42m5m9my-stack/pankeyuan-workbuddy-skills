# -*- coding: utf-8 -*-
"""Build a single-file offline HTML acceptance report for Pro runs.

Thumbnails are embedded as base64 so the file can be sent to a client or a
colleague without any accompanying assets.
"""

import argparse
import base64
import html
import json
import os
import sys

CSS = """
:root{--bg:#f6f7f9;--card:#fff;--ink:#1c2028;--muted:#6b7280;--line:#e5e7eb;
--ok:#0f7a55;--warn:#a35b00;--bad:#b42318;--accent:#2f4f7f}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);
font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","Microsoft YaHei",sans-serif;
font-size:14px;line-height:1.6}.wrap{max-width:1080px;margin:0 auto;padding:32px 24px 64px}
h1{font-size:24px;font-weight:600;margin:0 0 6px}h2{font-size:16px;font-weight:600;margin:28px 0 12px}
.sub{color:var(--muted);margin:0 0 24px}.cards{display:flex;gap:12px;flex-wrap:wrap;margin-bottom:20px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px 18px;min-width:150px}
.card .num{font-size:26px;font-weight:600;line-height:1.2}.card .lbl{color:var(--muted);font-size:12px}
.job{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:20px;margin-bottom:18px}
.job h3{margin:0 0 4px;font-size:17px;font-weight:600}.tag{display:inline-block;padding:2px 10px;
border-radius:999px;font-size:12px;margin-right:6px}.t-ok{background:#e6f4ee;color:var(--ok)}
.t-warn{background:#fff2dd;color:var(--warn)}.t-bad{background:#fdeceb;color:var(--bad)}
.t-idle{background:#eef1f5;color:var(--muted)}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:14px;margin-top:14px}
.thumb{width:100%;border:1px solid var(--line);border-radius:8px;background:#eef0f3;display:block}
.cap{color:var(--muted);font-size:12px;margin-top:6px;word-break:break-all}
table{width:100%;border-collapse:collapse;margin-top:12px;font-size:13px}
th,td{text-align:left;padding:7px 9px;border-bottom:1px solid var(--line);vertical-align:top}
th{color:var(--muted);font-weight:500;white-space:nowrap}td code{font-size:12px;word-break:break-all}
ul{margin:8px 0 0;padding-left:20px}li{margin:3px 0}.note{background:#f0f4fa;border-left:3px solid var(--accent);
padding:10px 14px;border-radius:6px;color:#33415c;margin-top:18px;font-size:13px}
footer{color:var(--muted);font-size:12px;margin-top:32px;border-top:1px solid var(--line);padding-top:14px}
"""


def _thumb(path, max_px=420):
    if not path or not os.path.isfile(path):
        return ""
    try:
        from PIL import Image
        import io
        with Image.open(path) as im:
            im = im.convert("RGB")
            im.thumbnail((max_px, max_px), Image.BILINEAR)
            buf = io.BytesIO()
            im.save(buf, format="JPEG", quality=72)
        return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
    except Exception:
        return ""


def _img(src, caption):
    if not src:
        return '<div class="cap">无预览图</div>'
    return ('<img class="thumb" src="' + src + '" alt="thumbnail">'
            '<div class="cap">' + html.escape(caption) + '</div>')


def _tag(status):
    mapping = {"done": ("t-ok", "完成"), "partial": ("t-warn", "部分完成"),
               "failed": ("t-bad", "失败"), "skipped": ("t-idle", "跳过"),
               "dry-run": ("t-idle", "预演")}
    cls, label = mapping.get(status, ("t-idle", status))
    return '<span class="tag ' + cls + '">' + label + '</span>'


def _rows(pairs):
    out = []
    for k, v in pairs:
        if v is None or v == "" or v == []:
            continue
        if isinstance(v, (list, tuple)):
            v = "<br>".join(html.escape(str(x)) for x in v)
        elif isinstance(v, dict):
            v = "<br>".join(html.escape(str(k2)) + ": " + html.escape(str(v2)) for k2, v2 in v.items())
        else:
            v = html.escape(str(v))
        out.append("<tr><th>" + html.escape(str(k)) + "</th><td>" + v + "</td></tr>")
    return "<table>" + "".join(out) + "</table>" if out else ""


def build(out_dir, report_path=None):
    jobs = []
    if os.path.isdir(out_dir):
        for name in sorted(os.listdir(out_dir)):
            sp = os.path.join(out_dir, name, "status.json")
            if os.path.isfile(sp):
                with open(sp, "r", encoding="utf-8") as fh:
                    jobs.append(json.load(fh))
    if not jobs:
        jobs = [{"name": "(无任务)", "status": "idle", "notes": ["输出目录中没有 status.json"]}]

    counts = {}
    for j in jobs:
        counts[j.get("status", "unknown")] = counts.get(j.get("status", "unknown"), 0) + 1
    cards = [("任务总数", len(jobs)), ("完成", counts.get("done", 0)),
             ("部分完成", counts.get("partial", 0)), ("失败", counts.get("failed", 0)),
             ("跳过", counts.get("skipped", 0))]
    card_html = "".join('<div class="card"><div class="num">' + str(v) +
                        '</div><div class="lbl">' + html.escape(k) + '</div></div>'
                        for k, v in cards)

    blocks = []
    for j in jobs:
        src = _thumb(j.get("source_image", ""))
        prev = _thumb(j.get("preview", ""))
        scores = [r.get("similarity") for r in j.get("iterations", []) if "similarity" in r]
        rows = [
            ("状态", None),
            ("目标软件", ", ".join(j.get("targets", [])) or "未指定"),
            ("探测到的软件", j.get("detected_targets")),
            ("Blender 发现途径", j.get("blender_detected_via")),
            ("C4D 发现途径", j.get("c4d_detected_via")),
            ("Blender 可执行文件", j.get("blender_exe")),
            ("C4D 可执行文件", j.get("c4d_exe")),
            ("c4dpy 可执行文件", j.get("c4dpy_exe")),
            ("自动补位", j.get("auto_fallback")),
            ("C4D 通道", j.get("c4d_mode")),
            ("Blender 通道", j.get("blender_mode")),
            ("GLB 结构校验", j.get("glb_verification")),
            ("像素相似度序列", ", ".join("%.4f" % s for s in scores) if scores else None),
            ("输出文件", j.get("outputs")),
            ("迭代记录", j.get("iteration_notes")),
            ("告警 / 降级原因", j.get("warnings")),
            ("错误", j.get("errors")),
        ]
        blocks.append(
            '<section class="job"><h3>' + html.escape(j.get("name", "(无名)")) + '</h3>' +
            _tag(j.get("status", "unknown")) +
            '<div class="grid"><div>' + _img(src, "参考图 " + os.path.basename(j.get("source_image", "") or "")) +
            '</div><div>' + _img(prev, "渲染预览 " + os.path.basename(j.get("preview", "") or "")) +
            '</div></div>' + _rows(rows) + '</section>')

    doc = (
        '<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<title>图片转 3D 工程 · Pro 验收报告</title><style>' + CSS + '</style></head><body><div class="wrap">'
        '<h1>图片转 3D 工程 · Pro 验收报告</h1>'
        '<p class="sub">标准版 scene.json → 导出 → 本机软件自动搭建 → 预览迭代 → 交付清单</p>'
        '<div class="cards">' + card_html + '</div>'
        '<h2>任务明细</h2>' + "".join(blocks) +
        '<div class="note">像素相似度是灰度 MAE、曝光与边缘能量的统计量，'
        '仅用于判断迭代是否收敛，不是几何精度或画面质量评分。'
        '场景尺寸、材质与灯光均为基于单张图片的估计值，需人工复核。</div>'
        '<footer>image-to-3d-scene-pro · 单文件离线报告 · 由 make_report.py 生成</footer>'
        '</div></body></html>')
    path = report_path or os.path.join(out_dir, "验收报告.html")
    parent = os.path.dirname(os.path.abspath(path))
    if parent and not os.path.isdir(parent):
        os.makedirs(parent)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(doc)
    return path


def main():
    ap = argparse.ArgumentParser(description="Build the Pro HTML acceptance report")
    ap.add_argument("out_dir")
    ap.add_argument("--out")
    args = ap.parse_args()
    path = build(args.out_dir, args.out)
    print("wrote %s" % path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
