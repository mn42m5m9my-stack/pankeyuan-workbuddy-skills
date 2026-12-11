#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
把 spec 渲染成可点击的 HTML 原型 —— 给领导演示流程用。

    python render_html.py specs/*.json --out prototype.html --title "小程序改版"

特性：
  · 页面按像素级还原，可切换、可键盘左右翻页
  · 图片默认内嵌 base64，产出单文件，发给谁都能开
  · spec 里给节点加 "link": "02-详情" 就能点着跳转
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

MAX_EMBED_BYTES = 2_500_000  # 单图超过 2.5MB 就外链，避免 HTML 过大

# 与插件 plugin/code.js 里的 ICONS 保持一致（lucide 风格，MIT）
ICONS = {
    "search": "<circle cx=\"11\" cy=\"11\" r=\"8\"/><path d=\"m21 21-4.3-4.3\"/>",
    "home": "<path d=\"m3 9 9-7 9 7v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z\"/><polyline points=\"9 22 9 12 15 12 15 22\"/>",
    "user": "<path d=\"M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2\"/><circle cx=\"12\" cy=\"7\" r=\"4\"/>",
    "cart": "<circle cx=\"8\" cy=\"21\" r=\"1\"/><circle cx=\"19\" cy=\"21\" r=\"1\"/><path d=\"M2.05 2.05h2l2.66 12.42a2 2 0 0 0 2 1.58h9.78a2 2 0 0 0 1.95-1.57l1.65-7.43H5.12\"/>",
    "arrowLeft": "<path d=\"m15 18-6-6 6-6\"/>",
    "arrowRight": "<path d=\"m9 18 6-6-6-6\"/>",
    "arrowUp": "<path d=\"m18 15-6-6-6 6\"/>",
    "arrowDown": "<path d=\"m6 9 6 6 6-6\"/>",
    "chevronRight": "<path d=\"m9 18 6-6-6-6\"/>",
    "plus": "<path d=\"M5 12h14\"/><path d=\"M12 5v14\"/>",
    "minus": "<path d=\"M5 12h14\"/>",
    "close": "<path d=\"M18 6 6 18\"/><path d=\"m6 6 12 12\"/>",
    "check": "<path d=\"M20 6 9 17l-5-5\"/>",
    "star": "<polygon points=\"12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2\"/>",
    "heart": "<path d=\"M19 14c1.49-1.46 3-3.21 3-5.5A5.5 5.5 0 0 0 16.5 3c-1.76 0-3 .5-4.5 2-1.5-1.5-2.74-2-4.5-2A5.5 5.5 0 0 0 2 8.5c0 2.3 1.5 4.05 3 5.5l7 7Z\"/>",
    "share": "<circle cx=\"18\" cy=\"5\" r=\"3\"/><circle cx=\"6\" cy=\"12\" r=\"3\"/><circle cx=\"18\" cy=\"19\" r=\"3\"/><line x1=\"8.59\" y1=\"13.51\" x2=\"15.42\" y2=\"17.49\"/><line x1=\"15.41\" y1=\"6.51\" x2=\"8.59\" y2=\"10.49\"/>",
    "location": "<path d=\"M20 10c0 6-8 12-8 12s-8-6-8-12a8 8 0 0 1 16 0Z\"/><circle cx=\"12\" cy=\"10\" r=\"3\"/>",
    "phone": "<path d=\"M22 16.92v3a2 2 0 0 1-2.18 2 19.79 19.79 0 0 1-8.63-3.07 19.5 19.5 0 0 1-6-6 19.79 19.79 0 0 1-3.07-8.67A2 2 0 0 1 4.11 2h3a2 2 0 0 1 2 1.72 12.84 12.84 0 0 0 .7 2.81 2 2 0 0 1-.45 2.11L8.09 9.91a16 16 0 0 0 6 6l1.27-1.27a2 2 0 0 1 2.11-.45 12.84 12.84 0 0 0 2.81.7A2 2 0 0 1 22 16.92z\"/>",
    "camera": "<path d=\"M14.5 4h-5L7 7H4a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V9a2 2 0 0 0-2-2h-3l-2.5-3z\"/><circle cx=\"12\" cy=\"13\" r=\"3\"/>",
    "filter": "<polygon points=\"22 3 2 3 10 12.46 10 19 14 21 14 12.46 22 3\"/>",
    "menu": "<line x1=\"4\" y1=\"12\" x2=\"20\" y2=\"12\"/><line x1=\"4\" y1=\"6\" x2=\"20\" y2=\"6\"/><line x1=\"4\" y1=\"18\" x2=\"20\" y2=\"18\"/>",
    "bell": "<path d=\"M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9\"/><path d=\"M10.3 21a1.94 1.94 0 0 0 3.4 0\"/>",
    "clock": "<circle cx=\"12\" cy=\"12\" r=\"10\"/><polyline points=\"12 6 12 12 16 14\"/>",
    "more": "<circle cx=\"12\" cy=\"12\" r=\"1\"/><circle cx=\"19\" cy=\"12\" r=\"1\"/><circle cx=\"5\" cy=\"12\" r=\"1\"/>",
    "refresh": "<path d=\"M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8\"/><path d=\"M21 3v5h-5\"/><path d=\"M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16\"/><path d=\"M8 16H3v5\"/>",
    "trash": "<path d=\"M3 6h18\"/><path d=\"M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6\"/><path d=\"M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2\"/>",
    "edit": "<path d=\"M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7\"/><path d=\"M18.5 2.5a2.12 2.12 0 0 1 3 3L12 15l-4 1 1-4Z\"/>",
    "download": "<path d=\"M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4\"/><polyline points=\"7 10 12 15 17 10\"/><line x1=\"12\" y1=\"15\" x2=\"12\" y2=\"3\"/>",
    "calendar": "<rect x=\"3\" y=\"4\" width=\"18\" height=\"18\" rx=\"2\" ry=\"2\"/><line x1=\"16\" y1=\"2\" x2=\"16\" y2=\"6\"/><line x1=\"8\" y1=\"2\" x2=\"8\" y2=\"6\"/><line x1=\"3\" y1=\"10\" x2=\"21\" y2=\"10\"/>",
    "coupon": "<path d=\"M2 9a3 3 0 0 1 0 6v2a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-2a3 3 0 0 1 0-6V7a2 2 0 0 0-2-2H4a2 2 0 0 0-2 2Z\"/><path d=\"M13 5v2\"/><path d=\"M13 17v2\"/><path d=\"M13 11v2\"/>",
    "gift": "<rect x=\"3\" y=\"8\" width=\"18\" height=\"4\" rx=\"1\"/><path d=\"M12 8v13\"/><path d=\"M19 12v7a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2v-7\"/><path d=\"M7.5 8a2.5 2.5 0 0 1 0-5A4.8 8 0 0 1 12 8a4.8 8 0 0 1 4.5-5 2.5 2.5 0 0 1 0 5\"/>",
    "wallet": "<path d=\"M19 7V4a1 1 0 0 0-1-1H5a2 2 0 0 0 0 4h15a1 1 0 0 1 1 1v4h-3a2 2 0 0 0 0 4h3a1 1 0 0 0 1-1v-2a1 1 0 0 0-1-1\"/><path d=\"M3 5v14a2 2 0 0 0 2 2h15a1 1 0 0 0 1-1v-4\"/>",
    "service": "<path d=\"M3 18a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h5a4 4 0 0 1 4 4 4 4 0 0 1 4-4h5a1 1 0 0 1 1 1v13a1 1 0 0 1-1 1h-6a3 3 0 0 0-3 3 3 3 0 0 0-3-3z\"/>",
    "scan": "<path d=\"M3 7V5a2 2 0 0 1 2-2h2\"/><path d=\"M17 3h2a2 2 0 0 1 2 2v2\"/><path d=\"M21 17v2a2 2 0 0 1-2 2h-2\"/><path d=\"M7 21H5a2 2 0 0 1-2-2v-2\"/>",
    "play": "<polygon points=\"6 3 20 12 6 21 6 3\"/>",
    "dot": "<circle cx=\"12\" cy=\"12\" r=\"9\"/>",
    "sprout": "<path d=\"M7 20h10\"/><path d=\"M12 20c0-4.5 2.2-7.4 6.5-8.4-.9 4.3-3.3 6.9-6.5 8.4z\"/><path d=\"M12 20c0-3.4-1.7-6.2-5.4-7.8.1 4.3 2.3 6.6 5.4 7.8z\"/>",
    "leaf": "<path d=\"M11 20A7 7 0 0 1 9.8 6.1C15.5 5 17 4.5 19 2c1 2 2 4.2 2 8 0 5.5-4.8 10-10 10Z\"/><path d=\"M2 21c0-3 1.9-5.4 5.1-6C9.5 14.5 12 13 13 12\"/>",
    "coffee": "<path d=\"M10 2v2\"/><path d=\"M14 2v2\"/><path d=\"M16 8a1 1 0 0 1 1 1v8a4 4 0 0 1-4 4H7a4 4 0 0 1-4-4V9a1 1 0 0 1 1-1h14a4 4 0 1 1 0 8h-1\"/><path d=\"M6 2v2\"/>",
    "compass": "<circle cx=\"12\" cy=\"12\" r=\"10\"/><polygon points=\"16.2 7.8 14.1 14.1 7.8 16.2 9.9 9.9 16.2 7.8\"/>",
    "users": "<path d=\"M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2\"/><circle cx=\"9\" cy=\"7\" r=\"4\"/><path d=\"M22 21v-2a4 4 0 0 0-3-3.9\"/><path d=\"M16 3.1a4 4 0 0 1 0 7.8\"/>",
    "bag": "<path d=\"M6 2 3 6v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V6l-3-4Z\"/><path d=\"M3 6h18\"/><path d=\"M16 10a4 4 0 0 1-8 0\"/>"
}


def svg_icon(name, color, stroke_width, w, h):
    body = ICONS.get(name) or ICONS.get("dot")
    return (
        '<svg viewBox="0 0 24 24" fill="none" stroke="%s" stroke-width="%s" '
        'stroke-linecap="round" stroke-linejoin="round" '
        'style="width:%dpx;height:%dpx;display:block">%s</svg>'
        % (color, stroke_width, int(w or 24), int(h or 24), body))


def esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def css_color(c):
    return c if isinstance(c, str) else "#000000"


def css_bg(fill):
    if not fill:
        return "transparent"
    if isinstance(fill, str):
        return fill
    if isinstance(fill, list) and fill:
        return css_bg(fill[0])
    if isinstance(fill, dict):
        if fill.get("type") == "gradient":
            stops = fill.get("stops") or []
            parts = []
            for s in stops:
                at = s.get("at", 0)
                parts.append("%s %d%%" % (css_color(s.get("color", "#000")), round(at * 100)))
            ang = fill.get("angle", 180)
            return "linear-gradient(%sdeg, %s)" % (ang, ", ".join(parts))
        if fill.get("type") == "solid":
            return css_color(fill.get("color", "#000"))
    return "transparent"


def css_shadow(sh):
    if not sh:
        return "none"
    lst = sh if isinstance(sh, list) else [sh]
    parts = []
    for s in lst:
        parts.append("%dpx %dpx %dpx %dpx %s" % (
            s.get("x", 0), s.get("y", 0), s.get("blur", 0), s.get("spread", 0),
            s.get("color", "#00000026")))
    return ", ".join(parts)


def radius_css(r):
    if isinstance(r, (int, float)):
        return "%dpx" % r
    if isinstance(r, dict):
        return "%dpx %dpx %dpx %dpx" % (r.get("tl", 0), r.get("tr", 0),
                                        r.get("br", 0), r.get("bl", 0))
    return "0"


def img_data_uri(src, base_dir):
    p = src if os.path.isabs(src) else os.path.join(base_dir, src)
    if not os.path.exists(p):
        return None
    if os.path.getsize(p) > MAX_EMBED_BYTES:
        return None
    ext = os.path.splitext(p)[1].lower().lstrip(".") or "png"
    mime = "image/jpeg" if ext in ("jpg", "jpeg") else "image/" + ext
    with open(p, "rb") as f:
        return "data:%s;base64,%s" % (mime, base64.b64encode(f.read()).decode("ascii"))


def node_html(n, base_dir, page_names):
    t = str(n.get("type", "")).lower()
    x, y = n.get("x", 0), n.get("y", 0)
    w, h = n.get("w", 0), n.get("h", 0)
    common = "position:absolute;left:%spx;top:%spx;" % (round(x, 1), round(y, 1))
    if w:
        common += "width:%spx;" % round(w, 1)
    if h:
        common += "height:%spx;" % round(h, 1)
    if n.get("opacity") is not None and n.get("opacity") != 1:
        common += "opacity:%s;" % n["opacity"]
    if n.get("visible") is False:
        common += "display:none;"

    inner = ""
    if t in ("rect", "rectangle", "frame", "group", "ellipse", "circle"):
        radius = n.get("radius", 0)
        if t in ("ellipse", "circle"):
            radius = "50%"
        style = common + "background:%s;" % css_bg(n.get("fill"))
        if radius:
            style += "border-radius:%s;" % (radius if radius == "50%" else radius_css(radius))
        if n.get("shadow"):
            style += "box-shadow:%s;" % css_shadow(n["shadow"])
        if n.get("stroke"):
            st = n["stroke"]
            style += "border:%spx solid %s;box-sizing:border-box;" % (
                st.get("width", 1), st.get("color", "#E5E6EB"))
        if t == "frame" and n.get("clip") is not False:
            style += "overflow:hidden;"
        kids = "".join(node_html(c, base_dir, page_names) for c in (n.get("children") or []))
        inner = '<div style="%s">%s</div>' % (style, kids)

    elif t == "text":
        size = n.get("size", 28)
        lh = n.get("lineHeight", 1.4)
        lh_css = ("%spx" % round(size * lh, 1)) if isinstance(lh, (int, float)) and lh <= 3 else (
            ("%spx" % lh) if isinstance(lh, (int, float)) else "1.4")
        style = common
        style += "font-size:%spx;line-height:%s;" % (round(size, 1), lh_css)
        style += "color:%s;" % n.get("color", "#1D2129")
        style += "font-weight:%s;" % n.get("weight", 400)
        style += "text-align:%s;" % n.get("align", "left")
        if n.get("letterSpacing"):
            style += "letter-spacing:%spx;" % n["letterSpacing"]
        style += ("display:flex;align-items:center;"
                  if str(n.get("alignV", "")).upper() == "CENTER" else "")
        inner = '<div style="%s">%s</div>' % (style, esc(n.get("text", "")).replace("\n", "<br>"))

    elif t == "image":
        uri = img_data_uri(n.get("src", ""), base_dir) if n.get("src") else None
        if uri:
            style = common + "background-image:url(%s);background-size:cover;background-position:center;" % uri
        else:
            style = common + "background:#F2F3F5;border:1px dashed #D9DBE0;box-sizing:border-box;"
        if n.get("radius"):
            style += "border-radius:%s;" % radius_css(n["radius"])
        inner = '<div style="%s"></div>' % style

    elif t == "icon":
        color = n.get("color", "#86909C")
        style = common + "display:flex;align-items:center;justify-content:center;"
        inner = '<div style="%s" title="%s">%s</div>' % (
            style, esc(n.get("icon", "")),
            svg_icon(n.get("icon", ""), color, n.get("strokeWidth", 2), w, h))

    elif t == "line":
        style = common + "background:%s;border-radius:%s;" % (
            n.get("color", "#E5E6EB"), radius_css(n.get("radius", 0)))
        inner = '<div style="%s"></div>' % style

    link = n.get("link")
    if link and link in page_names:
        inner = ('<div onclick="go(\'%s\')" style="position:absolute;left:0;top:0;'
                 'width:100%%;height:100%%;cursor:pointer;">%s</div>' % (esc(link), inner))
    return inner


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("specs", nargs="+")
    ap.add_argument("--out", default="prototype.html")
    ap.add_argument("--title", default="小程序改版 · 可点击原型")
    ap.add_argument("--zoom", type=float, default=0.46, help="默认显示缩放")
    args = ap.parse_args()

    files = []
    for pattern in args.specs:
        files.extend(sorted(glob.glob(pattern)))

    pages = []
    for f in files:
        with open(f, "r", encoding="utf-8") as fh:
            spec = json.load(fh)
        page = spec.get("page") or {}
        base_dir = os.path.dirname(os.path.abspath(f))
        if os.path.basename(base_dir) == "specs":
            base_dir = os.path.dirname(base_dir)
        pages.append({
            "spec": spec,
            "page": page,
            "base": base_dir,
            "name": page.get("name") or os.path.basename(f),
            "w": page.get("w") or 750,
            "h": page.get("h") or 1624,
        })

    page_names = {p["name"] for p in pages}

    blocks = []
    tabs = []
    for i, p in enumerate(pages):
        bg = p["page"].get("background", "#FFFFFF")
        kids = "".join(node_html(c, p["base"], page_names) for c in (p["page"].get("children") or []))
        blocks.append(
            '<div class="page" id="p%d" style="width:%dpx;height:%dpx;background:%s">%s</div>'
            % (i, p["w"], p["h"], bg, kids))
        tabs.append('<button class="tab" onclick="go(%d)">%s</button>' % (i, esc(p["name"])))

    html = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>%(title)s</title>
<style>
  * { box-sizing: border-box; }
  body {
    margin: 0; min-height: 100vh; background: #111318;
    font-family: -apple-system, "PingFang SC", "Microsoft YaHei", sans-serif;
    display: flex; flex-direction: column; align-items: center;
    padding: 28px 20px 40px;
  }
  .head { color: #E8EAED; font-size: 15px; letter-spacing: .5px; margin-bottom: 4px; }
  .sub { color: #6B7280; font-size: 12px; margin-bottom: 20px; }
  .stage { position: relative; }
  .phone {
    position: relative;
    border-radius: 44px;
    background: #000;
    padding: 10px;
    box-shadow: 0 30px 80px rgba(0,0,0,.55), 0 0 0 1px #2A2D33 inset;
  }
  .screen { position: relative; overflow: hidden; border-radius: 36px; background: #fff; }
  .page { position: absolute; left: 0; top: 0; display: none; transform-origin: top left; }
  .page.on { display: block; }
  .tabbar {
    display: flex; gap: 8px; flex-wrap: wrap; justify-content: center;
    margin-top: 22px; max-width: 720px;
  }
  .tab {
    background: #1C1F26; color: #9CA3AF; border: 1px solid #2A2D33;
    border-radius: 999px; padding: 7px 16px; font-size: 12px; cursor: pointer;
    transition: all .16s; font-family: inherit;
  }
  .tab:hover { border-color: #3F444D; color: #D1D5DB; }
  .tab.on { background: #2B5CFF; border-color: #2B5CFF; color: #fff; }
  .hint { color: #4B5563; font-size: 11px; margin-top: 18px; }
  .zoom { display: flex; align-items: center; gap: 10px; color: #6B7280; font-size: 11px; margin-top: 14px; }
  input[type=range] { width: 180px; accent-color: #2B5CFF; }
</style></head>
<body>
  <div class="head">%(title)s</div>
  <div class="sub">点下方标签或按 ← → 翻页</div>
  <div class="stage">
    <div class="phone"><div class="screen" id="screen">%(blocks)s</div></div>
  </div>
  <div class="tabbar" id="tabs">%(tabs)s</div>
  <div class="zoom">缩放 <input type="range" id="zoom" min="20" max="80" value="%(zoom)d"> <span id="zv">%(zoom)d%%</span></div>
  <div class="hint">共 %(count)d 页 · 由 spec 自动生成</div>
<script>
  var pages = Array.prototype.slice.call(document.querySelectorAll('.page'));
  var tabs = Array.prototype.slice.call(document.querySelectorAll('.tab'));
  var cur = 0, scale = %(zoom)s / 100;
  function layout() {
    var p = pages[0];
    var w = parseFloat(p.style.width), h = parseFloat(p.style.height);
    pages.forEach(function (el) { el.style.transform = 'scale(' + scale + ')'; });
    document.getElementById('screen').style.width = (w * scale) + 'px';
    document.getElementById('screen').style.height = (h * scale) + 'px';
  }
  function go(i) {
    cur = Math.max(0, Math.min(pages.length - 1, i));
    pages.forEach(function (el, k) { el.className = 'page' + (k === cur ? ' on' : ''); });
    tabs.forEach(function (el, k) { el.className = 'tab' + (k === cur ? ' on' : ''); });
  }
  document.getElementById('zoom').addEventListener('input', function (e) {
    scale = e.target.value / 100;
    document.getElementById('zv').textContent = e.target.value + '%%';
    layout();
  });
  document.addEventListener('keydown', function (e) {
    if (e.key === 'ArrowRight') go(cur + 1);
    if (e.key === 'ArrowLeft') go(cur - 1);
  });
  layout(); go(0);
</script>
</body></html>""" % {
        "title": esc(args.title),
        "blocks": "".join(blocks),
        "tabs": "".join(tabs),
        "zoom": int(args.zoom * 100),
        "count": len(pages),
    }

    os.makedirs(os.path.dirname(os.path.abspath(args.out)) or ".", exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        f.write(html)
    print("原型已生成: %s  (%d 页, %.0f KB)" % (args.out, len(pages), os.path.getsize(args.out) / 1024))
    print("直接双击打开即可演示")


if __name__ == "__main__":
    main()
