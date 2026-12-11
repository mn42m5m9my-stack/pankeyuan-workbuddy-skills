# -*- coding: ascii -*-
"""Run INSIDE Cinema 4D (Script Manager, or c4dpy.exe) to build a native .c4d.

Reads a baked_scene.json file. Intentionally uses only long-stable C4D Python
APIs: PolygonObject, MakeTag, BaseMaterial, SaveDocument. No primitive
parameter IDs, no version-specific node APIs.

Config resolution order:
  1. sys.argv[1] (path to a config JSON)
  2. c4d_build_config.json next to this script
Config keys: scene (absolute path), out (absolute .c4d path), log (optional)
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
    if len(sys.argv) > 1 and os.path.isfile(sys.argv[1]):
        return sys.argv[1]
    here = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.getcwd()
    cand = os.path.join(here, "c4d_build_config.json")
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


def look_at_euler(eye, target):
    """Euler angles that rotate the -Z axis onto target-eye (approximate HPB)."""
    d = [target[i] - eye[i] for i in range(3)]
    n = math.sqrt(sum(c * c for c in d))
    if n < 1e-9:
        return (0.0, 0.0, 0.0)
    d = [c / n for c in d]
    yaw = math.atan2(-d[0], -d[2])
    pitch = math.atan2(d[1], -d[2])
    LOG["warnings"].append("camera/light aim uses Euler approximation; fine-tune in C4D if needed")
    return (pitch, yaw, 0.0)


def set_transform(obj, baked_obj, c4d):
    pos = baked_obj["position"]
    rot = [math.radians(v) for v in baked_obj["rotation_deg"]]
    scl = baked_obj["scale"]
    # Relative transforms preserve authored parent hierarchy.
    if hasattr(obj, "SetRelPos"):
        obj.SetRelPos(c4d.Vector(pos[0], pos[1], pos[2]))
        obj.SetRelRot(c4d.Vector(rot[0], rot[1], rot[2]))
        obj.SetRelScale(c4d.Vector(scl[0], scl[1], scl[2]))
    else:
        obj.SetAbsPos(c4d.Vector(pos[0], pos[1], pos[2]))
        LOG["warnings"].append("SetRel* missing; used absolute transforms, hierarchy may flatten")


def build(cfg):
    import c4d
    from c4d import documents

    with open(cfg["scene"], "r", encoding="utf-8") as fh:
        baked = json.load(fh)
    log("loaded baked scene", "%d objects" % len(baked["objects"]))
    doc = documents.BaseDocument()

    mat_map = {}
    for m in baked["materials"]:
        mat = c4d.BaseMaterial(c4d.Mmaterial)
        mat.SetName(m["id"])
        r, g, b = rgb(m.get("base_color"))
        try:
            mat[c4d.MATERIAL_COLOR_COLOR] = c4d.Vector(r, g, b)
        except Exception as exc:
            LOG["warnings"].append("material color not set for %s: %s" % (m["id"], exc))
        doc.InsertMaterial(mat)
        mat_map[m["id"]] = mat
    log("materials", len(mat_map))

    obj_map = {}
    for o in baked["objects"]:
        verts, faces = o["vertices"], o["faces"]
        if not verts:
            null = c4d.BaseObject(c4d.Onull)
            null.SetName(o["name"])
            doc.InsertObject(null, obj_map.get(o.get("parent")))
            set_transform(null, o, c4d)
            obj_map[o["id"]] = null
            continue
        po = c4d.PolygonObject(len(verts), len(faces))
        po.SetName(o["name"])
        for i, p in enumerate(verts):
            po.SetPoint(i, c4d.Vector(p[0], p[1], p[2]))
        for i, f in enumerate(faces):
            po.SetPolygon(i, c4d.CPolygon(f[0], f[1], f[2], f[2]))
        if hasattr(c4d, "MSG_UPDATE"):
            po.Message(c4d.MSG_UPDATE)
        tag = po.MakeTag(c4d.Ttexture)
        if tag is not None and o["material"] in mat_map:
            tag.SetMaterial(mat_map[o["material"]])
        doc.InsertObject(po, obj_map.get(o.get("parent")))
        set_transform(po, o, c4d)
        obj_map[o["id"]] = po
    log("objects", len(obj_map))

    for l in baked["lights"]:
        lo = c4d.BaseObject(c4d.Olight)
        lo.SetName(l["name"])
        doc.InsertObject(lo)
        p = l["position"]
        lo.SetAbsPos(c4d.Vector(p[0], p[1], p[2]))
        lo.SetAbsRot(c4d.Vector(*look_at_euler(p, l["target"])))
        brightness = getattr(c4d, "LIGHT_BRIGHTNESS", None)
        if brightness is not None:
            try:
                lo[brightness] = float(l["energy"]) / 500.0
            except Exception:
                LOG["warnings"].append("light brightness parameter not writable; left at default")
    log("lights", len(baked["lights"]))

    cam = baked["camera"]
    co = c4d.BaseObject(c4d.Ocamera)
    co.SetName("Reference camera")
    doc.InsertObject(co)
    co.SetAbsPos(c4d.Vector(*cam["position"]))
    co.SetAbsRot(c4d.Vector(*look_at_euler(cam["position"], cam["target"])))
    try:
        bd = doc.GetRenderBaseDraw()
        if bd is not None and hasattr(bd, "SetSceneCamera"):
            bd.SetSceneCamera(co)
    except Exception as exc:
        LOG["warnings"].append("active camera not set: %s" % exc)
    log("camera", cam["position"])

    if hasattr(documents, "InsertBaseDocument"):
        try:
            documents.InsertBaseDocument(doc)
            log("inserted into GUI document list")
        except Exception as exc:
            LOG["warnings"].append("InsertBaseDocument failed: %s" % exc)

    fmt = getattr(c4d, "FORMAT_C4DEXPORT", 0)
    flag = getattr(c4d, "SAVEDOCUMENTFLAGS_0", 0)
    out = cfg["out"]
    parent = os.path.dirname(os.path.abspath(out))
    if parent and not os.path.isdir(parent):
        os.makedirs(parent)
    ok = documents.SaveDocument(doc, out, flag, fmt)
    LOG["output"] = {"path": out, "returned": bool(ok),
                     "exists": os.path.isfile(out),
                     "size": os.path.getsize(out) if os.path.isfile(out) else 0}
    log("SaveDocument", LOG["output"])
    return LOG


def main():
    cfg_path = find_config()
    if not cfg_path:
        LOG["errors"].append("no config found; pass a config JSON path as argv[1]")
        flush_log(os.path.join(os.getcwd(), "c4d_build_log.json"))
        return 2
    with open(cfg_path, "r", encoding="utf-8") as fh:
        cfg = json.load(fh)
    log_path = cfg.get("log") or os.path.join(os.path.dirname(os.path.abspath(cfg_path)),
                                              "c4d_build_log.json")
    try:
        build(cfg)
    except Exception:
        LOG["errors"].append(traceback.format_exc())
    flush_log(log_path)
    print(json.dumps(LOG, ensure_ascii=False))
    return 1 if LOG["errors"] else 0


def _exit_batch_only(rc):
    """c4dpy keeps a message loop alive after the script finishes.

    Hard-exit only under c4dpy. Under the GUI Script Manager a hard exit would
    terminate Cinema 4D and discard unsaved user work, so never do it there.
    """
    name = os.path.basename(sys.executable or "").lower()
    if "c4dpy" in name:
        os._exit(rc)


if __name__ == "__main__":
    code = main()
    _exit_batch_only(code)
    sys.exit(code)
