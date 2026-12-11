# -*- coding: ascii -*-
"""Bake parametric primitives into plain meshes for DCC-side builders.

The C4D and Blender builders consume baked_scene.json, so they never need
C4D primitive parameter IDs or Blender operator calls. Only stable APIs are
used on the DCC side (PolygonObject / bpy.data.meshes.new).
"""

import argparse
import json
import os
import sys

import glb_import
from scene_lib import load_scene, primitive_mesh, write_json

BAKED_SCHEMA = "i3d-baked/1.0"


def bake(scene):
    objects = []
    warnings = []
    for o in scene["objects"]:
        source = o.get("source")
        origin = "primitive:" + o["primitive"]
        if isinstance(source, dict) and source.get("type") == "glb" and source.get("path"):
            path = source["path"]
            if not os.path.isabs(path):
                path = os.path.abspath(path)
            try:
                verts, faces = glb_import.load_mesh(path, int(source.get("mesh", 0)))
                verts = glb_import.fit_to_size(
                    verts, o["size"], bool(source.get("preserve_aspect", True)))
                nor = glb_import.face_normals(verts, faces)
                origin = "glb:%s#%s" % (os.path.basename(path), source.get("mesh", 0))
                if not verts:
                    raise ValueError("empty mesh")
            except Exception as exc:
                warnings.append("object '%s': glb import failed (%s); fell back to %s"
                                % (o["id"], exc, o["primitive"]))
                pos, nor, idx = primitive_mesh(o["primitive"], o["size"], o["segments"])
                verts = pos
                faces = [[idx[i], idx[i + 1], idx[i + 2]] for i in range(0, len(idx), 3)]
        else:
            pos, nor, idx = primitive_mesh(o["primitive"], o["size"], o["segments"])
            verts = pos
            faces = [[idx[i], idx[i + 1], idx[i + 2]] for i in range(0, len(idx), 3)]
        objects.append({
            "id": o["id"],
            "name": o["name"],
            "parent": o.get("parent"),
            "primitive": o["primitive"],
            "source": origin,
            "vertices": [[round(c, 6) for c in p] for p in verts],
            "normals": [[round(c, 6) for c in v] for v in nor],
            "faces": faces,
            "position": o["position"],
            "rotation_deg": o["rotation_deg"],
            "scale": o["scale"],
            "material": o["material"],
            "screen_box": o.get("screen_box"),
            "confidence": o["confidence"],
            "depth": o["depth"],
        })
    return {
        "schema": BAKED_SCHEMA,
        "meta": scene["meta"],
        "photo": scene.get("photo", {}),
        "camera": scene["camera"],
        "environment": scene["environment"],
        "materials": scene["materials"],
        "objects": objects,
        "lights": scene["lights"],
        "bake_warnings": warnings,
    }


def main():
    ap = argparse.ArgumentParser(description="Bake scene.json primitives into meshes")
    ap.add_argument("scene")
    ap.add_argument("--out", default="out/baked_scene.json")
    args = ap.parse_args()
    scene, errors, warnings = load_scene(args.scene)
    if errors:
        sys.stderr.write("scene validation errors:\n  " + "\n  ".join(errors) + "\n")
    baked = bake(scene)
    write_json(args.out, baked)
    total_faces = sum(len(o["faces"]) for o in baked["objects"])
    print("wrote %s (%d objects, %d triangles)" % (args.out, len(baked["objects"]), total_faces))
    for w in warnings + baked.get("bake_warnings", []):
        print("warning: %s" % w)
    return 0


if __name__ == "__main__":
    sys.exit(main())
