# -*- coding: ascii -*-
"""Export a baked (or raw) scene to Wavefront OBJ + MTL.

Maximum-compatibility fallback. Hierarchy, camera and punctual lights are
NOT representable in OBJ; they are recorded as comment lines and preserved
in the glTF / native builders.
"""

import argparse
import json
import math
import os
import sys

from scene_lib import hex_to_rgb, quat_from_euler_deg, write_json


def _read_any(path):
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    if data.get("schema", "").startswith("i3d-baked/") or "vertices" in next(
            iter(data.get("objects", []) or [{}]), {}):
        return data
    from bake import bake
    from scene_lib import normalize_scene
    scene, errors, _ = normalize_scene(data)
    if errors:
        sys.stderr.write("scene validation errors:\n  " + "\n  ".join(errors) + "\n")
    return bake(scene)


def _rotate(q, v):
    x, y, z, w = q
    tx = 2.0 * (y * v[2] - z * v[1])
    ty = 2.0 * (z * v[0] - x * v[2])
    tz = 2.0 * (x * v[1] - y * v[0])
    return [v[0] + w * tx + (y * tz - z * ty),
            v[1] + w * ty + (z * tx - x * tz),
            v[2] + w * tz + (x * ty - y * tx)]


def _apply(obj, p, quats):
    s = obj["scale"]
    p = [p[i] * s[i] for i in range(3)]
    p = _rotate(quats[obj["id"]], p)
    t = obj["position"]
    return [p[i] + t[i] for i in range(3)]


def _world_point(obj, p, quats, by_id):
    cur = obj
    while cur is not None:
        p = _apply(cur, p, quats)
        pid = cur.get("parent")
        cur = by_id.get(pid) if pid else None
    return p


def export(baked, obj_path):
    parent = os.path.dirname(os.path.abspath(obj_path))
    if parent and not os.path.isdir(parent):
        os.makedirs(parent)
    base = os.path.splitext(obj_path)[0]
    mtl_path = base + ".mtl"
    mtl_name = os.path.basename(mtl_path)
    quats = dict((o["id"], quat_from_euler_deg(*o["rotation_deg"])) for o in baked["objects"])
    by_id = dict((o["id"], o) for o in baked["objects"])
    mat_by_id = dict((m["id"], m) for m in baked["materials"])

    lines = ["# image-to-3d-scene OBJ export", "# schema %s" % baked.get("schema", ""),
             "mtllib %s" % mtl_name]
    cam = baked["camera"]
    lines.append("# camera position=%s target=%s fov_deg=%s" %
                 (cam["position"], cam["target"], cam["fov_deg"]))
    for l in baked["lights"]:
        lines.append("# light id=%s type=%s position=%s energy=%s" %
                     (l["id"], l["type"], l["position"], l["energy"]))
    env = baked["environment"]
    if env.get("floor", {}).get("enabled"):
        lines.append("# floor color=%s (not exported as geometry; add a ground plane in the DCC)" %
                     env["floor"].get("color"))

    offset = 1
    for o in baked["objects"]:
        if not o["vertices"]:
            continue
        lines.append("o %s" % o["id"])
        lines.append("g %s" % o["id"])
        for p in o["vertices"]:
            w = _world_point(o, p, quats, by_id)
            lines.append("v %.6f %.6f %.6f" % tuple(w))
        for n in o["normals"]:
            lines.append("vn %.6f %.6f %.6f" % tuple(n))
        mat = mat_by_id.get(o["material"])
        lines.append("usemtl %s" % (o["material"] if mat else "default"))
        for f in o["faces"]:
            a, b, c = [i + offset for i in f[:3]]
            lines.append("f %d//%d %d//%d %d//%d" % (a, a, b, b, c, c))
        offset += len(o["vertices"])
    with open(obj_path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")

    mtl = ["# image-to-3d-scene MTL export"]
    for m in baked["materials"]:
        r, g, b = hex_to_rgb(m["base_color"])
        er, eg, eb = hex_to_rgb(m["emissive"], (0.0, 0.0, 0.0))
        metallic = float(m["metallic"])
        shine = max(1.0, (1.0 - float(m["roughness"])) * 1000.0)
        mtl.extend([
            "newmtl %s" % m["id"],
            "Ka %.6f %.6f %.6f" % (er, eg, eb),
            "Kd %.6f %.6f %.6f" % (r, g, b),
            "Ks %.6f %.6f %.6f" % (metallic, metallic, metallic),
            "Ns %.2f" % shine,
            "d %.4f" % float(m["alpha"]),
            "illum 2",
            "",
        ])
    with open(mtl_path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(mtl))
    return obj_path, mtl_path, len(lines)


def main():
    ap = argparse.ArgumentParser(description="Export scene to OBJ + MTL")
    ap.add_argument("scene", help="baked_scene.json or scene.json")
    ap.add_argument("--out", default="out/scene.obj")
    args = ap.parse_args()
    baked = _read_any(args.scene)
    obj, mtl, n = export(baked, args.out)
    print("wrote %s and %s (%d lines, %d objects)" %
          (obj, mtl, n, len(baked["objects"])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
