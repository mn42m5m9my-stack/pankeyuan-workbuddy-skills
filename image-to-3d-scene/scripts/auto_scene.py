# -*- coding: utf-8 -*-
"""Fully automatic image -> scene.json.

No human-written JSON, no external AI service. Pipeline:
  quantize colors -> 8-connected components -> filter by area
  -> classify (floor / wall / column / block / round) by position and aspect
  -> infer depth from vertical position (perspective prior)
  -> infer meters from a single anchor width
  -> emit a complete i3d-scene/1.0 document.

The output is a layout reconstruction: geometry and placement are measured
from pixels, semantic names are rule-based. Every object carries a
confidence value. Semantic names may be refined later without touching
geometry.
"""

import argparse
import json
import math
import os
import sys
from collections import deque

try:
    from PIL import Image, ImageFilter
except ImportError:
    sys.stderr.write("Pillow is required: pip install pillow\n")
    raise

from scene_lib import clamp, rgb_to_hex, selftest, write_json

ANALYSIS_WIDTH = 200
MIN_AREA_RATIO = 0.012
MAX_REGIONS = 24


def _quantize(img, colors):
    q = img.convert("RGB").quantize(colors=colors, method=2)
    pal = q.getpalette() or []
    return q, pal


def _components(q, color_index, width, height):
    """8-connected components for one palette index. Returns list of dicts."""
    px = q.load()
    seen = bytearray(width * height)
    out = []
    for y in range(height):
        for x in range(width):
            idx = y * width + x
            if seen[idx] or px[x, y] != color_index:
                continue
            queue = deque([(x, y)])
            seen[idx] = 1
            minx = maxx = x
            miny = maxy = y
            count = 0
            while queue:
                cx, cy = queue.popleft()
                count += 1
                if cx < minx:
                    minx = cx
                if cx > maxx:
                    maxx = cx
                if cy < miny:
                    miny = cy
                if cy > maxy:
                    maxy = cy
                for dx in (-1, 0, 1):
                    for dy in (-1, 0, 1):
                        if dx == 0 and dy == 0:
                            continue
                        nx, ny = cx + dx, cy + dy
                        if nx < 0 or ny < 0 or nx >= width or ny >= height:
                            continue
                        nidx = ny * width + nx
                        if not seen[nidx] and px[nx, ny] == color_index:
                            seen[nidx] = 1
                            queue.append((nx, ny))
            out.append({"pixels": count, "x1": minx, "y1": miny,
                        "x2": maxx, "y2": maxy})
    return out


def _classify(region, width, height):
    bw = (region["x2"] - region["x1"] + 1) / float(width)
    bh = (region["y2"] - region["y1"] + 1) / float(height)
    cx = (region["x1"] + region["x2"] + 1) / 2.0 / width
    cy = (region["y1"] + region["y2"] + 1) / 2.0 / height
    bottom = (region["y2"] + 1) / float(height)
    area_ratio = region["pixels"] / float(width * height)
    fill = region["pixels"] / float((region["x2"] - region["x1"] + 1) *
                                    (region["y2"] - region["y1"] + 1))
    aspect = (bw * width) / max(1.0, bh * height)

    if bottom > 0.88 and bw > 0.55:
        kind = "floor"
    elif bh > 0.35 and bw > 0.35 and cy < 0.6:
        kind = "wall"
    elif bh > 0.45 and aspect < 0.55:
        kind = "column"
    elif 0.72 <= aspect <= 1.4 and fill > 0.55 and area_ratio < 0.08:
        kind = "round"
    elif bh > 0.06 or bw > 0.06:
        kind = "block"
    else:
        kind = "detail"
    return {"kind": kind, "bw": bw, "bh": bh, "cx": cx, "cy": cy,
            "bottom": bottom, "area_ratio": area_ratio, "fill": fill,
            "aspect": aspect}


NAME_BY_KIND = {
    "floor": "地面",
    "wall": "背景墙",
    "column": "立柱",
    "round": "圆形件",
    "block": "体块",
    "detail": "细节件",
}


def build_scene(image_path, colors=10, anchor_width=6.0, min_area=MIN_AREA_RATIO,
                add_floor=True, max_regions=MAX_REGIONS):
    with Image.open(image_path) as im:
        src = im.convert("RGB")
        ow, oh = src.size
        scale = ANALYSIS_WIDTH / float(ow)
        w = ANALYSIS_WIDTH
        h = max(8, int(round(oh * scale)))
        small = src.resize((w, h), Image.BILINEAR).filter(ImageFilter.MedianFilter(3))

    q, pal = _quantize(small, colors)
    regions = []
    for color_index in range(colors):
        for comp in _components(q, color_index, w, h):
            comp["color_index"] = color_index
            regions.append(comp)
    regions.sort(key=lambda r: r["pixels"], reverse=True)
    regions = [r for r in regions
               if r["pixels"] / float(w * h) >= min_area][:max_regions]

    materials = []
    objects = []
    floor_seen = False
    used_names = {}
    for i, region in enumerate(regions):
        info = _classify(region, w, h)
        if info["kind"] == "detail":
            continue
        if info["kind"] == "floor":
            floor_seen = True
            continue
        ci = region["color_index"]
        r, g, b = pal[ci * 3:ci * 3 + 3] if len(pal) >= ci * 3 + 3 else (180, 180, 180)
        hex_color = rgb_to_hex((r / 255.0, g / 255.0, b / 255.0))
        mat_id = "mat_%02d" % i
        materials.append({
            "id": mat_id,
            "name": "%s材质" % NAME_BY_KIND.get(info["kind"], "物体"),
            "base_color": hex_color,
            "metallic": 0.0,
            "roughness": round(clamp(0.85 - info["fill"] * 0.25, 0.35, 0.95), 3),
            "emissive": "#000000",
            "alpha": 1.0,
        })

        # Meters: width from anchor, height from pixel aspect, depth heuristic.
        width_m = info["bw"] * anchor_width
        height_m = info["bh"] * (oh / float(ow)) * anchor_width
        depth_m = clamp(width_m * 0.6, 0.05, 3.0)
        if info["kind"] in ("wall", "column"):
            depth_m = clamp(width_m * 0.12, 0.06, 0.6)
            height_m = max(height_m, info["bh"] * (oh / float(ow)) * anchor_width)

        if info["kind"] == "column":
            primitive = "cylinder"
            size = [width_m, height_m, width_m]
        elif info["kind"] == "round":
            primitive = "sphere"
            size = [width_m, min(height_m, width_m), width_m]
        elif info["kind"] == "wall":
            primitive = "box"
            size = [width_m, height_m, depth_m]
        else:
            primitive = "box"
            size = [width_m, height_m, depth_m]

        depth_norm = clamp(1.0 - info["bottom"], 0.0, 1.0)
        position = [
            round((info["cx"] - 0.5) * anchor_width, 4),
            round(height_m / 2.0, 4),
            round(-anchor_width * 0.35 + depth_norm * anchor_width * 0.6, 4),
        ]
        base_name = NAME_BY_KIND.get(info["kind"], "物体")
        used_names[base_name] = used_names.get(base_name, 0) + 1
        name = base_name if used_names[base_name] == 1 else "%s_%d" % (base_name, used_names[base_name])

        confidence = round(clamp(0.30 + info["area_ratio"] * 3.0 + info["fill"] * 0.15,
                                 0.20, 0.88), 3)
        objects.append({
            "id": "auto_%02d" % len(objects),
            "name": name,
            "parent": None,
            "primitive": primitive,
            "size": [round(max(0.01, v), 4) for v in size],
            "position": position,
            "rotation_deg": [0, 0, 0],
            "scale": [1, 1, 1],
            "material": mat_id,
            "segments": 24 if primitive in ("cylinder", "sphere") else 16,
            "screen_box": [round(region["x1"] / float(w), 4),
                           round(region["y1"] / float(h), 4),
                           round((region["x2"] + 1) / float(w), 4),
                           round((region["y2"] + 1) / float(h), 4)],
            "depth": round(depth_norm, 4),
            "confidence": confidence,
        })

    if not materials:
        materials.append({"id": "mat_default", "name": "默认材质",
                          "base_color": "#cccccc", "metallic": 0.0,
                          "roughness": 0.7, "emissive": "#000000", "alpha": 1.0})

    # Lighting from the measured luminance gradient.
    light_dir = [0.4, 0.8, 0.2]
    try:
        grid = small.convert("L").resize((12, 8), Image.BILINEAR)
        gx = gy = 0.0
        for yy in range(8):
            for xx in range(12):
                v = grid.getpixel((xx, yy)) / 255.0
                gx += (xx / 11.0 - 0.5) * v
                gy += (0.5 - yy / 7.0) * v
        norm = math.sqrt(gx * gx + gy * gy) or 1.0
        light_dir = [round(gx / norm, 3), round(max(0.35, gy / norm), 3), 0.25]
    except Exception:
        pass

    fov = 45.0
    aspect = ow / float(oh)
    max_x = max([abs(o["position"][0]) + o["size"][0] * 0.5 for o in objects]
                or [anchor_width * 0.5])
    max_y = max([o["position"][1] + o["size"][1] * 0.5 for o in objects]
                or [anchor_width * 0.5])
    fov_v = math.radians(fov)
    fov_h = 2.0 * math.atan(math.tan(fov_v / 2.0) * aspect)
    cam_z = max(max_x / math.tan(fov_h / 2.0), max_y / math.tan(fov_v / 2.0)) * 1.35
    cam_z = max(cam_z, anchor_width * 0.8)
    scene = {
        "schema": "i3d-scene/1.0",
        "meta": {
            "name": os.path.splitext(os.path.basename(image_path))[0] + " 自动重建",
            "source_image": image_path,
            "unit": "m",
            "notes": ("由 auto_scene.py 自动生成：颜色量化 + 连通域 + 透视先验。"
                      "尺寸锚点 = %.1f m 场景宽度，所有尺寸为估计值；"
                      "语义命名为规则生成，几何与位置由像素测量得出。") % anchor_width,
        },
        "photo": {
            "width": ow, "height": oh, "aspect": round(ow / float(oh), 4),
            "regions_used": len(objects), "regions_total": len(regions),
            "floor_detected": floor_seen,
            "confidence": 0.0,
            "method": "quantize -> 8-connected components -> perspective prior",
        },
        "camera": {
            "position": [0.0, round(anchor_width * 0.27, 3), round(cam_z, 3)],
            "target": [0.0, round(anchor_width * 0.20, 3), 0.0],
            "fov_deg": fov,
            "up": [0.0, 1.0, 0.0],
        },
        "environment": {
            "background": "#20242c",
            "ambient": 0.38,
            "floor": {"enabled": bool(add_floor), "color": "#8f8f8b", "roughness": 0.88},
        },
        "materials": materials,
        "objects": objects,
        "lights": [
            {"id": "key", "name": "主光", "type": "area",
             "position": [round(light_dir[0] * anchor_width, 2),
                          round(anchor_width * 0.9, 2),
                          round(cam_z * 0.5, 2)],
             "target": [0, anchor_width * 0.2, 0],
             "color": "#fff4e6", "energy": 900, "size": [3, 3]},
            {"id": "fill", "name": "补光", "type": "point",
             "position": [round(-light_dir[0] * anchor_width, 2),
                          round(anchor_width * 0.55, 2),
                          round(cam_z * 0.35, 2)],
             "target": [0, anchor_width * 0.2, 0],
             "color": "#dce8ff", "energy": 380, "size": [1, 1]},
        ],
    }
    return scene


def main():
    ap = argparse.ArgumentParser(description="Auto-generate scene.json from one image")
    ap.add_argument("image", nargs="?")
    ap.add_argument("--out", default="scene.auto.json")
    ap.add_argument("--colors", type=int, default=10)
    ap.add_argument("--anchor-width", type=float, default=6.0,
                    help="assumed scene width in meters (scale anchor)")
    ap.add_argument("--min-area", type=float, default=MIN_AREA_RATIO)
    ap.add_argument("--no-floor", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()

    if args.selftest:
        fails = selftest()
        print("selftest: %d failed" % len(fails))
        for f in fails:
            print("  FAIL " + f)
        return 1 if fails else 0

    if not args.image:
        ap.error("image is required (or use --selftest)")
    scene = build_scene(args.image, args.colors, args.anchor_width,
                        args.min_area, not args.no_floor)
    write_json(args.out, scene)
    print("wrote %s" % args.out)
    print("regions: %d used, floor %s" %
          (len(scene["objects"]), "detected" if scene["photo"]["floor_detected"] else "not detected"))
    for o in scene["objects"]:
        print("  %-10s %-8s size=%s pos=%s conf=%s" %
              (o["name"], o["primitive"], o["size"], o["position"], o["confidence"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
