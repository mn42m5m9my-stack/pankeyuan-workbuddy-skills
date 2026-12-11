# -*- coding: ascii -*-
"""Objective pixel measurements from the reference image.

These numbers do NOT reconstruct geometry. They only anchor the visual
analysis with measurable facts (palette, exposure, coarse light direction,
horizon band). Every heuristic output carries a confidence value.

Requires Pillow. numpy is optional and only used for the palette.
"""

import argparse
import json
import math
import os
import sys

from scene_lib import rgb_to_hex, write_json

try:
    from PIL import Image, ImageStat
except ImportError:
    sys.stderr.write("Pillow is required: pip install pillow\n")
    raise

try:
    import numpy as np
except ImportError:
    np = None


def _luma_grid(img, cols=12, rows=8):
    small = img.convert("L").resize((cols, rows), Image.BILINEAR)
    getpixel = small.getpixel
    return [[getpixel((c, r)) for c in range(cols)] for r in range(rows)]


def _palette(img, count=6):
    q = img.convert("RGB").resize((160, 160), Image.BILINEAR).quantize(colors=count, method=2)
    pal = q.getpalette()
    counts = sorted(q.getcolors() or [], reverse=True)
    total = sum(c for c, _ in counts) or 1
    out = []
    for c, idx in counts[:count]:
        r, g, b = pal[idx * 3:idx * 3 + 3]
        out.append({"hex": rgb_to_hex((r / 255.0, g / 255.0, b / 255.0)),
                    "share": round(c / total, 3)})
    return out


def _light_hint(grid):
    """Coarse direction from the luminance gradient. Low confidence by design."""
    rows = len(grid)
    cols = len(grid[0])
    total = sum(sum(r) for r in grid) or 1
    left = sum(grid[r][c] for r in range(rows) for c in range(cols // 2))
    right = sum(grid[r][c] for r in range(rows) for c in range(cols // 2, cols))
    top = sum(grid[r][c] for r in range(rows // 2) for c in range(cols))
    bottom = sum(grid[r][c] for r in range(rows // 2, rows) for c in range(cols))
    dx = (left - right) / total
    dy = (bottom - top) / total
    mag = math.sqrt(dx * dx + dy * dy)
    if mag < 1e-6:
        return {"direction": [0.0, 1.0, 0.0], "confidence": 0.0,
                "method": "luminance gradient (flat, no reliable direction)"}
    return {
        "direction": [round(dx / mag, 3), round(max(0.2, dy / mag + 0.6), 3), 0.0],
        "confidence": round(min(0.45, mag * 6.0), 3),
        "method": "12x8 luminance gradient, coarse hint only",
    }


def _horizon_hint(img):
    """Row with the strongest horizontal edge energy, normalized to 0..1."""
    g = img.convert("L").resize((64, 64), Image.BILINEAR)
    px = g.load()
    best_row, best_energy = -1, -1.0
    for y in range(1, 63):
        energy = sum(abs(px[x, y] - px[x, y - 1]) for x in range(64))
        if energy > best_energy:
            best_energy, best_row = energy, y
    return {"normalized_y": round(best_row / 63.0, 3),
            "confidence": 0.2,
            "method": "strongest horizontal edge row, heuristic only"}


def probe(path):
    with Image.open(path) as im:
        img = im.convert("RGB")
    w, h = img.size
    stat = ImageStat.Stat(img.convert("L"))
    grid = _luma_grid(img)
    return {
        "width": w,
        "height": h,
        "aspect": round(w / float(max(1, h)), 4),
        "mean_luma": round(stat.mean[0] / 255.0, 4),
        "luma_stddev": round(stat.stddev[0] / 255.0, 4),
        "palette": _palette(img),
        "luma_grid": [[int(v) for v in row] for row in grid],
        "light_hint": _light_hint(grid),
        "horizon_hint": _horizon_hint(img),
        "confidence": 0.0,
        "method": "objective pixel measurement; geometry is NOT inferred here",
    }


def main():
    ap = argparse.ArgumentParser(description="Measure objective pixel facts from a reference image")
    ap.add_argument("image")
    ap.add_argument("--out", help="write photo probe JSON here")
    ap.add_argument("--merge", help="merge the photo block into an existing scene.json (in place)")
    args = ap.parse_args()

    data = probe(args.image)
    if args.merge:
        with open(args.merge, "r", encoding="utf-8") as fh:
            scene = json.load(fh)
        scene["photo"] = data
        write_json(args.merge, scene)
        print("merged photo probe into %s" % args.merge)
    if args.out:
        write_json(args.out, data)
        print("wrote %s" % args.out)
    if not args.out and not args.merge:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
