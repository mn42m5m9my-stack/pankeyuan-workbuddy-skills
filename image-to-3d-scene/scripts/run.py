# -*- coding: ascii -*-
"""One-shot orchestrator for image-to-3d-scene.

Reads a validated scene.json and writes every portable deliverable plus the
two DCC build configs. Native .c4d / .blend creation is delegated to the
DCC-side builders because both formats are application-owned binaries.
"""

import argparse
import json
import os
import struct
import sys

import bake
import export_gltf
import export_obj
import scene_lib
from scene_lib import load_scene, scene_stats, write_json

HERE = os.path.dirname(os.path.abspath(__file__))


def verify_glb(path):
    """Deterministic structural check of the emitted GLB. Returns error list."""
    errors = []
    with open(path, "rb") as fh:
        raw = fh.read()
    if len(raw) < 20:
        return ["file too short for a GLB"]
    magic, version, declared = struct.unpack_from("<4sII", raw, 0)
    if magic != b"glTF":
        errors.append("bad magic %r" % magic)
    if version != 2:
        errors.append("bad version %s" % version)
    if declared != len(raw):
        errors.append("declared length %d != actual %d" % (declared, len(raw)))
    pos, chunks = 12, {}
    while pos + 8 <= len(raw):
        length, kind = struct.unpack_from("<I4s", raw, pos)
        pos += 8
        if pos + length > len(raw):
            errors.append("chunk %r overruns file" % kind)
            break
        chunks[kind] = raw[pos:pos + length]
        pos += length
    if b"JSON" not in chunks:
        return errors + ["missing JSON chunk"]
    try:
        doc = json.loads(chunks[b"JSON"].decode("utf-8").rstrip(" "))
    except Exception as exc:
        return errors + ["JSON chunk invalid: %s" % exc]
    bin_blob = chunks.get(b"BIN\0", b"")
    declared_bin = doc.get("buffers", [{}])[0].get("byteLength", 0)
    if len(bin_blob) < declared_bin:
        errors.append("BIN chunk %d < buffer.byteLength %d" % (len(bin_blob), declared_bin))
    views = doc.get("bufferViews", [])
    accs = doc.get("accessors", [])
    if len(doc.get("accessors", [])) != len(accs):
        errors.append("accessor count mismatch")
    for i, a in enumerate(accs):
        vi = a.get("bufferView")
        if vi is None or vi >= len(views):
            errors.append("accessor %d references missing bufferView" % i)
            continue
        v = views[vi]
        if v.get("byteOffset", 0) + v.get("byteLength", 0) > len(bin_blob):
            errors.append("bufferView %d overruns BIN chunk" % vi)
    for i, m in enumerate(doc.get("meshes", [])):
        for p in m.get("primitives", []):
            pa = p.get("attributes", {}).get("POSITION")
            ia = p.get("indices")
            mi = p.get("material")
            if pa is None or pa >= len(accs):
                errors.append("mesh %d has invalid POSITION accessor" % i)
            if ia is None or ia >= len(accs):
                errors.append("mesh %d has invalid index accessor" % i)
            elif pa is not None and pa < len(accs) and accs[ia]["count"] > 0:
                pass
            if mi is not None and mi >= len(doc.get("materials", [])):
                errors.append("mesh %d has invalid material index" % i)
    for i, n in enumerate(doc.get("nodes", [])):
        if "mesh" in n and n["mesh"] >= len(doc.get("meshes", [])):
            errors.append("node %d references missing mesh" % i)
        if "camera" in n and n["camera"] >= len(doc.get("cameras", [])):
            errors.append("node %d references missing camera" % i)
        for c in n.get("children", []):
            if c >= len(doc.get("nodes", [])):
                errors.append("node %d references missing child %s" % (i, c))
    root = doc.get("scenes", [{}])[doc.get("scene", 0)].get("nodes", [])
    if not root:
        errors.append("scene has no root nodes")
    for r in root:
        if r >= len(doc.get("nodes", [])):
            errors.append("scene references missing root node %s" % r)
    return errors


def _abs(p):
    return os.path.abspath(p)


def run(args):
    scene, errors, warnings = load_scene(args.scene)
    if scene is None:
        raise SystemExit("invalid scene: " + "; ".join(errors))
    out = _abs(args.out)
    if not os.path.isdir(out):
        os.makedirs(out)

    if args.image:
        import image_probe
        scene["photo"] = image_probe.probe(args.image)
        write_json(args.scene, scene)
        print("merged image probe into %s" % args.scene)

    formats = [f.strip().lower() for f in args.formats.split(",") if f.strip()]
    report = {"schema": "i3d-build-report/1.0", "scene": _abs(args.scene),
              "stats": scene_stats(scene), "validation_errors": errors,
              "validation_warnings": warnings, "outputs": {}, "commands": {}, "verification": {}}

    baked = bake.bake(scene)
    baked_path = os.path.join(out, "baked_scene.json")
    write_json(baked_path, baked)
    report["outputs"]["baked_scene"] = baked_path

    if "glb" in formats or "gltf" in formats:
        glb_path = os.path.join(out, "scene.glb")
        gltf, blob, exp_warn = export_gltf.export(scene, glb_path, also_gltf=("gltf" in formats))
        report["outputs"]["glb"] = glb_path
        report["verification"]["glb"] = verify_glb(glb_path)
        report["verification"]["glb_bytes"] = os.path.getsize(glb_path)
        warnings.extend(exp_warn)
        if "gltf" in formats:
            report["outputs"]["gltf"] = os.path.join(out, "scene.gltf")
            report["outputs"]["bin"] = os.path.join(out, "scene.bin")

    if "obj" in formats:
        obj, mtl, _ = export_obj.export(baked, os.path.join(out, "scene.obj"))
        report["outputs"]["obj"] = obj
        report["outputs"]["mtl"] = mtl

    c4d_cfg = {"scene": baked_path,
               "out": os.path.join(out, "scene.c4d"),
               "log": os.path.join(out, "c4d_build_log.json")}
    blend_cfg = {"scene": baked_path,
                 "out": os.path.join(out, "scene.blend"),
                 "log": os.path.join(out, "blender_build_log.json"),
                 "preview": os.path.join(out, "preview.png"),
                 "samples": 16}
    c4d_cfg_out = os.path.join(out, "c4d_build_config.json")
    blend_cfg_out = os.path.join(out, "blender_build_config.json")
    write_json(c4d_cfg_out, c4d_cfg)
    write_json(blend_cfg_out, blend_cfg)
    # Fallback configs for C4D Script Manager, where argv is not passed.
    write_json(os.path.join(HERE, "c4d_build_config.json"), c4d_cfg)
    write_json(os.path.join(HERE, "blender_build_config.json"), blend_cfg)
    report["outputs"]["c4d_config"] = c4d_cfg_out
    report["outputs"]["blender_config"] = blend_cfg_out
    report["commands"]["c4dpy"] = 'c4dpy.exe "%s" "%s"' % (
        os.path.join(HERE, "build_c4d.py"), c4d_cfg_out)
    report["commands"]["c4d_gui"] = ('Cinema 4D > Script Manager > Load "%s" > Execute; '
                                     'falls back to c4d_build_config.json next to the script' %
                                     os.path.join(HERE, "build_c4d.py"))
    report["commands"]["blender"] = 'blender -b --python "%s" -- "%s"' % (
        os.path.join(HERE, "build_blender.py"), blend_cfg_out)
    report["commands"]["blender_gui"] = 'blender --python "%s" -- "%s"' % (
        os.path.join(HERE, "build_blender.py"), blend_cfg_out)

    report["outputs_expected_not_created"] = {
        "scene.c4d": "created by build_c4d.py inside Cinema 4D",
        "scene.blend": "created by build_blender.py inside Blender",
        "preview.png": "created by build_blender.py when preview is enabled",
    }
    write_json(os.path.join(out, "build_report.json"), report)
    print("scene: %s" % report["scene"])
    print("stats: %s" % json.dumps(report["stats"], ensure_ascii=False))
    if errors:
        print("validation errors (%d): %s" % (len(errors), "; ".join(errors)))
    for w in warnings:
        print("warning: %s" % w)
    for name, path in report["outputs"].items():
        print("  %-16s %s" % (name, path))
    glb_err = report["verification"].get("glb", [])
    print("glb verification: %s" % ("PASS" if not glb_err else "FAIL " + "; ".join(glb_err)))
    print("native commands:")
    for k, v in report["commands"].items():
        print("  %-12s %s" % (k, v))
    return 0 if not glb_err else 1


def main():
    ap = argparse.ArgumentParser(description="Build portable 3D deliverables from scene.json")
    ap.add_argument("scene", nargs="?", help="path to scene.json")
    ap.add_argument("--out", default="out")
    ap.add_argument("--image", help="reference image; merge objective photo measurements")
    ap.add_argument("--formats", default="glb,gltf,obj")
    ap.add_argument("--selftest", action="store_true", help="run deterministic unit checks and exit")
    args = ap.parse_args()
    if args.selftest:
        fails = scene_lib.selftest()
        print("selftest: %d checks failed" % len(fails))
        for f in fails:
            print("  FAIL " + f)
        return 1 if fails else 0
    if not args.scene:
        ap.error("scene.json is required (or use --selftest)")
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
