# -*- coding: ascii -*-
"""Shared schema, validation and procedural geometry for image-to-3d-scene.

Pure standard library. All functions are deterministic and side-effect free
except load_scene / write_json. Runs on Python 3.7+ (C4D embedded Python).
"""

import json
import math
import os

SCHEMA = "i3d-scene/1.0"
PRIMITIVES = ("box", "plane", "cylinder", "sphere", "cone", "torus", "pyramid", "group")
LIGHT_TYPES = ("point", "directional", "spot", "area")
AXIS_COUNT = 3

DEFAULT_MATERIAL = {
    "id": "default",
    "name": "Default",
    "base_color": "#cccccc",
    "metallic": 0.0,
    "roughness": 0.7,
    "emissive": "#000000",
    "alpha": 1.0,
}

DEFAULT_CAMERA = {
    "position": [0.0, 1.6, 6.0],
    "target": [0.0, 1.0, 0.0],
    "fov_deg": 45.0,
    "up": [0.0, 1.0, 0.0],
}

DEFAULT_ENV = {
    "background": "#20242c",
    "ambient": 0.35,
    "floor": {"enabled": True, "color": "#8a8a86", "roughness": 0.85},
}


def clamp(v, lo, hi):
    return lo if v < lo else (hi if v > hi else v)


def hex_to_rgb(value, default=(0.8, 0.8, 0.8)):
    """Parse #rgb / #rrggbb into linear-ish float tuple. Case insensitive."""
    if not isinstance(value, str):
        return default
    s = value.strip().lstrip("#")
    try:
        if len(s) == 3:
            s = "".join(ch * 2 for ch in s)
        if len(s) != 6:
            return default
        return tuple(int(s[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
    except ValueError:
        return default


def rgb_to_hex(rgb):
    return "#%02x%02x%02x" % tuple(int(clamp(c, 0.0, 1.0) * 255 + 0.5) for c in rgb)


def vec3(value, default=(0.0, 0.0, 0.0)):
    if not isinstance(value, (list, tuple)) or len(value) != AXIS_COUNT:
        return list(default)
    out = []
    for item in value:
        try:
            out.append(float(item))
        except (TypeError, ValueError):
            out.append(float(default[len(out)]))
    return out


def quat_from_euler_deg(rx, ry, rz):
    """YXZ-free simple XYZ order, returns (x, y, z, w) normalized."""
    a = math.radians(rx) * 0.5
    b = math.radians(ry) * 0.5
    c = math.radians(rz) * 0.5
    sx, cx = math.sin(a), math.cos(a)
    sy, cy = math.sin(b), math.cos(b)
    sz, cz = math.sin(c), math.cos(c)
    x = sx * cy * cz + cx * sy * sz
    y = cx * sy * cz - sx * cy * sz
    z = cx * cy * sz + sx * sy * cz
    w = cx * cy * cz - sx * sy * sz
    n = math.sqrt(x * x + y * y + z * z + w * w) or 1.0
    return (x / n, y / n, z / n, w / n)


def to_blender_coords(p):
    """glTF/C4D Y-up right-handed -> Blender Z-up right-handed."""
    return [p[0], -p[2], p[1]]


def from_blender_coords(p):
    return [p[0], p[2], -p[1]]


def look_at_quat(eye, target, up=(0.0, 1.0, 0.0)):
    """Quaternion that rotates the -Z viewing axis onto target-eye."""
    ex, ey, ez = eye
    tx, ty, tz = target
    zx, zy, zz = ex - tx, ey - ty, ez - tz
    n = math.sqrt(zx * zx + zy * zy + zz * zz)
    if n < 1e-9:
        return (0.0, 0.0, 0.0, 1.0)
    zx, zy, zz = zx / n, zy / n, zz / n
    ux, uy, uz = up
    xx = uy * zz - uz * zy
    xy = uz * zx - ux * zz
    xz = ux * zy - uy * zx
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
        qw = 0.25 * s
        qx = (m21 - m12) / s
        qy = (m02 - m20) / s
        qz = (m10 - m01) / s
    elif m00 > m11 and m00 > m22:
        s = math.sqrt(1.0 + m00 - m11 - m22) * 2.0
        qw = (m21 - m12) / s
        qx = 0.25 * s
        qy = (m01 + m10) / s
        qz = (m02 + m20) / s
    elif m11 > m22:
        s = math.sqrt(1.0 + m11 - m00 - m22) * 2.0
        qw = (m02 - m20) / s
        qx = (m01 + m10) / s
        qy = 0.25 * s
        qz = (m12 + m21) / s
    else:
        s = math.sqrt(1.0 + m22 - m00 - m11) * 2.0
        qw = (m10 - m01) / s
        qx = (m02 + m20) / s
        qy = (m12 + m21) / s
        qz = 0.25 * s
    n = math.sqrt(qx * qx + qy * qy + qz * qz + qw * qw) or 1.0
    return (qx / n, qy / n, qz / n, qw / n)


# ---------------------------------------------------------------------------
# Procedural geometry. Returns (positions, normals, indices) in Y-up space,
# centered at the origin, sized by size=[w,h,d].
# ---------------------------------------------------------------------------

def primitive_mesh(kind, size=(1.0, 1.0, 1.0), segments=16):
    w, h, d = [max(0.001, float(v)) for v in vec3(size, (1.0, 1.0, 1.0))]
    n = int(clamp(segments, 3, 96))
    if kind == "group":
        return [], [], []
    if kind == "box":
        return _box(w, h, d)
    if kind == "plane":
        return _plane(w, d)
    if kind == "cylinder":
        return _cylinder(w, h, d, n)
    if kind == "cone":
        return _cone(w, h, d, n)
    if kind == "sphere":
        return _sphere(w, h, d, n)
    if kind == "torus":
        return _torus(w, h, d, n)
    if kind == "pyramid":
        return _pyramid(w, h, d)
    return _box(w, h, d)


def _box(w, h, d):
    x, y, z = w / 2.0, h / 2.0, d / 2.0
    faces = [
        ([(x, -y, z), (x, -y, -z), (x, y, -z), (x, y, z)], (1, 0, 0)),
        ([(-x, -y, -z), (-x, -y, z), (-x, y, z), (-x, y, -z)], (-1, 0, 0)),
        ([(-x, y, z), (x, y, z), (x, y, -z), (-x, y, -z)], (0, 1, 0)),
        ([(-x, -y, -z), (x, -y, -z), (x, -y, z), (-x, -y, z)], (0, -1, 0)),
        ([(-x, -y, z), (x, -y, z), (x, y, z), (-x, y, z)], (0, 0, 1)),
        ([(x, -y, -z), (-x, -y, -z), (-x, y, -z), (x, y, -z)], (0, 0, -1)),
    ]
    pos, nor, idx = [], [], []
    for quad, normal in faces:
        base = len(pos)
        for p in quad:
            pos.append(list(p))
            nor.append(list(normal))
        idx.extend([base, base + 1, base + 2, base, base + 2, base + 3])
    return pos, nor, idx


def _plane(w, d):
    x, z = w / 2.0, d / 2.0
    return ([[-x, 0, z], [x, 0, z], [x, 0, -z], [-x, 0, -z]],
            [[0, 1, 0]] * 4, [0, 1, 2, 0, 2, 3])


def _cylinder(w, h, d, n):
    rx, rz, y = w / 2.0, d / 2.0, h / 2.0
    pos, nor, idx = [], [], []
    for i in range(n + 1):
        a = 2.0 * math.pi * i / n
        cx, sz = math.cos(a), math.sin(a)
        pos.append([rx * cx, -y, rz * sz])
        nor.append([cx, 0.0, sz])
        pos.append([rx * cx, y, rz * sz])
        nor.append([cx, 0.0, sz])
    for i in range(n):
        b = 2 * i
        idx.extend([b, b + 1, b + 3, b, b + 3, b + 2])
    for sign, ny in ((1.0, 1.0), (-1.0, -1.0)):
        c = len(pos)
        pos.append([0.0, sign * y, 0.0]); nor.append([0.0, ny, 0.0])
        for i in range(n + 1):
            a = 2.0 * math.pi * i / n
            pos.append([rx * math.cos(a), sign * y, rz * math.sin(a)])
            nor.append([0.0, ny, 0.0])
        for i in range(n):
            if ny > 0:
                idx.extend([c, c + 1 + i, c + 2 + i])
            else:
                idx.extend([c, c + 2 + i, c + 1 + i])
    return pos, nor, idx


def _cone(w, h, d, n):
    rx, rz, y = w / 2.0, d / 2.0, h / 2.0
    pos, nor, idx = [], [], []
    for i in range(n + 1):
        a = 2.0 * math.pi * i / n
        cx, sz = math.cos(a), math.sin(a)
        pos.append([rx * cx, -y, rz * sz]); nor.append([cx, 0.0, sz])
        pos.append([0.0, y, 0.0]); nor.append([cx, 0.0, sz])
    for i in range(n):
        b = 2 * i
        idx.extend([b, b + 1, b + 3])
    c = len(pos)
    pos.append([0.0, -y, 0.0]); nor.append([0.0, -1.0, 0.0])
    for i in range(n + 1):
        a = 2.0 * math.pi * i / n
        pos.append([rx * math.cos(a), -y, rz * math.sin(a)])
        nor.append([0.0, -1.0, 0.0])
    for i in range(n):
        idx.extend([c, c + 2 + i, c + 1 + i])
    return pos, nor, idx


def _sphere(w, h, d, n):
    rx, ry, rz = w / 2.0, h / 2.0, d / 2.0
    rings = max(4, n // 2)
    pos, nor, idx = [], [], []
    for j in range(rings + 1):
        phi = math.pi * j / rings
        sp, cp = math.sin(phi), math.cos(phi)
        for i in range(n + 1):
            theta = 2.0 * math.pi * i / n
            st, ct = math.sin(theta), math.cos(theta)
            nx, ny, nz = sp * ct, cp, sp * st
            pos.append([rx * nx, ry * ny, rz * nz])
            nor.append([nx, ny, nz])
    stride = n + 1
    for j in range(rings):
        for i in range(n):
            a = j * stride + i
            b = a + stride
            idx.extend([a, b, a + 1, a + 1, b, b + 1])
    return pos, nor, idx


def _torus(w, h, d, n):
    R = w / 2.0
    r = min(h, d) / 4.0
    m = max(6, n // 2)
    pos, nor, idx = [], [], []
    for i in range(n + 1):
        u = 2.0 * math.pi * i / n
        cu, su = math.cos(u), math.sin(u)
        for j in range(m + 1):
            v = 2.0 * math.pi * j / m
            cv, sv = math.cos(v), math.sin(v)
            nx, ny, nz = cv * cu, sv, cv * su
            pos.append([(R + r * cv) * cu, r * sv, (R + r * cv) * su])
            nor.append([nx, ny, nz])
    stride = m + 1
    for i in range(n):
        for j in range(m):
            a = i * stride + j
            b = a + stride
            idx.extend([a, b, a + 1, a + 1, b, b + 1])
    return pos, nor, idx


def _pyramid(w, h, d):
    x, y, z = w / 2.0, h / 2.0, d / 2.0
    apex = [0.0, y, 0.0]
    corners = [[-x, -y, z], [x, -y, z], [x, -y, -z], [-x, -y, -z]]
    pos, nor, idx = [], [], []
    for i in range(4):
        a, b = corners[i], corners[(i + 1) % 4]
        tri = [a, b, apex]
        u = [b[k] - a[k] for k in range(3)]
        v = [apex[k] - a[k] for k in range(3)]
        nn = [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]]
        ln = math.sqrt(sum(c * c for c in nn)) or 1.0
        nn = [c / ln for c in nn]
        base = len(pos)
        for p in tri:
            pos.append(list(p)); nor.append(list(nn))
        idx.extend([base, base + 1, base + 2])
    base = len(pos)
    for p in corners:
        pos.append(list(p)); nor.append([0.0, -1.0, 0.0])
    idx.extend([base, base + 2, base + 1, base, base + 3, base + 2])
    return pos, nor, idx


# ---------------------------------------------------------------------------
# Validation / normalization. Pure function: returns (scene, errors, warnings).
# ---------------------------------------------------------------------------

def _num(value, default, lo, hi, label, errors):
    try:
        v = float(value)
    except (TypeError, ValueError):
        errors.append("%s: not a number, using default %s" % (label, default))
        return float(default)
    if not (lo <= v <= hi):
        errors.append("%s: %s out of range [%s, %s], clamped" % (label, v, lo, hi))
    return float(clamp(v, lo, hi))


def normalize_scene(raw):
    """Validate and fill defaults. Never raises on bad input; returns errors."""
    errors, warnings = [], []
    if not isinstance(raw, dict):
        return None, ["scene root must be a JSON object"], []
    s = json.loads(json.dumps(raw))
    s["schema"] = SCHEMA
    meta = s.setdefault("meta", {})
    meta.setdefault("name", "Untitled scene")
    meta.setdefault("source_image", "")
    meta.setdefault("unit", "m")
    if meta["unit"] != "m":
        warnings.append("meta.unit '%s' is not 'm'; values are interpreted as meters" % meta["unit"])

    photo = s.setdefault("photo", {})
    photo.setdefault("width", 0)
    photo.setdefault("height", 0)
    photo.setdefault("palette", [])
    photo.setdefault("confidence", 0.0)
    photo["confidence"] = _num(photo["confidence"], 0.0, 0.0, 1.0, "photo.confidence", errors)

    cam = s.setdefault("camera", {})
    for key, val in DEFAULT_CAMERA.items():
        cam.setdefault(key, val)
    cam["position"] = vec3(cam["position"], DEFAULT_CAMERA["position"])
    cam["target"] = vec3(cam["target"], DEFAULT_CAMERA["target"])
    cam["up"] = vec3(cam["up"], DEFAULT_CAMERA["up"])
    cam["fov_deg"] = _num(cam["fov_deg"], 45.0, 5.0, 140.0, "camera.fov_deg", errors)

    env = s.setdefault("environment", {})
    for key, val in DEFAULT_ENV.items():
        if key == "floor":
            fl = env.setdefault("floor", {})
            for fk, fv in val.items():
                fl.setdefault(fk, fv)
        else:
            env.setdefault(key, val)
    env["ambient"] = _num(env["ambient"], 0.35, 0.0, 2.0, "environment.ambient", errors)

    mats = s.setdefault("materials", [])
    if not isinstance(mats, list):
        errors.append("materials: must be a list")
        mats = []
        s["materials"] = mats
    seen_ids = set()
    for i, m in enumerate(mats):
        if not isinstance(m, dict):
            errors.append("materials[%d]: not an object, dropped" % i)
            mats[i] = dict(DEFAULT_MATERIAL, id="dropped_%d" % i)
            continue
        for key, val in DEFAULT_MATERIAL.items():
            m.setdefault(key, val)
        if not m["id"]:
            m["id"] = "mat_%02d" % i
        if m["id"] in seen_ids:
            errors.append("materials: duplicate id '%s'" % m["id"])
            m["id"] = "%s_%d" % (m["id"], i)
        seen_ids.add(m["id"])
        m["metallic"] = _num(m["metallic"], 0.0, 0.0, 1.0, "material.metallic", errors)
        m["roughness"] = _num(m["roughness"], 0.7, 0.0, 1.0, "material.roughness", errors)
        m["alpha"] = _num(m["alpha"], 1.0, 0.0, 1.0, "material.alpha", errors)
    if not mats:
        mats.append(dict(DEFAULT_MATERIAL))

    objs = s.setdefault("objects", [])
    if not isinstance(objs, list):
        errors.append("objects: must be a list")
        objs = []
        s["objects"] = objs
    obj_ids = set()
    for i, o in enumerate(objs):
        if not isinstance(o, dict):
            errors.append("objects[%d]: not an object, dropped" % i)
            objs[i] = {"id": "dropped_%d" % i, "primitive": "group", "name": "dropped"}
            o = objs[i]
        o.setdefault("id", "obj_%02d" % i)
        o.setdefault("name", o["id"])
        o.setdefault("parent", None)
        o.setdefault("primitive", "box")
        o.setdefault("size", [1, 1, 1])
        o.setdefault("position", [0, 0, 0])
        o.setdefault("rotation_deg", [0, 0, 0])
        o.setdefault("scale", [1, 1, 1])
        o.setdefault("material", mats[0]["id"])
        o.setdefault("segments", 16)
        o.setdefault("depth", 0.5)
        o.setdefault("confidence", 0.5)
        if o["id"] in obj_ids:
            errors.append("objects: duplicate id '%s'" % o["id"])
            o["id"] = "%s_%d" % (o["id"], i)
        obj_ids.add(o["id"])
        if o["primitive"] not in PRIMITIVES:
            errors.append("objects[%d].primitive: '%s' unknown, using box" % (i, o["primitive"]))
            o["primitive"] = "box"
        o["size"] = vec3(o["size"], (1, 1, 1))
        o["size"] = [_num(v, 1.0, 0.001, 1000.0, "objects[%d].size" % i, errors) for v in o["size"]]
        o["position"] = vec3(o["position"])
        o["rotation_deg"] = vec3(o["rotation_deg"])
        o["scale"] = vec3(o["scale"], (1, 1, 1))
        o["depth"] = _num(o["depth"], 0.5, 0.0, 1.0, "objects[%d].depth" % i, errors)
        o["confidence"] = _num(o["confidence"], 0.5, 0.0, 1.0, "objects[%d].confidence" % i, errors)
        o["segments"] = int(_num(o["segments"], 16, 3, 96, "objects[%d].segments" % i, errors))
        sb = o.get("screen_box")
        if sb is not None:
            if not (isinstance(sb, list) and len(sb) == 4):
                errors.append("objects[%d].screen_box: needs 4 numbers, ignored" % i)
                o.pop("screen_box")
            else:
                o["screen_box"] = [_num(v, 0.0, 0.0, 1.0, "screen_box", errors) for v in sb]
                if o["screen_box"][2] <= o["screen_box"][0] or o["screen_box"][3] <= o["screen_box"][1]:
                    warnings.append("objects[%d].screen_box: degenerate box" % i)
        if o["material"] not in seen_ids:
            errors.append("objects[%d].material: '%s' not found, using '%s'" % (i, o["material"], mats[0]["id"]))
            o["material"] = mats[0]["id"]
    for i, o in enumerate(objs):
        p = o.get("parent")
        if p is not None and p not in obj_ids:
            errors.append("objects[%d].parent: '%s' not found, detached" % (i, p))
            o["parent"] = None
    _check_parent_cycles(objs, errors)

    lights = s.setdefault("lights", [])
    if not isinstance(lights, list):
        errors.append("lights: must be a list")
        lights = []
        s["lights"] = lights
    for i, l in enumerate(lights):
        if not isinstance(l, dict):
            lights[i] = {"id": "light_%02d" % i, "type": "point"}
            l = lights[i]
        l.setdefault("id", "light_%02d" % i)
        l.setdefault("name", l["id"])
        l.setdefault("type", "point")
        l.setdefault("position", [3, 4, 3])
        l.setdefault("target", [0, 0, 0])
        l.setdefault("color", "#ffffff")
        l.setdefault("energy", 500.0)
        l.setdefault("size", [1.0, 1.0])
        if l["type"] not in LIGHT_TYPES:
            errors.append("lights[%d].type: '%s' unknown, using point" % (i, l["type"]))
            l["type"] = "point"
        l["position"] = vec3(l["position"])
        l["target"] = vec3(l["target"])
        l["energy"] = _num(l["energy"], 500.0, 0.0, 100000.0, "lights[%d].energy" % i, errors)
    if not objs:
        warnings.append("scene has no objects; output will only contain environment and camera")
    if not lights:
        warnings.append("scene has no lights; preview will be lit by ambient only")
    return s, errors, warnings


def _check_parent_cycles(objs, errors):
    by_id = dict((o["id"], o) for o in objs)
    for o in objs:
        seen = set()
        cur = o
        while cur is not None and cur.get("parent") is not None:
            if cur["id"] in seen:
                errors.append("objects: parent cycle at '%s', detached" % o["id"])
                o["parent"] = None
                break
            seen.add(cur["id"])
            cur = by_id.get(cur["parent"])


def load_scene(path):
    with open(path, "r", encoding="utf-8") as fh:
        raw = json.load(fh)
    return normalize_scene(raw)


def write_json(path, data):
    parent = os.path.dirname(os.path.abspath(path))
    if parent and not os.path.isdir(parent):
        os.makedirs(parent)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
    return path


def scene_stats(scene):
    counts = {}
    for o in scene["objects"]:
        counts[o["primitive"]] = counts.get(o["primitive"], 0) + 1
    return {
        "objects": len(scene["objects"]),
        "primitives": counts,
        "materials": len(scene["materials"]),
        "lights": len(scene["lights"]),
        "has_camera": bool(scene.get("camera")),
        "avg_confidence": round(sum(o.get("confidence", 0.0) for o in scene["objects"]) /
                                max(1, len(scene["objects"])), 3),
    }


def selftest():
    """Deterministic checks for validation, geometry and math. Returns list of failures."""
    fails = []

    def check(name, cond):
        if not cond:
            fails.append(name)

    s, errs, _ = normalize_scene({})
    check("empty scene normalizes", s is not None and len(s["materials"]) == 1)
    check("empty scene has no errors", errs == [])

    bad = {"objects": [{"id": "a", "primitive": "nope", "material": "missing", "size": [0, 1, 2]},
                       {"id": "a", "parent": "ghost"}],
           "camera": {"fov_deg": 999},
           "lights": [{"type": "laser"}]}
    s2, errs2, _ = normalize_scene(bad)
    check("bad primitive reported", any("primitive" in e for e in errs2))
    check("missing material reported", any("material" in e for e in errs2))
    check("duplicate id reported", any("duplicate id" in e for e in errs2))
    check("fov clamped", s2["camera"]["fov_deg"] == 140.0)
    check("bad light type reported", any("lights[0].type" in e for e in errs2))
    check("size clamped positive", all(v >= 0.001 for v in s2["objects"][0]["size"]))

    for kind in PRIMITIVES:
        p, n, idx = primitive_mesh(kind, [1, 2, 3], 8)
        if kind == "group":
            check("group is empty", not p and not idx)
            continue
        check(kind + " has positions", len(p) > 0)
        check(kind + " normals match", len(n) == len(p))
        check(kind + " indices valid", len(idx) > 0 and max(idx) < len(p))
        check(kind + " finite coords", all(math.isfinite(c) for v in p for c in v))

    q = quat_from_euler_deg(30, 45, 60)
    check("quaternion normalized", abs(sum(c * c for c in q) - 1.0) < 1e-9)
    p = [1.25, -3.5, 7.0]
    check("coord roundtrip", all(abs(a - b) < 1e-9 for a, b in zip(from_blender_coords(to_blender_coords(p)), p)))
    check("hex parse", hex_to_rgb("#ff0000") == (1.0, 0.0, 0.0))
    check("hex fallback", hex_to_rgb("nonsense") == (0.8, 0.8, 0.8))
    check("look_at quat normalized", abs(sum(c * c for c in look_at_quat([0, 1, 6], [0, 1, 0])) - 1.0) < 1e-9)
    return fails
