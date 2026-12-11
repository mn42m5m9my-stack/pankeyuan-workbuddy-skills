# -*- coding: ascii -*-
"""Tencent Hunyuan 3D client: image -> real 3D mesh (.glb/.obj), stdlib only.

API facts taken from the official docs (verified 2026-11-09):
  host     ai3d.tencentcloudapi.com
  actions  SubmitHunyuanTo3DProJob / QueryHunyuanTo3DProJob
  version  2025-05-13
  region   required, e.g. ap-guangzhou
  input    ImageBase64 <= 6MB before encoding, side 128..5000, jpg/png/jpeg/webp
  output   JobId -> Status WAIT/RUN/FAIL/DONE -> ResultFile3Ds[].Url (24h valid)

Credentials are read from --secret-id/--secret-key, then
TENCENTCLOUD_SECRET_ID / TENCENTCLOUD_SECRET_KEY, then hunyuan3d_config.json
next to this script. Without credentials the tool exits with code 2 and never
pretends to have generated anything.

Input guidance from the docs: single object, simple background, subject over
50% of the frame, no text or blended colors. Scene images with many subjects
should be cropped per subject first (see scene_to_3d.py).
"""

import argparse
import base64
import hashlib
import hmac
import json
import os
import shutil
import sys
import time
import urllib.request
import zipfile

HOST = "ai3d.tencentcloudapi.com"
SERVICE = "ai3d"
VERSION = "2025-05-13"
DEFAULT_REGION = "ap-guangzhou"
CONFIG_NAME = "hunyuan3d_config.json"
MAX_IMAGE_BYTES = 6 * 1024 * 1024


def _load_config():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), CONFIG_NAME)
    if os.path.isfile(path):
        try:
            with open(path, "r", encoding="utf-8") as fh:
                return json.load(fh)
        except Exception:
            return {}
    return {}


def resolve_credentials(secret_id=None, secret_key=None):
    cfg = _load_config()
    sid = (secret_id or os.environ.get("TENCENTCLOUD_SECRET_ID")
           or os.environ.get("TENCENT_SECRET_ID") or cfg.get("secret_id"))
    skey = (secret_key or os.environ.get("TENCENTCLOUD_SECRET_KEY")
            or os.environ.get("TENCENT_SECRET_KEY") or cfg.get("secret_key"))
    region = (os.environ.get("TENCENTCLOUD_REGION") or cfg.get("region")
              or DEFAULT_REGION)
    return sid, skey, region


def sign(secret_id, secret_key, action, payload, region, timestamp=None):
    """TC3-HMAC-SHA256. Returns (headers, canonical_request, string_to_sign)."""
    ts = int(timestamp if timestamp is not None else time.time())
    date = time.strftime("%Y-%m-%d", time.gmtime(ts))
    content_type = "application/json; charset=utf-8"
    canonical_headers = ("content-type:%s\nhost:%s\nx-tc-action:%s\n"
                         % (content_type, HOST, action.lower()))
    signed_headers = "content-type;host;x-tc-action"
    hashed_payload = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    canonical_request = "\n".join(["POST", "/", "", canonical_headers,
                                   signed_headers, hashed_payload])
    credential_scope = "%s/%s/tc3_request" % (date, SERVICE)
    string_to_sign = "\n".join([
        "TC3-HMAC-SHA256", str(ts), credential_scope,
        hashlib.sha256(canonical_request.encode("utf-8")).hexdigest()])

    def _hmac(key, msg):
        return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()

    secret_date = _hmac(("TC3" + secret_key).encode("utf-8"), date)
    secret_service = _hmac(secret_date, SERVICE)
    secret_signing = _hmac(secret_service, "tc3_request")
    signature = hmac.new(secret_signing, string_to_sign.encode("utf-8"),
                         hashlib.sha256).hexdigest()
    authorization = ("TC3-HMAC-SHA256 Credential=%s/%s, SignedHeaders=%s, Signature=%s"
                     % (secret_id, credential_scope, signed_headers, signature))
    headers = {
        "Authorization": authorization,
        "Content-Type": content_type,
        "Host": HOST,
        "X-TC-Action": action,
        "X-TC-Version": VERSION,
        "X-TC-Timestamp": str(ts),
        "X-TC-Region": region,
    }
    return headers, canonical_request, string_to_sign


def call(secret_id, secret_key, action, body, region, timeout=60):
    payload = json.dumps(body, ensure_ascii=False, separators=(",", ":"))
    headers, _, _ = sign(secret_id, secret_key, action, payload, region)
    req = urllib.request.Request("https://" + HOST, data=payload.encode("utf-8"),
                                 headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if "Error" in data.get("Response", {}):
        err = data["Response"]["Error"]
        raise RuntimeError("%s: %s" % (err.get("Code"), err.get("Message")))
    return data["Response"]


def build_submit_body(image_path=None, prompt=None, model="3.0", pbr=True,
                      face_count=200000, generate_type="Normal", result_format=None):
    if bool(image_path) == bool(prompt):
        raise ValueError("provide exactly one of image_path or prompt")
    body = {"Model": model, "EnablePBR": bool(pbr),
            "FaceCount": int(face_count), "GenerateType": generate_type}
    if image_path:
        size = os.path.getsize(image_path)
        if size > MAX_IMAGE_BYTES:
            raise ValueError("image is %.1f MB, limit is 6 MB before base64"
                             % (size / 1048576.0))
        with open(image_path, "rb") as fh:
            body["ImageBase64"] = base64.b64encode(fh.read()).decode("ascii")
    else:
        body["Prompt"] = prompt
    if result_format:
        body["ResultFormat"] = result_format
    return body


def wait_job(secret_id, secret_key, job_id, region, timeout=600, interval=5):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        resp = call(secret_id, secret_key, "QueryHunyuanTo3DProJob",
                    {"JobId": job_id}, region)
        status = resp.get("Status")
        last = resp
        if status == "DONE":
            return resp
        if status == "FAIL":
            raise RuntimeError("job failed: %s %s" % (resp.get("ErrorCode"),
                                                      resp.get("ErrorMessage")))
        time.sleep(interval)
    raise TimeoutError("job %s not finished in %ss, last status=%s"
                       % (job_id, timeout, (last or {}).get("Status")))


def download_result(files, out_dir):
    """Download the first usable mesh. Handles a zip wrapper. Returns paths."""
    if not os.path.isdir(out_dir):
        os.makedirs(out_dir)
    picked = None
    for item in files or []:
        url = item.get("Url")
        if not url:
            continue
        if str(item.get("Type", "")).upper() in ("GLB", "OBJ", "FBX", "STL", ""):
            picked = item
            break
    if not picked:
        raise RuntimeError("no downloadable file in ResultFile3Ds")
    raw = os.path.join(out_dir, "hunyuan3d_raw.bin")
    with urllib.request.urlopen(picked["Url"], timeout=180) as resp, \
            open(raw, "wb") as fh:
        shutil.copyfileobj(resp, fh)
    meshes = []
    if zipfile.is_zipfile(raw):
        with zipfile.ZipFile(raw) as zf:
            zf.extractall(out_dir)
        for name in os.listdir(out_dir):
            if name.lower().endswith((".glb", ".gltf", ".obj")):
                meshes.append(os.path.join(out_dir, name))
    else:
        ext = ".glb"
        declared = str(picked.get("Type", "")).lower()
        if declared in ("obj", "fbx", "stl", "glb"):
            ext = "." + declared
        target = os.path.join(out_dir, "hunyuan3d_mesh" + ext)
        os.replace(raw, target)
        meshes.append(target)
    if not meshes:
        raise RuntimeError("download finished but no .glb/.gltf/.obj found")
    return meshes, picked


def selftest():
    """Deterministic signature check. Fixed inputs must give a fixed output."""
    headers, cr, sts = sign("AKIDEXAMPLE", "SECRETKEYEXAMPLE",
                            "SubmitHunyuanTo3DProJob", '{"ImageUrl":"x"}',
                            "ap-guangzhou", timestamp=1700000000)
    fails = []
    if "TC3-HMAC-SHA256 Credential=AKIDEXAMPLE/2023-11-14/ai3d/tc3_request" not in headers["Authorization"]:
        fails.append("credential scope wrong: %s" % headers["Authorization"])
    if "SignedHeaders=content-type;host;x-tc-action" not in headers["Authorization"]:
        fails.append("signed headers wrong")
    if not cr.startswith("POST\n/\n\ncontent-type:"):
        fails.append("canonical request shape wrong")
    lines = cr.split("\n")
    if len(lines) < 7 or lines[5] != "x-tc-action:submithunyuanto3dprojob":
        fails.append("action must be lowercased in canonical headers: %r"
                     % (lines[5] if len(lines) > 5 else lines))
    if headers["X-TC-Version"] != VERSION:
        fails.append("version header wrong")
    headers2, _, _ = sign("AKIDEXAMPLE", "SECRETKEYEXAMPLE",
                          "SubmitHunyuanTo3DProJob", '{"ImageUrl":"x"}',
                          "ap-guangzhou", timestamp=1700000000)
    if headers2["Authorization"] != headers["Authorization"]:
        fails.append("signature is not deterministic")
    return fails


def main():
    ap = argparse.ArgumentParser(description="Tencent Hunyuan 3D: image to real mesh")
    ap.add_argument("image", nargs="?", help="input image (jpg/png/jpeg/webp)")
    ap.add_argument("--prompt", help="text-to-3D prompt (cannot be used with image)")
    ap.add_argument("--job-id", help="skip submit, query this job")
    ap.add_argument("--out", default="hunyuan3d_out")
    ap.add_argument("--model", default="3.0", choices=["3.0", "3.1"])
    ap.add_argument("--face-count", type=int, default=200000)
    ap.add_argument("--generate-type", default="Normal",
                    choices=["Normal", "LowPoly", "Geometry", "Sketch"])
    ap.add_argument("--no-pbr", action="store_true")
    ap.add_argument("--result-format", choices=["STL", "USDZ", "FBX"])
    ap.add_argument("--region")
    ap.add_argument("--secret-id")
    ap.add_argument("--secret-key")
    ap.add_argument("--timeout", type=int, default=600)
    ap.add_argument("--interval", type=int, default=5)
    ap.add_argument("--dry-run", action="store_true",
                    help="build and sign the request, send nothing")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()

    if args.selftest:
        fails = selftest()
        print("selftest: %d failed" % len(fails))
        for f in fails:
            print("  FAIL " + f)
        return 1 if fails else 0

    sid, skey, region = resolve_credentials(args.secret_id, args.secret_key)
    region = args.region or region

    if args.dry_run:
        body = ({"JobId": args.job_id} if args.job_id else
                build_submit_body(args.image, args.prompt, args.model,
                                  not args.no_pbr, args.face_count,
                                  args.generate_type, args.result_format))
        preview = json.loads(json.dumps(body))
        if "ImageBase64" in preview:
            preview["ImageBase64"] = "<%d base64 chars>" % len(preview["ImageBase64"])
        action = "QueryHunyuanTo3DProJob" if args.job_id else "SubmitHunyuanTo3DProJob"
        payload = json.dumps(body, ensure_ascii=False, separators=(",", ":"))
        headers, cr, sts = sign(sid or "AKID_DRYRUN", skey or "SK_DRYRUN",
                                action, payload, region, timestamp=1700000000)
        print("action   :", action)
        print("host     :", HOST, "| version:", VERSION, "| region:", region)
        print("body     :", json.dumps(preview, ensure_ascii=False)[:400])
        print("canonical:", cr.replace("\n", "\\n")[:300])
        print("auth     :", headers["Authorization"][:120], "...")
        print("dry-run  : request signed, nothing sent")
        return 0

    if not sid or not skey:
        sys.stderr.write(
            "ERROR: Tencent Cloud credentials not found.\n"
            "Set TENCENTCLOUD_SECRET_ID and TENCENTCLOUD_SECRET_KEY, pass\n"
            "--secret-id/--secret-key, or create %s next to this script with\n"
            '{"secret_id": "...", "secret_key": "...", "region": "ap-guangzhou"}.\n'
            "Also enable the Hunyuan 3D service in the Tencent Cloud console first.\n"
            % os.path.join(os.path.dirname(os.path.abspath(__file__)), CONFIG_NAME))
        return 2

    if args.job_id:
        job_id = args.job_id
        print("querying job:", job_id)
    else:
        body = build_submit_body(args.image, args.prompt, args.model,
                                 not args.no_pbr, args.face_count,
                                 args.generate_type, args.result_format)
        resp = call(sid, skey, "SubmitHunyuanTo3DProJob", body, region)
        job_id = resp.get("JobId")
        print("submitted job:", job_id)

    done = wait_job(sid, skey, job_id, region, args.timeout, args.interval)
    files = done.get("ResultFile3Ds") or []
    print("status:", done.get("Status"), "| files:", len(files),
          "| credits:", done.get("ResultCreditConsumed"))
    meshes, picked = download_result(files, args.out)
    report = {"job_id": job_id, "status": done.get("Status"),
              "credits": done.get("ResultCreditConsumed"),
              "files": files, "meshes": meshes}
    with open(os.path.join(args.out, "hunyuan3d_result.json"), "w",
              encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=2)
    for m in meshes:
        print("mesh:", m, os.path.getsize(m), "bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
