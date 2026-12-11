# -*- coding: utf-8 -*-
"""2.5D relief: turn one image into a textured depth plate.

Instead of guessing primitives, keep the original image as the color map and
build a real displacement map from the segmented layout:
  - large background regions sit far (low)
  - small foreground regions sit near (high)
  - a heavy blur turns the block steps into a continuous surface

Output: color.png, depth.png, relief_config.json. The Blender builder turns
that into a subdivided plane with a Displace modifier and the image material.

This is a 2.5D reconstruction. The front view matches the reference; the side
view is a shell, not a full volume. Use glb assets when real volume is needed.
"""

import argparse
import json
import os
import sys

from PIL import Image, ImageFilter

from auto_scene import build_scene


def make_relief(image_path, out_dir, colors=20, min_area=0.0015,
                anchor_width=3.2, scale=0.5, blur=10.0, relief_depth=0.6):
    if not os.path.isdir(out_dir):
        os.makedirs(out_dir)
    with Image.open(image_path) as im:
        src = im.convert("RGB")
        ow, oh = src.size

    scene = build_scene(image_path, colors, anchor_width, min_area)
    objects = sorted(scene["objects"], key=lambda o: -o.get("depth", 0.5))

    dw = max(64, int(round(ow * scale)))
    dh = max(64, int(round(oh * scale)))
    depth = Image.new("L", (dw, dh), 140)
    px = depth.load()
    for o in objects:
        box = o.get("screen_box")
        if not box:
            continue
        x1 = int(box[0] * dw)
        y1 = int(box[1] * dh)
        x2 = int(box[2] * dw)
        y2 = int(box[3] * dh)
        if x2 <= x1 or y2 <= y1:
            continue
        # depth 0 = near, 1 = far; brighter means closer to the viewer
        value = int(round(255 * (1.0 - float(o.get("depth", 0.5)))))
        for y in range(max(0, y1), min(dh, y2)):
            for x in range(max(0, x1), min(dw, x2)):
                px[x, y] = value
    depth = depth.filter(ImageFilter.GaussianBlur(blur))

    color_path = os.path.join(out_dir, "color.png")
    depth_path = os.path.join(out_dir, "depth.png")
    src.save(color_path)
    depth.save(depth_path)

    aspect = ow / float(oh)
    cfg = {
        "image": os.path.abspath(color_path),
        "depth": os.path.abspath(depth_path),
        "out": os.path.abspath(os.path.join(out_dir, "relief.blend")),
        "preview": os.path.abspath(os.path.join(out_dir, "relief_preview.png")),
        "log": os.path.abspath(os.path.join(out_dir, "relief_build_log.json")),
        "width": 4.0,
        "height": round(4.0 / aspect, 4),
        "x_subdivisions": 140,
        "y_subdivisions": int(max(40, round(140 / aspect))),
        "strength": float(relief_depth),
        "samples": 24,
    }
    with open(os.path.join(out_dir, "relief_config.json"), "w", encoding="utf-8") as fh:
        json.dump(cfg, fh, ensure_ascii=False, indent=2)
    return cfg, len(objects)


def main():
    ap = argparse.ArgumentParser(description="Build a 2.5D relief plate from one image")
    ap.add_argument("image")
    ap.add_argument("--out", default="relief_out")
    ap.add_argument("--colors", type=int, default=20)
    ap.add_argument("--min-area", type=float, default=0.0015)
    ap.add_argument("--scale", type=float, default=0.5, help="depth map scale vs source")
    ap.add_argument("--blur", type=float, default=10.0)
    ap.add_argument("--relief-depth", type=float, default=0.6, dest="relief_depth")
    args = ap.parse_args()

    cfg, n = make_relief(args.image, args.out, args.colors, args.min_area,
                         scale=args.scale, blur=args.blur,
                         relief_depth=args.relief_depth)
    print("relief config: %s" % os.path.join(args.out, "relief_config.json"))
    print("regions used for depth: %d" % n)
    print("plate: %.2f x %.2f m, grid %dx%d, strength %.2f" %
          (cfg["width"], cfg["height"], cfg["x_subdivisions"],
           cfg["y_subdivisions"], cfg["strength"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
