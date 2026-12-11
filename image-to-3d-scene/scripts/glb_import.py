# -*- coding: ascii -*-
"""Read mesh data from a .glb file with the standard library only.

Used by bake.py to replace a parametric primitive with an externally
generated mesh (AI 3D asset, scanned mesh, downloaded model). Only geometry
and triangle indices are imported; transforms, materials and hierarchy stay
under scene.json control.
"""

import json
import math
import os
import struct

COMPONENTS = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}
FORMATS = {5120: "b", 5121: "B", 5122: "h", 5123: "H", 5125: "I", 5126: "f"}


def _read_glb(path):
    with open(path, "rb") as fh:
        raw = fh.read()
    if len(raw) < 20:
        raise ValueError("file too short for GLB: %s" % path)
    magic, version, length = struct.unpack_from("<4sII", raw, 0)
    if magic != b"glTF":
        raise ValueError("not a GLB file: %s" % path)
    if version != 2:
        raise ValueError("unsupported GLB version %s" % version)
    pos, doc, blob = 12, None, b""
    while pos + 8 <= len(raw):
        clen, ctype = struct.unpack_from("<I4s", raw, pos)
        pos += 8
        if pos + clen > len(raw):
            break
        data = raw[pos:pos + clen]
        pos += clen
        if ctype == b"JSON":
            doc = json.loads(data.decode("utf-8").rstrip(" "))
        elif ctype == b"BIN\0":
            blob = data
    if doc is None:
        raise ValueError("GLB has no JSON chunk: %s" % path)
    return doc, blob


def _accessor(doc, blob, index):
    acc = doc["accessors"][index]
    view = doc["bufferViews"][acc["bufferView"]]
    comps = COMPONENTS[acc["type"]]
    fmt = FORMATS[acc["componentType"]]
    size = struct.calcsize(fmt)
    stride = view.get("byteStride") or size * comps
    offset = view.get("byteOffset", 0) + acc.get("byteOffset", 0)
    out = []
    for i in range(acc["count"]):
        base = offset + i * stride
        vals = struct.unpack_from("<%d%s" % (comps, fmt), blob, base)
        out.append(list(vals) if comps > 1 else vals[0])
    return out


def load_mesh(path, mesh_index=0, primitive_index=0):
    """Return (vertices, faces) in the GLB's own coordinate space."""
    doc, blob = _read_glb(path)
    meshes = doc.get("meshes", [])
    if not meshes:
        raise ValueError("GLB has no meshes: %s" % path)
    mesh = meshes[min(mesh_index, len(meshes) - 1)]
    prims = mesh.get("primitives", [])
    if not prims:
        raise ValueError("mesh has no primitives: %s" % path)
    prim = prims[min(primitive_index, len(prims) - 1)]
    attributes = prim.get("attributes", {})
    if "POSITION" not in attributes:
        raise ValueError("primitive has no POSITION attribute: %s" % path)
    vertices = _accessor(doc, blob, attributes["POSITION"])
    if "indices" in prim:
        idx = _accessor(doc, blob, prim["indices"])
    else:
        idx = list(range(len(vertices)))
    faces = []
    for i in range(0, len(idx) - 2, 3):
        faces.append([idx[i], idx[i + 1], idx[i + 2]])
    return vertices, faces


def bounds(vertices):
    if not vertices:
        return [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]
    lo = [min(v[i] for v in vertices) for i in range(3)]
    hi = [max(v[i] for v in vertices) for i in range(3)]
    return lo, hi


def fit_to_size(vertices, size, preserve_aspect=True):
    """Scale to the requested box and center at the origin. Never stretches
    below 1e-6; keeps proportions by default so imported assets do not warp."""
    lo, hi = bounds(vertices)
    extent = [max(1e-6, hi[i] - lo[i]) for i in range(3)]
    center = [(hi[i] + lo[i]) / 2.0 for i in range(3)]
    ratios = [size[i] / extent[i] for i in range(3)]
    scale = min(ratios) if preserve_aspect else 1.0
    out = []
    for v in vertices:
        out.append([(v[i] - center[i]) * scale for i in range(3)])
    return out


def face_normals(vertices, faces):
    normals = [[0.0, 0.0, 0.0] for _ in vertices]
    for f in faces:
        if len(f) < 3:
            continue
        a, b, c = vertices[f[0]], vertices[f[1]], vertices[f[2]]
        u = [b[i] - a[i] for i in range(3)]
        v = [c[i] - a[i] for i in range(3)]
        n = [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2],
             u[0] * v[1] - u[1] * v[0]]
        length = math.sqrt(sum(x * x for x in n)) or 1.0
        n = [x / length for x in n]
        for vi in f[:3]:
            if 0 <= vi < len(normals):
                for k in range(3):
                    normals[vi][k] += n[k]
    for n in normals:
        length = math.sqrt(sum(x * x for x in n)) or 1.0
        for k in range(3):
            n[k] /= length
    return normals
