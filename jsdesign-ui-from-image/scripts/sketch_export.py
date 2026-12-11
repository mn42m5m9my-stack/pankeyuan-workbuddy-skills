#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""spec.json -> .sketch 文件（Sketch 格式，Figma / 即时设计都能直接导入）

    python sketch_export.py specs/01-首页.json -o out/首页.sketch
    python sketch_export.py specs/*.json -o out/all.sketch        # 多页装一个文件

为什么走 .sketch：Figma 和即时设计都原生支持导入 Sketch，不需要装插件、
不用起本地服务、也没有 API 能力差异。图层在导入后是真图层（文字可改、形状可上色）。

依赖：只用标准库 +（可选）Pillow 生成预览图。
"""
import argparse
import base64
import hashlib
import json
import math
import os
import sys
import uuid
import zipfile

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


# ---------------------------------------------------------------- 基础工具
def uid():
    return str(uuid.uuid4()).upper()


def clamp01(v):
    return max(0.0, min(1.0, v))


def parse_color(s):
    """'#RRGGBB' / '#RRGGBBAA' / 'rgba()' -> (r,g,b,a) 0..1"""
    s = (s or "#000000").strip()
    if s.startswith("rgba") or s.startswith("rgb"):
        nums = s[s.find("(") + 1:s.rfind(")")].split(",")
        vals = []
        for i, n in enumerate(nums[:4]):
            n = n.strip()
            if n.endswith("%"):
                vals.append(float(n[:-1]) / 100.0)
            else:
                vals.append(float(n))
        r, g, b = vals[0], vals[1], vals[2]
        a = vals[3] if len(vals) > 3 else 1.0
        return (r / 255.0, g / 255.0, b / 255.0, a)
    s = s.lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    if len(s) == 8:
        a = int(s[6:8], 16) / 255.0
    else:
        a = 1.0
    return (int(s[0:2], 16) / 255.0, int(s[2:4], 16) / 255.0,
            int(s[4:6], 16) / 255.0, a)


def color_obj(s):
    r, g, b, a = parse_color(s)
    return {"_class": "color", "alpha": round(a, 6),
            "red": round(r, 6), "green": round(g, 6), "blue": round(b, 6)}


def rect_obj(x, y, w, h):
    return {"_class": "rect", "constrainProportions": False,
            "height": float(round(h, 4)), "width": float(round(w, 4)),
            "x": float(round(x, 4)), "y": float(round(y, 4))}


def pt(x, y):
    return "{%s, %s}" % (round(float(x), 8), round(float(y), 8))


def export_options():
    return {"_class": "exportOptions", "exportFormats": [], "includedLayerIds": [],
            "layerOptions": 0, "shouldTrim": False}


def ctx_settings(opacity=1.0):
    return {"_class": "graphicsContextSettings", "blendMode": 0,
            "opacity": round(float(opacity), 4)}


def make_style(fills=None, borders=None, shadows=None, opacity=1.0):
    return {"_class": "style", "do_objectID": uid(),
            "startMarkerType": 0, "endMarkerType": 0,
            "miterLimit": 10, "windingRule": 0,
            "borders": borders or [], "fills": fills or [],
            "shadows": shadows or [], "innerShadows": [],
            "contextSettings": ctx_settings(opacity)}


def fill_solid(color):
    return {"_class": "fill", "isEnabled": True, "color": color_obj(color),
            "fillType": 0, "noiseIndex": 0, "noiseIntensity": 0,
            "patternFillType": 1, "patternTileScale": 1,
            "contextSettings": ctx_settings()}


def fill_gradient(stops, angle=180.0):
    """stops: [{at, color}]；angle 用 CSS 语义（180 = 从上到下）"""
    rad = math.radians(float(angle))
    dx, dy = math.sin(rad), -math.cos(rad)
    x0, y0 = 0.5 - dx * 0.5, 0.5 - dy * 0.5
    x1, y1 = 0.5 + dx * 0.5, 0.5 + dy * 0.5
    gstops = []
    for st in stops:
        gstops.append({"_class": "gradientStop",
                       "color": color_obj(st.get("color", "#000000")),
                       "position": round(clamp01(float(st.get("at", 0))), 6)})
    gstops.sort(key=lambda z: z["position"])
    return {"_class": "fill", "isEnabled": True, "color": color_obj("#FFFFFF"),
            "fillType": 1, "noiseIndex": 0, "noiseIntensity": 0,
            "patternFillType": 1, "patternTileScale": 1,
            "gradient": {"_class": "gradient", "elipseLength": 0,
                         "from": pt(x0, y0), "to": pt(x1, y1),
                         "gradientType": 0, "shouldSmoothenOpacity": False,
                         "stops": gstops},
            "contextSettings": ctx_settings()}


def fills_from(node):
    """spec 的 fill / color 字段 -> Sketch fills 数组"""
    f = node.get("fill")
    if isinstance(f, dict) and f.get("type") == "gradient":
        return [fill_gradient(f.get("stops") or [], f.get("angle", 180))]
    if isinstance(f, str):
        return [fill_solid(f)]
    if node.get("color"):
        return [fill_solid(node["color"])]
    return []


def shadow_obj(sh):
    return {"_class": "shadow", "isEnabled": True,
            "blurRadius": float(sh.get("blur", 8)),
            "color": color_obj(sh.get("color", "#00000026")),
            "contextSettings": ctx_settings(),
            "offsetX": float(sh.get("x", 0)),
            "offsetY": float(sh.get("y", 4)),
            "spread": float(sh.get("spread", 0))}


def border_obj(node):
    w = node.get("strokeWidth")
    color = node.get("stroke") or node.get("borderColor")
    if not w or not color:
        return []
    return [{"_class": "border", "isEnabled": True, "color": color_obj(color),
             "fillType": 0, "position": 1, "thickness": float(w),
             "contextSettings": ctx_settings()}]


def base_layer(cls, name, x, y, w, h, style=None, extra=None):
    layer = {
        "_class": cls,
        "do_objectID": uid(),
        "booleanOperation": -1,
        "exportOptions": export_options(),
        "frame": rect_obj(x, y, w, h),
        "isFixedToViewport": False,
        "isFlippedHorizontal": False,
        "isFlippedVertical": False,
        "isLocked": bool(extra.pop("locked", False)) if extra else False,
        "isVisible": True,
        "layerListExpandedType": 0,
        "name": name or cls,
        "nameIsFixed": False,
        "resizingConstraint": 63,
        "resizingType": 0,
        "rotation": 0,
        "shouldBreakMaskChain": False,
        "style": style or make_style(),
    }
    if extra:
        layer.update(extra)
    return layer


# ---------------------------------------------------------------- 形状
UNIT = 0.27614237490000004  # 正圆控制柄系数


def rect_points(radius):
    r = float(radius or 0)
    corners = [(0, 0), (1, 0), (1, 1), (0, 1)]
    pts = []
    for (px, py) in corners:
        pts.append({"_class": "curvePoint", "cornerRadius": r,
                    "curveFrom": pt(px, py), "curveMode": 1,
                    "curveTo": pt(px, py), "hasCurveFrom": False,
                    "hasCurveTo": False, "point": pt(px, py)})
    return pts


def oval_points():
    k = UNIT
    spec = [
        ((0.5, 1.0), (0.5 - k, 1.0), (0.5 + k, 1.0)),
        ((1.0, 0.5), (1.0, 0.5 - k), (1.0, 0.5 + k)),
        ((0.5, 0.0), (0.5 + k, 0.0), (0.5 - k, 0.0)),
        ((0.0, 0.5), (0.0, 0.5 + k), (0.0, 0.5 - k)),
    ]
    pts = []
    for (p, cf, ct) in spec:
        pts.append({"_class": "curvePoint", "cornerRadius": 0,
                    "curveFrom": pt(*cf), "curveMode": 2,
                    "curveTo": pt(*ct), "hasCurveFrom": True,
                    "hasCurveTo": True, "point": pt(*p)})
    return pts


def shape_child(cls, w, h, radius=0, points=None):
    lay = {
        "_class": cls,
        "do_objectID": uid(),
        "booleanOperation": -1,
        "exportOptions": export_options(),
        "frame": rect_obj(0, 0, w, h),
        "isFixedToViewport": False,
        "isFlippedHorizontal": False,
        "isFlippedVertical": False,
        "isLocked": False,
        "isVisible": True,
        "layerListExpandedType": 0,
        "name": uid(),
        "nameIsFixed": False,
        "resizingConstraint": 63,
        "resizingType": 0,
        "rotation": 0,
        "shouldBreakMaskChain": False,
        "style": make_style(),
        "edited": False,
        "isClosed": True,
        "pointRadiusBehaviour": 1,
        "points": points if points is not None else rect_points(radius),
    }
    if cls == "rectangle":
        lay["fixedRadius"] = float(radius or 0)
        lay["hasConvertedToNewRoundCorners"] = True
    return lay


def shape_group(name, x, y, w, h, fills, radius=0, kind="rectangle",
                shadows=None, opacity=1.0, borders=None):
    lay = base_layer("shapeGroup", name, x, y, w, h,
                     make_style(fills, borders, shadows, opacity),
                     {"clippingMaskMode": 0, "hasClippingMask": False,
                      "windingRule": 1})
    lay["layers"] = [shape_child("oval" if kind == "oval" else "rectangle",
                                 w, h, radius,
                                 oval_points() if kind == "oval" else None)]
    lay["layerListExpandedType"] = 1
    return lay


def shape_path(name, x, y, w, h, polylines, closed, stroke=None,
               stroke_width=2, fill=None):
    """把折线画成矢量路径（图标用）。points 用 0..1 相对坐标。"""
    layers = []
    for poly in polylines:
        if len(poly) < 2:
            continue
        pts = []
        for i, (px, py) in enumerate(poly):
            nx, ny = px / 24.0, py / 24.0
            pts.append({"_class": "curvePoint", "cornerRadius": 0,
                        "curveFrom": pt(nx, ny), "curveMode": 1,
                        "curveTo": pt(nx, ny), "hasCurveFrom": False,
                        "hasCurveTo": False, "point": pt(nx, ny)})
        child = shape_child("shapePath", w, h, 0, pts)
        child["isClosed"] = bool(closed)
        child["name"] = "Path"
        layers.append(child)
    style = make_style(
        [fill_solid(fill)] if fill else [],
        [{"_class": "border", "isEnabled": True, "color": color_obj(stroke or "#333333"),
          "fillType": 0, "position": 1, "thickness": float(stroke_width),
          "contextSettings": ctx_settings()}] if stroke else [])
    group = base_layer("group", name, x, y, w, h, style, {"hasClickThrough": False})
    group["layers"] = layers
    return group


# ---------------------------------------------------------------- 文字
FONT_TABLE = {
    "Microsoft YaHei": {400: "MicrosoftYaHei", 500: "MicrosoftYaHei",
                        600: "MicrosoftYaHei-Bold", 700: "MicrosoftYaHei-Bold",
                        800: "MicrosoftYaHei-Bold", 900: "MicrosoftYaHei-Bold"},
    "PingFang SC": {400: "PingFangSC-Regular", 500: "PingFangSC-Medium",
                    600: "PingFangSC-Semibold", 700: "PingFangSC-Semibold",
                    800: "PingFangSC-Semibold", 900: "PingFangSC-Semibold"},
    "Inter": {400: "Inter-Regular", 500: "Inter-Medium", 600: "Inter-SemiBold",
              700: "Inter-Bold", 800: "Inter-ExtraBold", 900: "Inter-Black"},
}

ALIGN = {"left": 0, "right": 1, "center": 2, "justified": 3}


def has_cjk(s):
    return any("\u4e00" <= ch <= "\u9fff" or "\u3000" <= ch <= "\u303f" for ch in s)


def font_name(family, weight):
    table = FONT_TABLE.get(family) or FONT_TABLE["Microsoft YaHei"]
    w = int(weight or 400)
    best = min(table.keys(), key=lambda k: abs(k - w))
    return table[best]


def text_layer(node, font_cjk, font_latin, ax=None, ay=None):
    text = str(node.get("text", ""))
    size = float(node.get("size", 28))
    weight = int(node.get("weight", 400))
    family = node.get("fontFamily") or (font_cjk if has_cjk(text) else font_latin)
    name = font_name(family, weight)
    color = node.get("color") or "#1A1A1A"
    # Sketch 的文字只支持纯色，渐变文字退化成中间色
    f = node.get("fill")
    if isinstance(f, dict) and f.get("type") == "gradient":
        stops = f.get("stops") or []
        if stops:
            color = stops[len(stops) // 2].get("color", color)

    align = ALIGN.get(str(node.get("align", "left")).lower(), 0)
    lh = node.get("lineHeight")
    lh_px = None
    if isinstance(lh, (int, float)) and lh:
        lh_px = size * lh if lh <= 3 else lh

    x = float(node.get("x", 0)) if ax is None else ax
    y = float(node.get("y", 0)) if ay is None else ay
    auto = str(node.get("autoResize", "HEIGHT")).upper()
    if auto == "WIDTH_AND_HEIGHT":
        behaviour = 0
    elif auto == "NONE":
        behaviour = 2
    else:
        behaviour = 1
    w = float(node.get("w") or max(10.0, len(text) * size * 0.9))
    h = float(node.get("h") or (lh_px or size * 1.4))

    para = {"_class": "paragraphStyle", "alignment": align}
    if lh_px:
        para["maximumLineHeight"] = round(lh_px, 2)
        para["minimumLineHeight"] = round(lh_px, 2)

    attr = {
        "MSAttributedStringFontAttribute": {"_class": "fontDescriptor",
                                            "attributes": {"name": name, "size": size}},
        "MSAttributedStringColorAttribute": color_obj(color),
        "MSAttributedStringTextTransformAttribute": 0,
        "textStyleVerticalAlignmentKey": 0,
        "underlineStyle": 0,
        "strikethroughStyle": 0,
        "paragraphStyle": para,
    }
    if isinstance(node.get("letterSpacing"), (int, float)) and node["letterSpacing"]:
        attr["kerning"] = float(node["letterSpacing"])
    if node.get("textDecoration"):
        if str(node["textDecoration"]).lower() == "underline":
            attr["underlineStyle"] = 1

    style = make_style()
    style["textStyle"] = {"_class": "textStyle", "verticalAlignment": 0,
                          "encodedAttributes": json.loads(json.dumps(attr))}

    lay = base_layer("text", node.get("name") or text[:12], x, y, w, h, style)
    lay.update({
        "layers": [],
        "attributedString": {"_class": "attributedString", "string": text,
                             "attributes": [{"_class": "stringAttribute",
                                             "location": 0, "length": len(text),
                                             "attributes": attr}]},
        "automaticallyDrawOnUnderlyingPath": False,
        "dontSynchroniseWithSymbol": False,
        "lineSpacingBehaviour": 2,
        "glyphBounds": "{0, 0}, {0, 0}",
        "textBehaviour": behaviour,
        "userInfo": {},
        "resizingConstraint": 47 if behaviour == 2 else 63,
    })
    return lay


# ---------------------------------------------------------------- 图片
def bitmap_layer(node, ref, ax=None, ay=None):
    lay = base_layer("bitmap", node.get("name") or "图片",
                     float(node.get("x", 0)) if ax is None else ax,
                     float(node.get("y", 0)) if ay is None else ay,
                     float(node.get("w", 0)), float(node.get("h", 0)),
                     make_style())
    lay.update({
        "fillReplacesImage": False,
        "hasClippingMask": False,
        "intendedDPI": 72,
        "image": {"_class": "MSJSONFileReference",
                  "_ref_class": "MSImageData", "_ref": ref},
    })
    return lay


# ---------------------------------------------------------------- 组装
def load_icon_table(skill_dir):
    """从 plugin/code.js 里读 ICONS，保证和插件用同一份图标"""
    import re
    path = os.path.join(skill_dir, "plugin", "code.js")
    table = {}
    try:
        src = open(path, encoding="utf-8").read()
        i = src.find("var ICONS")
        j = src.find("\n};", i)
        for m in re.finditer(r"([A-Za-z][A-Za-z0-9_]*)\s*:\s*'([^']*)'", src[i:j]):
            table[m.group(1)] = m.group(2)
    except Exception:
        pass
    return table


class Builder:
    def __init__(self, spec_dir, font_cjk, font_latin, skill_dir):
        self.spec_dir = spec_dir
        self.font_cjk = font_cjk
        self.font_latin = font_latin
        self.icons = load_icon_table(skill_dir)
        self.images = {}      # ref -> bytes
        self.warnings = []

    # ---- 图片入库，返回 _ref ----
    def add_image(self, node):
        raw = None
        if node.get("imgData"):
            s = str(node["imgData"])
            s = s.split(",", 1)[1] if s.startswith("data:") and "," in s else s
            try:
                raw = base64.b64decode(s)
            except Exception as e:
                self.warnings.append("图片解码失败 %s: %s" % (node.get("name"), e))
        if raw is None and node.get("src"):
            p = node["src"]
            if not os.path.isabs(p):
                p = os.path.join(self.spec_dir, p)
            try:
                raw = open(p, "rb").read()
            except Exception as e:
                self.warnings.append("图片读不到 %s: %s" % (p, e))
        if not raw:
            return None
        h = hashlib.sha1(raw).hexdigest()
        ref = "images/%s.png" % h
        self.images[ref] = raw
        return ref

    # ---- 递归转图层 ----
    def layers(self, nodes, ox=0.0, oy=0.0):
        out = []
        for n in nodes or []:
            lay = self.one(n, ox, oy)
            if lay:
                out.append(lay)
        return out

    def one(self, n, ox, oy):
        t = str(n.get("type", "")).lower()
        x = ox + float(n.get("x", 0) or 0)
        y = oy + float(n.get("y", 0) or 0)
        w = float(n.get("w", 0) or 0)
        h = float(n.get("h", 0) or 0)
        name = n.get("name") or t
        opacity = float(n.get("opacity", 1) or 1)

        if t in ("rect", "rectangle"):
            radius = n.get("radius", 0)
            if isinstance(radius, str):
                radius = min(w, h) / 2.0 if radius == "full" else 0
            elif isinstance(radius, dict):
                radius = max([v for v in radius.values() if isinstance(v, (int, float))] or [0])
            radius = float(radius or 0)
            shad = [shadow_obj(n["shadow"])] if n.get("shadow") else None
            kids = self.layers(n.get("children"), x, y)
            if kids:
                # 有子层：group 当作卡片容器，子层坐标相对 group 原点
                grp = base_layer("group", name, x, y, w, h, make_style(),
                                 {"hasClickThrough": False})
                bg = shape_group(name + " 底", 0, 0, w, h, fills_from(n),
                                 radius=radius, shadows=shad, opacity=opacity,
                                 borders=border_obj(n))
                for k in kids:
                    shift_layer(k, -x, -y)
                grp["layers"] = [bg] + kids
                return grp
            return shape_group(name, x, y, w, h, fills_from(n), radius=radius,
                               shadows=shad, opacity=opacity, borders=border_obj(n))

        if t in ("ellipse", "circle"):
            shad = [shadow_obj(n["shadow"])] if n.get("shadow") else None
            kids = self.layers(n.get("children"), x, y)
            if kids:
                grp = base_layer("group", name, x, y, w, h, make_style(),
                                 {"hasClickThrough": False})
                bg = shape_group(name + " 底", 0, 0, w, h, fills_from(n),
                                 kind="oval", shadows=shad, opacity=opacity)
                for k in kids:
                    shift_layer(k, -x, -y)
                grp["layers"] = [bg] + kids
                return grp
            return shape_group(name, x, y, w, h, fills_from(n), kind="oval",
                               shadows=shad, opacity=opacity)

        if t == "text":
            return text_layer(n, self.font_cjk, self.font_latin, x, y)

        if t == "image":
            ref = self.add_image(n)
            if not ref:
                # 图丢了也要留住占位，保持版式，设计师拖图进来即可
                ph = shape_group(name, x, y, w, h, [fill_solid("#E8E4DC")],
                                 radius=float(n.get("radius") or 0))
                ph["name"] = name
                return ph
            lay = bitmap_layer(n, ref, x, y)
            if opacity != 1:
                lay["style"]["contextSettings"]["opacity"] = opacity
            if n.get("radius"):
                r = n["radius"]
                r = min(w, h) / 2.0 if r == "full" else float(r)
                lay["fixedRadius"] = r
                lay["hasConvertedToNewRoundCorners"] = True
            return lay

        if t == "icon":
            svg = self.icons.get(str(n.get("icon", "")))
            if not svg:
                self.warnings.append("图标不存在：%s" % n.get("icon"))
                return None
            try:
                import svg_icon
                polys, closed = svg_icon.parse_svg(svg)
            except Exception as e:
                self.warnings.append("图标解析失败 %s: %s" % (n.get("icon"), e))
                return None
            scale = min(w, h) / 24.0 if min(w, h) else 1
            sw = float(n.get("strokeWidth", 2)) or 2
            return shape_path(name, x, y, w, h, polys, False,
                              stroke=n.get("color", "#333333"),
                              stroke_width=sw * scale)

        if t == "line":
            return shape_group(name, x, y, w or 1, h or 1, fills_from(n))

        if t in ("frame", "group"):
            grp = base_layer("group", name, x, y, w, h,
                             make_style(fills_from(n)), {"hasClickThrough": False})
            grp["layers"] = self.layers(n.get("children"), x, y)
            return grp

        self.warnings.append("未知类型 %s（%s）已跳过" % (t, name))
        return None


def build_artboard(spec, builder, index):
    page = spec.get("page") or spec
    w = float(page.get("w") or (spec.get("meta", {}).get("canvas") or {}).get("w") or 750)
    h = float(page.get("h") or (spec.get("meta", {}).get("canvas") or {}).get("h") or 1624)
    bg = page.get("background") or "#FFFFFF"
    ab = base_layer("artboard", page.get("name") or ("页面%d" % index), 0, 0, w, h,
                    make_style(), {"hasClickThrough": False})
    ab.update({
        "backgroundColor": color_obj(bg),
        "hasBackgroundColor": True,
        "includeBackgroundColorInExport": True,
        "includeInCloudUpload": True,
        "isFlowHome": False,
        "resizesContent": False,
        "horizontalRulerData": {"_class": "rulerData", "base": 0, "guides": []},
        "verticalRulerData": {"_class": "rulerData", "base": 0, "guides": []},
        "shouldBreakMaskChain": True,
        "layerListExpandedType": 2,
    })
    ab["layers"] = builder.layers(page.get("children"))
    return ab


def make_page(name, artboards):
    p = base_layer("page", name, 0, 0, 100, 100, make_style(), {"hasClickThrough": False})
    p["layers"] = artboards
    p["layerListExpandedType"] = 2
    return p


META_BASE = {
    "commit": "0000000000000000000000000000000000000000",
    "version": 134,
    "fonts": [],
    "compatibilityVersion": 99,
    "app": "com.bohemiancoding.sketch3",
    "autosaved": 0,
    "variant": "NONAPPSTORE",
    "created": {"commit": "0000000000000000000000000000000000000000",
                "appVersion": "70.3", "build": 90000,
                "app": "com.bohemiancoding.sketch3",
                "compatibilityVersion": 99, "version": 134, "variant": "NONAPPSTORE"},
    "saveHistory": ["NONAPPSTORE.90000"],
    "appVersion": "70.3",
    "build": 90000,
}


def export(specs, out_path, font_cjk="Microsoft YaHei", font_latin="Inter",
           preview=None, skill_dir=None):
    skill_dir = skill_dir or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    pages, metas, images, warns = [], {}, {}, []

    for i, spec_path in enumerate(specs, 1):
        spec = json.load(open(spec_path, encoding="utf-8"))
        builder = Builder(os.path.dirname(os.path.abspath(spec_path)),
                          font_cjk, font_latin, skill_dir)
        ab = build_artboard(spec, builder, i)
        page = make_page((spec.get("page") or {}).get("name") or os.path.basename(spec_path),
                         [ab])
        pages.append(page)
        images.update(builder.images)
        warns.extend(builder.warnings)
        metas[page["do_objectID"]] = {
            "name": page["name"],
            "artboards": {ab["do_objectID"]: {"name": ab["name"]}},
        }

    document = {
        "_class": "document",
        "do_objectID": uid(),
        "assets": {"_class": "assetCollection", "colors": [], "gradients": [],
                   "imageCollection": {"_class": "imageCollection", "images": {}},
                   "images": []},
        "colorSpace": 0,
        "currentPageIndex": 0,
        "foreignLayerStyles": [], "foreignSymbols": [], "foreignTextStyles": [],
        "layerStyles": {"_class": "sharedStyleContainer", "objects": []},
        "layerSymbols": {"_class": "symbolContainer", "objects": []},
        "layerTextStyles": {"_class": "sharedTextStyleContainer", "objects": []},
        "sharedSwatches": {"_class": "swatchContainer", "objects": []},
        "pages": [{"_class": "MSJSONFileReference", "_ref_class": "MSImmutablePage",
                   "_ref": "pages/" + p["do_objectID"]} for p in pages],
    }

    meta = dict(META_BASE)
    meta["pagesAndArtboards"] = metas
    user = {"document": {"pageListHeight": 200}}
    for p in pages:
        user[p["do_objectID"]] = {"scrollOrigin": "{0, 0}", "zoomValue": 1}

    os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".", exist_ok=True)
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("document.json", json.dumps(document, ensure_ascii=False))
        z.writestr("meta.json", json.dumps(meta, ensure_ascii=False))
        z.writestr("user.json", json.dumps(user, ensure_ascii=False))
        for p in pages:
            z.writestr("pages/%s.json" % p["do_objectID"],
                       json.dumps(p, ensure_ascii=False))
        for ref, raw in images.items():
            z.writestr(ref, raw)
        if preview and os.path.exists(preview):
            z.write(preview, "previews/preview.png")

    return {"pages": len(pages),
            "layers": sum(layer_count(a) for p in pages for a in p["layers"]),
            "images": len(images), "warnings": warns}


def layer_count(lay):
    return 1 + sum(layer_count(c) for c in lay.get("layers") or [])


def shift_layer(lay, dx, dy):
    """只平移这一层自己的 frame。
    Sketch 里子层坐标已经相对父级，递归平移会把孙层算错两次。"""
    f = lay.get("frame") or {}
    if isinstance(f.get("x"), (int, float)):
        f["x"] = float(round(f["x"] + dx, 4))
        f["y"] = float(round(f["y"] + dy, 4))


def main():
    ap = argparse.ArgumentParser(description="spec.json -> .sketch")
    ap.add_argument("specs", nargs="+", help="一个或多个 spec.json（每个一页）")
    ap.add_argument("-o", "--out", required=True, help="输出 .sketch 路径")
    ap.add_argument("--font-cjk", default="Microsoft YaHei")
    ap.add_argument("--font-latin", default="Inter")
    ap.add_argument("--preview", default=None, help="缩略图 PNG，放进 previews/")
    ap.add_argument("--skill-dir", default=None)
    args = ap.parse_args()

    info = export(args.specs, args.out, args.font_cjk, args.font_latin,
                  args.preview, args.skill_dir)
    print("已生成: %s" % args.out)
    print("  %d 页 / %d 图层 / %d 张图片 / %.1f KB"
          % (info["pages"], info["layers"], info["images"],
             os.path.getsize(args.out) / 1024.0))
    for w in info["warnings"][:10]:
        print("  ! " + w)
    if len(info["warnings"]) > 10:
        print("  ! 还有 %d 条提醒" % (len(info["warnings"]) - 10))


if __name__ == "__main__":
    main()
