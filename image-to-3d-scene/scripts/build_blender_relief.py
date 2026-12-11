# -*- coding: ascii -*-
"""Run INSIDE Blender: build a 2.5D relief plate from relief_config.json.

The original image becomes the color map; depth.png drives a Displace
modifier on a subdivided grid. Front view matches the reference, the side
view is a shell. Use real glb assets when volume is required.

Usage:
  blender -b --python build_blender_relief.py -- relief_config.json
"""

import json
import math
import os
import sys
import traceback

LOG = {"steps": [], "errors": [], "warnings": [], "output": None}


def log(step, detail=""):
    LOG["steps"].append({"step": step, "detail": str(detail)})


def flush(path):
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
    cand = os.path.join(here, "relief_config.json")
    return cand if os.path.isfile(cand) else None


def build(cfg):
    import bpy

    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)

    w = float(cfg.get("width", 4.0))
    h = float(cfg.get("height", 4.0))
    xs = max(8, int(cfg.get("x_subdivisions", 140)))
    ys = max(8, int(cfg.get("y_subdivisions", 200)))

    bpy.ops.mesh.primitive_grid_add(x_subdivisions=xs, y_subdivisions=ys,
                                    size=1.0, calc_uvs=True, location=(0, 0, 0))
    plate = bpy.context.active_object
    plate.name = "ReliefPlate"
    plate.scale = (w, h, 1.0)
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    log("plate", "%dx%d grid scaled to %.2f x %.2f m" % (xs, ys, w, h))

    depth_img = bpy.data.images.load(cfg["depth"])
    tex = bpy.data.textures.new("relief_depth", type="IMAGE")
    tex.image = depth_img
    mod = plate.modifiers.new("relief_disp", "DISPLACE")
    mod.texture = tex
    mod.strength = float(cfg.get("strength", 0.6))
    mod.mid_level = 0.5
    mod.texture_coords = "UV"
    mod.direction = "NORMAL"
    log("displace", "strength %.2f" % mod.strength)

    mat = bpy.data.materials.new("relief_color")
    mat.use_nodes = True
    bsdf = next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
    if bsdf is None:
        LOG["warnings"].append("Principled BSDF not found; image material skipped")
    else:
        img = bpy.data.images.load(cfg["image"])
        texnode = mat.node_tree.nodes.new("ShaderNodeTexImage")
        texnode.image = img
        texnode.location = (-400, 200)
        mat.node_tree.links.new(texnode.outputs["Color"], bsdf.inputs["Base Color"])
        bsdf.inputs["Roughness"].default_value = 0.85
        bsdf.inputs["Metallic"].default_value = 0.0
    plate.data.materials.append(mat)
    log("material", cfg["image"])

    cam_data = bpy.data.cameras.new("ReliefCamera")
    cam_data.angle = math.radians(42.0)
    cam = bpy.data.objects.new("ReliefCamera", cam_data)
    bpy.context.collection.objects.link(cam)
    dist = max(w / 2.0 / math.tan(math.radians(21.0)), h / 2.0 / math.tan(math.radians(21.0))) * 1.12
    cam.location = (0.0, 0.0, dist)
    cam.rotation_euler = (0.0, 0.0, 0.0)
    bpy.context.scene.camera = cam
    log("camera", "z=%.2f" % dist)

    world = bpy.context.scene.world
    if world is None:
        world = bpy.data.worlds.new("ReliefWorld")
        bpy.context.scene.world = world
    world.use_nodes = True
    bg = world.node_tree.nodes.get("Background") if world.node_tree else None
    if bg is not None:
        bg.inputs[0].default_value = (0.08, 0.09, 0.11, 1.0)
        bg.inputs[1].default_value = 1.0

    light_data = bpy.data.lights.new("KeyLight", type="AREA")
    light_data.energy = 700.0
    light_data.size = 6.0
    key = bpy.data.objects.new("KeyLight", light_data)
    bpy.context.collection.objects.link(key)
    key.location = (-w * 0.5, h * 0.4, dist * 0.8)
    from mathutils import Vector
    d = Vector((0, 0, 0)) - Vector(key.location)
    key.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()
    log("light", "area 700W")

    scene = bpy.context.scene
    scene.render.resolution_x = 900
    scene.render.resolution_y = int(round(900 / max(0.1, w / h)))
    scene.render.resolution_percentage = 100
    try:
        scene.render.engine = "BLENDER_EEVEE_NEXT"
    except Exception:
        try:
            scene.render.engine = "BLENDER_EEVEE"
        except Exception:
            LOG["warnings"].append("Eevee unavailable; using default engine")

    out = cfg["out"]
    parent = os.path.dirname(os.path.abspath(out))
    if parent and not os.path.isdir(parent):
        os.makedirs(parent)
    bpy.ops.wm.save_as_mainfile(filepath=out)
    LOG["output"] = {"path": out, "exists": os.path.isfile(out),
                     "size": os.path.getsize(out) if os.path.isfile(out) else 0}
    log("save", LOG["output"])

    if cfg.get("preview"):
        try:
            scene.render.image_settings.file_format = "PNG"
            scene.render.filepath = cfg["preview"]
            bpy.ops.render.render(write_still=True)
            log("preview", cfg["preview"])
        except Exception as exc:
            LOG["warnings"].append("preview render failed: %s" % exc)
    return LOG


def main():
    path = find_config()
    if not path:
        LOG["errors"].append("relief_config.json not found")
        flush(os.path.join(os.getcwd(), "relief_build_log.json"))
        return 2
    with open(path, "r", encoding="utf-8") as fh:
        cfg = json.load(fh)
    try:
        build(cfg)
    except Exception:
        LOG["errors"].append(traceback.format_exc())
    flush(cfg.get("log") or os.path.join(os.path.dirname(path), "relief_build_log.json"))
    print(json.dumps({k: LOG[k] for k in ("errors", "warnings", "output")}, ensure_ascii=False))
    return 1 if LOG["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
