# -*- coding: ascii -*-
"""Run INSIDE Blender to build a native .blend from baked_scene.json.

Usage:
  blender -b --python build_blender.py -- blender_build_config.json
  blender --python build_blender.py -- blender_build_config.json   (GUI mode)

Config keys: scene (absolute path), out (absolute .blend path),
             log (optional), preview (optional png path), samples (optional int)

The baked scene is Y-up. A single root Empty rotated +90 deg about X maps
Y-up into Blender's Z-up without touching any authored local transform.
"""

import json
import math
import os
import sys
import traceback

LOG = {"steps": [], "errors": [], "warnings": [], "output": None}


def log(step, detail=""):
    LOG["steps"].append({"step": step, "detail": str(detail)})


def flush_log(path):
    if not path:
        return
    try:
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(LOG, fh, ensure_ascii=False, indent=2)
    except Exception:
        pass


def find_config():
    if "--" in sys.argv:
        tail = sys.argv[sys.argv.index("--") + 1:]
        if tail and os.path.isfile(tail[0]):
            return tail[0]
    here = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.getcwd()
    cand = os.path.join(here, "blender_build_config.json")
    return cand if os.path.isfile(cand) else None


def rgb(value, default=(0.8, 0.8, 0.8)):
    if not isinstance(value, str):
        return default
    s = value.strip().lstrip("#")
    try:
        if len(s) == 3:
            s = "".join(c * 2 for c in s)
        if len(s) != 6:
            return default
        return tuple(int(s[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
    except ValueError:
        return default


def look_at_quat_yup(eye, target):
    """Quaternion (x, y, z, w) pointing local -Z at target, in Y-up space.

    Vector.to_track_quat assumes a Z-up world. Cameras and lights here are
    children of a +90 deg X root, so that call introduces a 180 deg roll.
    Constructing the basis in Y-up local space keeps the up axis correct.
    """
    ex, ey, ez = eye
    tx, ty, tz = target
    zx, zy, zz = ex - tx, ey - ty, ez - tz
    n = math.sqrt(zx * zx + zy * zy + zz * zz)
    if n < 1e-9:
        return (0.0, 0.0, 0.0, 1.0)
    zx, zy, zz = zx / n, zy / n, zz / n
    ux, uy, uz = 0.0, 1.0, 0.0
    xx, xy, xz = uy * zz - uz * zy, uz * zx - ux * zz, ux * zy - uy * zx
    n = math.sqrt(xx * xx + xy * xy + xz * xz)
    if n < 1e-9:
        xx, xy, xz = 1.0, 0.0, 0.0
    else:
        xx, xy, xz = xx / n, xy / n, xz / n
    yx, yy, yz = zy * xz - zz * xy, zz * xx - zx * xz, zx * xy - zy * xx
    m00, m01, m02 = xx, yx, zx
    m10, m11, m12 = xy, yy, zy
    m20, m21, m22 = xz, yz, zz
    tr = m00 + m11 + m22
    if tr > 0.0:
        s = math.sqrt(tr + 1.0) * 2.0
        qw, qx, qy, qz = 0.25 * s, (m21 - m12) / s, (m02 - m20) / s, (m10 - m01) / s
    elif m00 > m11 and m00 > m22:
        s = math.sqrt(1.0 + m00 - m11 - m22) * 2.0
        qw, qx, qy, qz = (m21 - m12) / s, 0.25 * s, (m01 + m10) / s, (m02 + m20) / s
    elif m11 > m22:
        s = math.sqrt(1.0 + m11 - m00 - m22) * 2.0
        qw, qx, qy, qz = (m02 - m20) / s, (m01 + m10) / s, 0.25 * s, (m12 + m21) / s
    else:
        s = math.sqrt(1.0 + m22 - m00 - m11) * 2.0
        qw, qx, qy, qz = (m10 - m01) / s, (m02 + m20) / s, (m12 + m21) / s, 0.25 * s
    n = math.sqrt(qx * qx + qy * qy + qz * qz + qw * qw) or 1.0
    return (qx / n, qy / n, qz / n, qw / n)


def build(cfg):
    import bpy
    from mathutils import Quaternion, Vector

    with open(cfg["scene"], "r", encoding="utf-8") as fh:
        baked = json.load(fh)
    log("loaded baked scene", "%d objects" % len(baked["objects"]))

    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)

    root = bpy.data.objects.new("SceneRoot_Yup", None)
    bpy.context.collection.objects.link(root)
    root.rotation_euler = (math.radians(90.0), 0.0, 0.0)
    log("created Y-up root", "rotation X = +90 deg")

    mat_map = {}
    for m in baked["materials"]:
        mat = bpy.data.materials.new(name=m["id"])
        mat.diffuse_color = tuple(rgb(m.get("base_color"))) + (float(m.get("alpha", 1.0)),)
        mat.use_nodes = True
        bsdf = None
        if mat.node_tree is not None:
            bsdf = next((n for n in mat.node_tree.nodes
                         if n.type == "BSDF_PRINCIPLED"), None)
        if bsdf is not None:
            try:
                r, g, b = rgb(m.get("base_color"))
                bsdf.inputs["Base Color"].default_value = (r, g, b, 1.0)
                bsdf.inputs["Metallic"].default_value = float(m.get("metallic", 0.0))
                bsdf.inputs["Roughness"].default_value = float(m.get("roughness", 0.7))
            except Exception as exc:
                LOG["warnings"].append("PBR node inputs not writable for %s: %s" % (m["id"], exc))
        else:
            LOG["warnings"].append("Principled BSDF node not found for %s; diffuse color only" % m["id"])
        mat_map[m["id"]] = mat
    log("materials", len(mat_map))

    obj_map = {}
    for o in baked["objects"]:
        if not o["vertices"]:
            obj = bpy.data.objects.new(o["name"], None)
            bpy.context.collection.objects.link(obj)
        else:
            mesh = bpy.data.meshes.new(o["id"] + "_mesh")
            mesh.from_pydata([tuple(v) for v in o["vertices"]], [],
                             [tuple(f[:3]) for f in o["faces"]])
            mesh.update()
            obj = bpy.data.objects.new(o["name"], mesh)
            bpy.context.collection.objects.link(obj)
            if o["material"] in mat_map:
                mesh.materials.append(mat_map[o["material"]])
        obj.parent = root
        obj.location = tuple(o["position"])
        obj.rotation_euler = tuple(math.radians(v) for v in o["rotation_deg"])
        obj.scale = tuple(o["scale"])
        obj["source_object_id"] = o["id"]
        obj["confidence"] = float(o.get("confidence", 0.5))
        obj_map[o["id"]] = obj
    for o in baked["objects"]:
        if o.get("parent") in obj_map:
            obj_map[o["id"]].parent = obj_map[o["parent"]]
    log("objects", len(obj_map))

    env = baked["environment"]
    world = bpy.context.scene.world
    if world is None:
        world = bpy.data.worlds.new("SceneWorld")
        bpy.context.scene.world = world
    world.use_nodes = True
    bg = world.node_tree.nodes.get("Background") if world.node_tree else None
    if bg is not None:
        bg.inputs[0].default_value = tuple(rgb(env.get("background"), (0.12, 0.14, 0.17))) + (1.0,)
        try:
            bg.inputs[1].default_value = float(env.get("ambient", 0.35))
        except Exception:
            pass

    light_type_map = {"point": "POINT", "directional": "SUN", "spot": "SPOT", "area": "AREA"}
    for l in baked["lights"]:
        ld = bpy.data.lights.new(l["id"], type=light_type_map.get(l["type"], "POINT"))
        ld.energy = float(l["energy"])
        ld.color = rgb(l.get("color"), (1.0, 1.0, 1.0))
        lo = bpy.data.objects.new(l["name"], ld)
        bpy.context.collection.objects.link(lo)
        lo.parent = root
        lo.location = tuple(l["position"])
        q = look_at_quat_yup(l["position"], l["target"])
        lo.rotation_mode = "QUATERNION"
        lo.rotation_quaternion = Quaternion((q[3], q[0], q[1], q[2]))
    log("lights", len(baked["lights"]))

    cam = baked["camera"]
    cd = bpy.data.cameras.new("Reference camera")
    try:
        cd.angle = math.radians(float(cam["fov_deg"]))
    except Exception:
        cd.lens = 36.0 / (2.0 * math.tan(math.radians(float(cam["fov_deg"])) / 2.0))
    co = bpy.data.objects.new("Reference camera", cd)
    bpy.context.collection.objects.link(co)
    co.parent = root
    co.location = tuple(cam["position"])
    q = look_at_quat_yup(cam["position"], cam["target"])
    co.rotation_mode = "QUATERNION"
    co.rotation_quaternion = Quaternion((q[3], q[0], q[1], q[2]))
    bpy.context.scene.camera = co
    log("camera", cam["position"])

    photo = baked.get("photo", {})
    if photo.get("width") and photo.get("height"):
        bpy.context.scene.render.resolution_x = int(photo["width"])
        bpy.context.scene.render.resolution_y = int(photo["height"])
    bpy.context.scene.render.resolution_percentage = 100
    try:
        bpy.context.scene.render.engine = "BLENDER_EEVEE_NEXT"
    except Exception:
        try:
            bpy.context.scene.render.engine = "BLENDER_EEVEE"
        except Exception:
            LOG["warnings"].append("Eevee engine not available; using scene default")

    out = cfg["out"]
    parent = os.path.dirname(os.path.abspath(out))
    if parent and not os.path.isdir(parent):
        os.makedirs(parent)
    bpy.ops.wm.save_as_mainfile(filepath=out)
    LOG["output"] = {"path": out, "exists": os.path.isfile(out),
                     "size": os.path.getsize(out) if os.path.isfile(out) else 0}
    log("save_as_mainfile", LOG["output"])

    if cfg.get("preview"):
        try:
            bpy.context.scene.render.image_settings.file_format = "PNG"
            bpy.context.scene.render.filepath = cfg["preview"]
            try:
                bpy.context.scene.cycles.samples = int(cfg.get("samples", 16))
            except Exception:
                pass
            bpy.ops.render.render(write_still=True)
            log("preview", cfg["preview"])
        except Exception as exc:
            LOG["warnings"].append("preview render failed: %s" % exc)
            log("preview", "skipped; .blend is still valid")
    return LOG


def main():
    cfg_path = find_config()
    if not cfg_path:
        LOG["errors"].append("no config found; pass a config JSON path after --")
        flush_log(os.path.join(os.getcwd(), "blender_build_log.json"))
        return 2
    with open(cfg_path, "r", encoding="utf-8") as fh:
        cfg = json.load(fh)
    log_path = cfg.get("log") or os.path.join(os.path.dirname(os.path.abspath(cfg_path)),
                                              "blender_build_log.json")
    try:
        build(cfg)
    except Exception:
        LOG["errors"].append(traceback.format_exc())
    flush_log(log_path)
    print(json.dumps(LOG, ensure_ascii=False))
    return 1 if LOG["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
