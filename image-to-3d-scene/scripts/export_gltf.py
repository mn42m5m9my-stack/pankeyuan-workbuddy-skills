# -*- coding: ascii -*-
"""Export a validated scene.json to glTF 2.0 (.glb, optional .gltf + .bin).

Pure standard library. glTF is the primary deliverable because Cinema 4D
2023, Blender and most DCC tools import it with hierarchy, PBR materials,
cameras and punctual lights intact.
"""

import argparse
import json
import math
import os
import struct
import sys

from scene_lib import (hex_to_rgb, load_scene, look_at_quat, primitive_mesh,
                       quat_from_euler_deg, write_json)

FLOAT = 5126
USHORT = 5123
UINT = 5125
ARRAY_BUFFER = 34962
ELEMENT_ARRAY_BUFFER = 34963


class BufferBuilder(object):
    def __init__(self):
        self.data = bytearray()
        self.views = []

    def add_view(self, blob, target=None):
        pad = (4 - len(self.data) % 4) % 4
        if pad:
            self.data += b"\0" * pad
        offset = len(self.data)
        self.data += blob
        view = {"buffer": 0, "byteOffset": offset, "byteLength": len(blob)}
        if target is not None:
            view["target"] = target
        self.views.append(view)
        return len(self.views) - 1

    def add_float_accessor(self, flat, vec_size, target, with_bounds=False, accessors=None):
        blob = struct.pack("<%df" % len(flat), *flat)
        view = self.add_view(blob, target)
        count = len(flat) // vec_size
        acc = {"bufferView": view, "componentType": FLOAT,
               "count": count, "type": {2: "VEC2", 3: "VEC3", 4: "VEC4"}[vec_size]}
        if with_bounds and count:
            dims = []
            for d in range(vec_size):
                column = flat[d::vec_size]
                dims.append((min(column), max(column)))
            acc["min"] = [d[0] for d in dims]
            acc["max"] = [d[1] for d in dims]
        accessors.append(acc)
        return len(accessors) - 1

    def add_index_accessor(self, indices, accessors):
        use_uint = max(indices) > 65535
        fmt = "<%dI" % len(indices) if use_uint else "<%dH" % len(indices)
        blob = struct.pack(fmt, *indices)
        view = self.add_view(blob, ELEMENT_ARRAY_BUFFER)
        accessors.append({"bufferView": view,
                          "componentType": UINT if use_uint else USHORT,
                          "count": len(indices), "type": "SCALAR"})
        return len(accessors) - 1


def _material(m):
    r, g, b = hex_to_rgb(m["base_color"])
    er, eg, eb = hex_to_rgb(m["emissive"], (0.0, 0.0, 0.0))
    a = float(m["alpha"])
    out = {
        "name": m["name"],
        "pbrMetallicRoughness": {
            "baseColorFactor": [r, g, b, a],
            "metallicFactor": float(m["metallic"]),
            "roughnessFactor": float(m["roughness"]),
        },
        "emissiveFactor": [er, eg, eb],
        "doubleSided": True,
        "extras": {"source_material_id": m["id"]},
    }
    if a < 1.0:
        out["alphaMode"] = "BLEND"
    return out


def _light_index_def(l):
    r, g, b = hex_to_rgb(l["color"], (1.0, 1.0, 1.0))
    t = l["type"]
    if t == "area":
        t = "point"
    out = {"type": t, "color": [r, g, b], "intensity": float(l["energy"]),
           "name": l["name"]}
    if t == "spot":
        out["spot"] = {"innerConeAngle": math.radians(20), "outerConeAngle": math.radians(40)}
    out["extras"] = {
        "source_light_type": l["type"],
        "note": "intensity is stored as authored; glTF candela/lux differs from DCC units",
    }
    return out


def export(scene, out_path=None, also_gltf=False):
    """Build the glTF document. Returns (gltf_dict, bin_bytes, warnings)."""
    warnings = []
    buf = BufferBuilder()
    accessors, meshes, mesh_cache = [], [], {}
    materials = [_material(m) for m in scene["materials"]]
    mat_index = dict((m["id"], i) for i, m in enumerate(scene["materials"]))
    nodes = []

    def get_mesh(kind, size, segments, mat_idx):
        key = (kind, tuple(round(v, 5) for v in size), int(segments), int(mat_idx))
        if key in mesh_cache:
            return mesh_cache[key]
        pos, nor, idx = primitive_mesh(kind, size, segments)
        if not pos:
            return None
        flat_pos = [c for v in pos for c in v]
        flat_nor = [c for v in nor for c in v]
        pa = buf.add_float_accessor(flat_pos, 3, ARRAY_BUFFER, True, accessors)
        na = buf.add_float_accessor(flat_nor, 3, ARRAY_BUFFER, False, accessors)
        ia = buf.add_index_accessor(idx, accessors)
        meshes.append({"name": "%s_%d" % (kind, len(meshes)),
                       "primitives": [{"attributes": {"POSITION": pa, "NORMAL": na},
                                       "indices": ia, "mode": 4, "material": mat_idx}]})
        mesh_cache[key] = len(meshes) - 1
        return len(meshes) - 1

    # Object nodes, preserving declared order and parent links.
    node_by_id = {}
    for o in scene["objects"]:
        node = {"name": o["name"], "translation": o["position"],
                "rotation": list(quat_from_euler_deg(*o["rotation_deg"])),
                "scale": o["scale"],
                "extras": {"source_object_id": o["id"],
                           "confidence": o["confidence"],
                           "depth": o["depth"]}}
        if "screen_box" in o:
            node["extras"]["screen_box"] = o["screen_box"]
        if o["primitive"] != "group":
            m_idx = mat_index.get(o["material"], 0)
            mi = get_mesh(o["primitive"], o["size"], o["segments"], m_idx)
            if mi is not None:
                node["mesh"] = mi
                node["extras"]["material_index"] = m_idx
        node_by_id[o["id"]] = len(nodes)
        nodes.append(node)
    for o in scene["objects"]:
        if o.get("parent") is not None and o["parent"] in node_by_id:
            parent = nodes[node_by_id[o["parent"]]]
            parent.setdefault("children", []).append(node_by_id[o["id"]])

    root_ids = set(o["id"] for o in scene["objects"] if o.get("parent") is None)
    roots = [i for i, n in enumerate(nodes)
             if n.get("extras", {}).get("source_object_id") in root_ids]

    # Floor plane at y=0.
    env = scene["environment"]
    floor = env.get("floor", {})
    if floor.get("enabled"):
        floor_mat = {"id": "_floor", "name": "Floor", "base_color": floor.get("color", "#8a8a86"),
                     "metallic": 0.0, "roughness": floor.get("roughness", 0.85),
                     "emissive": "#000000", "alpha": 1.0}
        materials.append(_material(floor_mat))
        idx = get_mesh("plane", [20.0, 0.001, 20.0], 4, len(materials) - 1)
        nodes.append({"name": "Floor", "mesh": idx, "translation": [0, 0, 0]})
        roots.append(len(nodes) - 1)

    # Camera node: glTF cameras look down -Z.
    cam = scene["camera"]
    q = look_at_quat(cam["position"], cam["target"], cam["up"])
    cameras = [{"type": "perspective", "name": "Reference camera",
                "perspective": {"yfov": math.radians(cam["fov_deg"]),
                                "znear": 0.01, "zfar": 1000.0,
                                "aspectRatio": scene.get("photo", {}).get("aspect", 16.0 / 9.0)}}]
    nodes.append({"name": "Reference camera", "camera": 0,
                  "translation": cam["position"], "rotation": list(q)})
    roots.append(len(nodes) - 1)

    # Lights. KHR_lights_punctual emits along -Z.
    light_defs = []
    for l in scene["lights"]:
        if l["type"] == "area":
            warnings.append("light '%s' is area; KHR_lights_punctual has no area type, exported as point" % l["id"])
        lq = look_at_quat(l["position"], l["target"])
        light_defs.append(_light_index_def(l))
        nodes.append({"name": l["name"], "translation": l["position"],
                      "rotation": list(lq),
                      "extensions": {"KHR_lights_punctual": {"light": len(light_defs) - 1}}})
        roots.append(len(nodes) - 1)

    gltf = {
        "asset": {"version": "2.0", "generator": "image-to-3d-scene / glTF exporter"},
        "scene": 0,
        "scenes": [{"name": scene["meta"]["name"], "nodes": roots,
                    "extras": {"background": env.get("background"),
                               "ambient": env.get("ambient"),
                               "source_image": scene["meta"].get("source_image", "")}}],
        "nodes": nodes,
        "meshes": meshes,
        "materials": materials,
        "cameras": cameras,
        "accessors": accessors,
        "bufferViews": buf.views,
        "buffers": [{"byteLength": len(buf.data)}],
        "extensionsUsed": ["KHR_lights_punctual"] if light_defs else [],
    }
    if light_defs:
        gltf["extensions"] = {"KHR_lights_punctual": {"lights": light_defs}}

    if out_path:
        base = os.path.splitext(out_path)[0]
        parent = os.path.dirname(os.path.abspath(out_path))
        if parent and not os.path.isdir(parent):
            os.makedirs(parent)
        if out_path.lower().endswith(".gltf"):
            bin_name = os.path.basename(base) + ".bin"
            gltf["buffers"][0]["uri"] = bin_name
            write_json(out_path, gltf)
            with open(os.path.join(parent, bin_name), "wb") as fh:
                fh.write(bytes(buf.data))
        else:
            gltf["buffers"][0].pop("uri", None)
            _write_glb(out_path, gltf, bytes(buf.data))
        if also_gltf and not out_path.lower().endswith(".gltf"):
            gltf["buffers"][0]["uri"] = os.path.basename(base) + ".bin"
            write_json(base + ".gltf", gltf)
            with open(base + ".bin", "wb") as fh:
                fh.write(bytes(buf.data))
            gltf["buffers"][0].pop("uri", None)
    return gltf, bytes(buf.data), warnings


def _write_glb(path, gltf, bin_data):
    json_blob = json.dumps(gltf, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    json_pad = (4 - len(json_blob) % 4) % 4
    json_blob += b" " * json_pad
    bin_pad = (4 - len(bin_data) % 4) % 4
    bin_blob = bin_data + b"\0" * bin_pad
    total = 12 + 8 + len(json_blob) + 8 + len(bin_blob)
    with open(path, "wb") as fh:
        fh.write(struct.pack("<4sII", b"glTF", 2, total))
        fh.write(struct.pack("<I4s", len(json_blob), b"JSON"))
        fh.write(json_blob)
        fh.write(struct.pack("<I4s", len(bin_blob), b"BIN\0"))
        fh.write(bin_blob)
    return path


def main():
    ap = argparse.ArgumentParser(description="Export scene.json to glTF 2.0")
    ap.add_argument("scene")
    ap.add_argument("--out", default="out/scene.glb")
    ap.add_argument("--gltf", action="store_true", help="also write .gltf + .bin")
    args = ap.parse_args()
    scene, errors, warnings = load_scene(args.scene)
    if errors:
        sys.stderr.write("scene validation errors:\n  " + "\n  ".join(errors) + "\n")
    gltf, blob, warns = export(scene, args.out, args.gltf)
    print("wrote %s (%d bytes bin, %d nodes, %d meshes, %d materials)" %
          (args.out, len(blob), len(gltf["nodes"]), len(gltf["meshes"]), len(gltf["materials"])))
    for w in warnings + warns:
        print("warning: %s" % w)
    return 0


if __name__ == "__main__":
    sys.exit(main())
