# -*- coding: ascii -*-
"""Compare a rendered preview against the reference image and suggest
deterministic parameter adjustments.

IMPORTANT: the score is a pixel statistic (grayscale MAE, exposure delta,
edge-energy delta). It is NOT a geometric accuracy or perceptual quality
metric. Never present it as "the reconstruction is N% accurate".
"""

import argparse
import json
import math
import os
import sys

try:
    from PIL import Image
except ImportError:
    sys.stderr.write("Pillow is required: pip install pillow\n")
    raise

try:
    import numpy as np
except ImportError:
    np = None

GRID = (128, 72)


def _grid(path):
    with Image.open(path) as im:
        g = im.convert("L").resize(GRID, Image.BILINEAR)
        return [float(v) / 255.0 for v in g.get_flattened_data()] if hasattr(
            g, "get_flattened_data") else [g.getpixel((x, y)) / 255.0
                                          for y in range(GRID[1]) for x in range(GRID[0])]


def _edge_energy(values):
    w = GRID[0]
    total, count = 0.0, 0
    for y in range(1, GRID[1] - 1):
        for x in range(1, w - 1):
            i = y * w + x
            gx = values[i + 1] - values[i - 1]
            gy = values[i + w] - values[i - w]
            total += math.sqrt(gx * gx + gy * gy)
            count += 1
    return total / max(1, count)


def compare(source, preview):
    a, b = _grid(source), _grid(preview)
    n = len(a)
    mae = sum(abs(a[i] - b[i]) for i in range(n)) / n
    mean_a = sum(a) / n
    mean_b = sum(b) / n
    std_a = math.sqrt(sum((v - mean_a) ** 2 for v in a) / n)
    std_b = math.sqrt(sum((v - mean_b) ** 2 for v in b) / n)
    edge_a, edge_b = _edge_energy(a), _edge_energy(b)
    dark_a = sum(1 for v in a if v < 0.25) / n
    dark_b = sum(1 for v in b if v < 0.25) / n
    luma_delta = mean_b - mean_a
    contrast_delta = std_b - std_a
    edge_delta = edge_b - edge_a
    dark_delta = dark_b - dark_a
    similarity = 1.0 - (0.55 * mae + 0.18 * abs(luma_delta) +
                        0.17 * abs(edge_delta) + 0.10 * abs(contrast_delta))
    similarity = max(0.0, min(1.0, similarity))
    return {
        "similarity": round(similarity, 5),
        "mae": round(mae, 5),
        "luma_delta": round(luma_delta, 5),
        "contrast_delta": round(contrast_delta, 5),
        "edge_delta": round(edge_delta, 5),
        "dark_ratio_delta": round(dark_delta, 5),
        "grid": list(GRID),
        "method": "grayscale 128x72 MAE + exposure + edge energy; pixel statistic only",
        "source": os.path.abspath(source),
        "preview": os.path.abspath(preview),
    }


def suggest_adjustments(metrics, scene, history):
    """Pure function. Returns (changes, notes, should_continue).

    Explicit rule table; no learned behavior, no hidden state.
    """
    notes, changes = [], {}
    luma = metrics["luma_delta"]
    dark = metrics["dark_ratio_delta"]
    energy_scale = 1.0
    if luma < -0.05:
        energy_scale = 1.15
        notes.append("preview darker than reference (luma_delta=%.4f); scale key light by 1.15" % luma)
    elif luma > 0.05:
        energy_scale = 0.90
        notes.append("preview brighter than reference (luma_delta=%.4f); scale key light by 0.90" % luma)

    fov_scale = 1.0
    if dark > 0.12:
        fov_scale = 1.05
        notes.append("preview has more dark area (dark_ratio_delta=%.4f); widen fov by 1.05" % dark)
    elif dark < -0.12:
        fov_scale = 0.95
        notes.append("preview has less dark area (dark_ratio_delta=%.4f); narrow fov by 0.95" % dark)

    if energy_scale != 1.0 and scene.get("lights"):
        changes["light_energy_scale"] = energy_scale
    if fov_scale != 1.0 and scene.get("camera"):
        changes["camera_fov_scale"] = fov_scale

    if len(history) >= 2:
        last = history[-1]["similarity"]
        prev = history[-2]["similarity"]
        if last - prev < 0.005:
            notes.append("similarity gain below 0.005 over two rounds; stop iterating")
            return changes, notes, False
    if not notes:
        notes.append("no rule triggered; keep current parameters")
    return changes, notes, bool(changes)


def apply_changes(scene, changes):
    """Apply suggested changes in place, clamped. Pure aside from mutation."""
    if "light_energy_scale" in changes and scene.get("lights"):
        k = changes["light_energy_scale"]
        for l in scene["lights"]:
            l["energy"] = max(1.0, min(100000.0, float(l["energy"]) * k))
    if "camera_fov_scale" in changes and scene.get("camera"):
        k = changes["camera_fov_scale"]
        c = scene["camera"]
        c["fov_deg"] = max(5.0, min(140.0, float(c["fov_deg"]) * k))
    return scene


def main():
    ap = argparse.ArgumentParser(description="Compare preview render with reference image")
    ap.add_argument("source")
    ap.add_argument("preview")
    ap.add_argument("--out")
    args = ap.parse_args()
    data = compare(args.source, args.preview)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
    print(json.dumps(data, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
