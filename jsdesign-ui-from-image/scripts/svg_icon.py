#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""极简 SVG 图标渲染（供 render_preview 用）。
支持 <path d> / <circle> / <line> / <polyline> / <polygon> / <rect>，
路径指令支持 M L H V C S Q T A Z（大小写），曲线按 10-14 段采样。
不是完整 SVG 实现，只为把 24x24 线性图标画准。
"""
import math
import re

NUM = r"-?\d*\.?\d+(?:e-?\d+)?"
TOKEN = re.compile(r"[MmLlHhVvCcSsQqTtAaZz]|" + NUM)


def _arc_to_points(x0, y0, rx, ry, phi, large, sweep, x1, y1, steps=14):
    """SVG 椭圆弧 -> 折线点列（标准端点参数化）"""
    if rx == 0 or ry == 0:
        return [(x1, y1)]
    phi = math.radians(phi)
    cos_p, sin_p = math.cos(phi), math.sin(phi)
    dx2, dy2 = (x0 - x1) / 2.0, (y0 - y1) / 2.0
    x1p = cos_p * dx2 + sin_p * dy2
    y1p = -sin_p * dx2 + cos_p * dy2
    rx, ry = abs(rx), abs(ry)
    lam = (x1p ** 2) / (rx ** 2) + (y1p ** 2) / (ry ** 2)
    if lam > 1:
        rx *= math.sqrt(lam)
        ry *= math.sqrt(lam)
    num = rx * rx * ry * ry - rx * rx * y1p * y1p - ry * ry * x1p * x1p
    den = rx * rx * y1p * y1p + ry * ry * x1p * x1p
    coef = math.sqrt(max(0.0, num / den)) if den else 0.0
    if large == sweep:
        coef = -coef
    cxp = coef * rx * y1p / ry
    cyp = -coef * ry * x1p / rx
    cx = cos_p * cxp - sin_p * cyp + (x0 + x1) / 2.0
    cy = sin_p * cxp + cos_p * cyp + (y0 + y1) / 2.0
    def ang(ux, uy, vx, vy):
        d = (ux * vx + uy * vy) / (math.hypot(ux, uy) * math.hypot(vx, vy) or 1)
        a = math.acos(max(-1, min(1, d)))
        return -a if ux * vy - uy * vx < 0 else a
    th1 = ang(1, 0, (x1p - cxp) / rx, (y1p - cyp) / ry)
    dth = ang((x1p - cxp) / rx, (y1p - cyp) / ry,
              (-x1p - cxp) / rx, (-y1p - cyp) / ry)
    if not sweep and dth > 0:
        dth -= 2 * math.pi
    elif sweep and dth < 0:
        dth += 2 * math.pi
    pts = []
    for i in range(1, steps + 1):
        t = th1 + dth * i / steps
        px = cx + rx * math.cos(t) * cos_p - ry * math.sin(t) * sin_p
        py = cy + rx * math.cos(t) * sin_p + ry * math.sin(t) * cos_p
        pts.append((px, py))
    return pts


def parse_path(d):
    """返回 polylines: [[(x,y), ...], ...]"""
    toks = TOKEN.findall(d or "")
    out, cur = [], []
    i = 0
    cmd = None
    cx = cy = sx = sy = 0.0
    prev_ctrl = None
    prev_qctrl = None
    while i < len(toks):
        t = toks[i]
        if re.match(r"[A-Za-z]", t):
            cmd = t
            i += 1
            if cmd in "Zz":
                if cur:
                    cur.append((sx, sy))
                    out.append(cur)
                    cur = []
                cx, cy = sx, sy
            continue
        def f(k=1):
            nonlocal i
            vals = [float(toks[i + j]) for j in range(k)]
            i += k
            return vals
        rel = cmd.islower()
        C = cmd.upper()
        if C == "M":
            x, y = f(2)
            if rel:
                x, y = cx + x, cy + y
            if cur:
                out.append(cur)
            cur = [(x, y)]
            cx, cy, sx, sy = x, y, x, y
            cmd = "l" if rel else "L"
        elif C == "L":
            x, y = f(2)
            if rel:
                x, y = cx + x, cy + y
            cur.append((x, y))
            cx, cy = x, y
        elif C == "H":
            x, = f(1)
            if rel:
                x = cx + x
            cur.append((x, cy))
            cx = x
        elif C == "V":
            y, = f(1)
            if rel:
                y = cy + y
            cur.append((cx, y))
            cy = y
        elif C == "C":
            x1, y1, x2, y2, x, y = f(6)
            if rel:
                x1, y1 = cx + x1, cy + y1
                x2, y2 = cx + x2, cy + y2
                x, y = cx + x, cy + y
            p0 = (cx, cy)
            for s in range(1, 13):
                tt = s / 12.0
                mt = 1 - tt
                bx = mt**3*p0[0] + 3*mt*mt*tt*x1 + 3*mt*tt*tt*x2 + tt**3*x
                by = mt**3*p0[1] + 3*mt*mt*tt*y1 + 3*mt*tt*tt*y2 + tt**3*y
                cur.append((bx, by))
            prev_ctrl = (x2, y2)
            cx, cy = x, y
        elif C == "S":
            x2, y2, x, y = f(4)
            if rel:
                x2, y2 = cx + x2, cy + y2
                x, y = cx + x, cy + y
            if prev_ctrl:
                x1, y1 = 2 * cx - prev_ctrl[0], 2 * cy - prev_ctrl[1]
            else:
                x1, y1 = cx, cy
            p0 = (cx, cy)
            for s in range(1, 13):
                tt = s / 12.0
                mt = 1 - tt
                bx = mt**3*p0[0] + 3*mt*mt*tt*x1 + 3*mt*tt*tt*x2 + tt**3*x
                by = mt**3*p0[1] + 3*mt*mt*tt*y1 + 3*mt*tt*tt*y2 + tt**3*y
                cur.append((bx, by))
            prev_ctrl = (x2, y2)
            cx, cy = x, y
        elif C == "Q":
            x1, y1, x, y = f(4)
            if rel:
                x1, y1 = cx + x1, cy + y1
                x, y = cx + x, cy + y
            p0 = (cx, cy)
            for s in range(1, 11):
                tt = s / 10.0
                mt = 1 - tt
                cur.append((mt*mt*p0[0] + 2*mt*tt*x1 + tt*tt*x,
                            mt*mt*p0[1] + 2*mt*tt*y1 + tt*tt*y))
            prev_qctrl = (x1, y1)
            cx, cy = x, y
        elif C == "T":
            x, y = f(2)
            if rel:
                x, y = cx + x, cy + y
            if prev_qctrl:
                x1, y1 = 2 * cx - prev_qctrl[0], 2 * cy - prev_qctrl[1]
            else:
                x1, y1 = cx, cy
            p0 = (cx, cy)
            for s in range(1, 11):
                tt = s / 10.0
                mt = 1 - tt
                cur.append((mt*mt*p0[0] + 2*mt*tt*x1 + tt*tt*x,
                            mt*mt*p0[1] + 2*mt*tt*y1 + tt*tt*y))
            prev_qctrl = (x1, y1)
            cx, cy = x, y
        elif C == "A":
            rx, ry, rot, large, sweep, x, y = f(7)
            if rel:
                x, y = cx + x, cy + y
            cur.extend(_arc_to_points(cx, cy, rx, ry, rot, int(large), int(sweep), x, y))
            cx, cy = x, y
        else:
            i += 1
    if cur:
        out.append(cur)
    return out


def _poly_points(s):
    nums = [float(v) for v in re.findall(NUM, s or "")]
    return [(nums[k], nums[k + 1]) for k in range(0, len(nums) - 1, 2)]


def parse_svg(svg):
    """返回 (polylines, closed_flags, fill_polys)"""
    strokes, closed, fills = [], [], []
    for m in re.finditer(r"<(path|circle|line|polyline|polygon|rect)\b([^>]*?)/?>", svg):
        tag, attrs = m.group(1), m.group(2)

        def attr(name, default=None):
            mm = re.search(r'\b%s\s*=\s*"([^"]*)"' % name, attrs)
            return mm.group(1) if mm else default

        if tag == "path":
            d = attr("d", "")
            polys = parse_path(d)
            if re.search(r"[Zz]", d):
                for p in polys:
                    strokes.append(p)
                    closed.append(True)
            else:
                for p in polys:
                    strokes.append(p)
                    closed.append(False)
        elif tag == "circle":
            cx, cy, r = float(attr("cx", 0)), float(attr("cy", 0)), float(attr("r", 0))
            polys = parse_path("M %f %f A %f %f 0 1 0 %f %f A %f %f 0 1 0 %f %f"
                               % (cx + r, cy, r, r, cx - r, cy, r, r, cx + r, cy))
            strokes.extend(polys)
            closed.extend([True] * len(polys))
        elif tag == "line":
            p = _poly_points("%s %s %s %s" % (attr("x1", 0), attr("y1", 0),
                                              attr("x2", 0), attr("y2", 0)))
            strokes.append(p)
            closed.append(False)
        elif tag in ("polyline", "polygon"):
            p = _poly_points(attr("points", ""))
            strokes.append(p)
            closed.append(tag == "polygon")
        elif tag == "rect":
            x, y = float(attr("x", 0)), float(attr("y", 0))
            w, h = float(attr("width", 0)), float(attr("height", 0))
            strokes.append([(x, y), (x + w, y), (x + w, y + h), (x, y + h)])
            closed.append(True)
    return strokes, closed
