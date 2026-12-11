# -*- coding: utf-8 -*-
"""Scene image -> per-subject Hunyuan 3D meshes -> scene.json assets.

Hunyuan 3D expects one subject, a simple background and the subject filling
over half the frame. A scene image with many subjects must be cropped first.
This script walks scene.json, crops each confident object with padding, sends
it to Hunyuan 3D, downloads the mesh and writes it back as objects[].source.

Dry run crops only and sends nothing.
"""

import argparse
import json
import os
import sys

from PIL import Image

import hunyuan3d

NAME_PREFIX = "crop"


def select_objects(scene, min_area=0.012, min_confidence=0.35, max_objects=8):
    picked = []
    for o in scene.get("objects", []):
        box = o.get("screen_box")
        if not box:
            continue
        w = max(0.0, box[2] - box[0])
        h = max(0.0, box[3] - box[1])
        area = w * h
        if area < min_area:
            continue
        if float(o.get("confidence", 0.0)) < min_confidence:
            continue
        picked.append((area, o))
    picked.sort(key=lambda t: -t[0])
    return [o for _, o in picked[:max_objects]]


def crop_object(image, box, pad=0.15):
    iw, ih = image.size
    x1, y1, x2, y2 = box
    bw, bh = (x2 - x1), (y2 - y1)
    x1 = max(0.0, x1 - bw * pad)
    y1 = max(0.0, y1 - bh * pad)
    x2 = min(1.0, x2 + bw * pad)
    y2 = min(1.0, y2 + bh * pad)
    return image.crop((int(x1 * iw), int(y1 * ih), int(x2 * iw), int(y2 * ih)))


def main():
    ap = argparse.ArgumentParser(
        description="Crop subjects from a scene and rebuild them with Hunyuan 3D")
    ap.add_argument("scene")
    ap.add_argument("image")
    ap.add_argument("--out", default="hy3d_assets")
    ap.add_argument("--min-area", type=float, default=0.012)
    ap.add_argument("--min-confidence", type=float, default=0.35)
    ap.add_argument("--max-objects", type=int, default=8)
    ap.add_argument("--pad", type=float, default=0.15)
    ap.add_argument("--model", default="3.0", choices=["3.0", "3.1"])
    ap.add_argument("--face-count", type=int, default=200000)
    ap.add_argument("--no-pbr", action="store_true")
    ap.add_argument("--region")
    ap.add_argument("--secret-id")
    ap.add_argument("--secret-key")
    ap.add_argument("--timeout", type=int, default=900)
    ap.add_argument("--interval", type=int, default=6)
    ap.add_argument("--subjects",
                    help="JSON list of {name, box:[x1,y1,x2,y2]} for manual subject boxes")
    ap.add_argument("--dry-run", action="store_true", help="crop only, send nothing")
    ap.add_argument("--out-scene", default="scene.with_assets.json")
    args = ap.parse_args()

    with open(args.scene, "r", encoding="utf-8") as fh:
        scene = json.load(fh)
    with Image.open(args.image) as im:
        image = im.convert("RGB")

    if args.subjects:
        with open(args.subjects, "r", encoding="utf-8") as fh:
            manual = json.load(fh)
        picked = [{"id": s.get("name", "subject_%02d" % i),
                   "screen_box": s["box"], "confidence": 0.9}
                  for i, s in enumerate(manual)]
    else:
        picked = select_objects(scene, args.min_area, args.min_confidence,
                                args.max_objects)
    if not picked:
        print("no object passed the filter; lower --min-area or --min-confidence")
        return 1

    crop_dir = os.path.join(args.out, "crops")
    if not os.path.isdir(crop_dir):
        os.makedirs(crop_dir)
    crops = []
    for i, o in enumerate(picked):
        crop = crop_object(image, o["screen_box"], args.pad)
        path = os.path.join(crop_dir, "%s_%02d.png" % (NAME_PREFIX, i))
        crop.save(path)
        crops.append((o, path, crop.size))
        print("crop %-14s %sx%s -> %s" % (o["id"], crop.size[0], crop.size[1],
                                          os.path.basename(path)))

    if args.dry_run:
        print("dry-run: %d crops written, nothing submitted" % len(crops))
        return 0

    sid, skey, region = hunyuan3d.resolve_credentials(args.secret_id, args.secret_key)
    region = args.region or region
    if not sid or not skey:
        sys.stderr.write("ERROR: credentials missing; see hunyuan3d.py --help\n")
        return 2

    ok = 0
    for idx, (o, path, _) in enumerate(crops):
        job_dir = os.path.join(args.out, "%s_%02d" % (NAME_PREFIX, idx))
        try:
            body = hunyuan3d.build_submit_body(path, None, args.model,
                                               not args.no_pbr, args.face_count,
                                               "Normal")
            resp = hunyuan3d.call(sid, skey, "SubmitHunyuanTo3DProJob", body, region)
            job_id = resp.get("JobId")
            print("submitted %-14s job=%s" % (o["id"], job_id))
            done = hunyuan3d.wait_job(sid, skey, job_id, region,
                                      args.timeout, args.interval)
            meshes, _ = hunyuan3d.download_result(done.get("ResultFile3Ds") or [],
                                                  job_dir)
            o["source"] = {"type": "glb", "path": meshes[0], "mesh": 0,
                           "preserve_aspect": True}
            o["confidence"] = max(float(o.get("confidence", 0.5)), 0.75)
            ok += 1
            print("  mesh %s (%d bytes)" % (meshes[0], os.path.getsize(meshes[0])))
        except Exception as exc:
            print("  FAILED %s: %s" % (o["id"], exc))

    with open(args.out_scene, "w", encoding="utf-8") as fh:
        json.dump(scene, fh, ensure_ascii=False, indent=2)
    print("wrote %s (%d/%d objects now use real meshes)"
          % (args.out_scene, ok, len(crops)))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
