# -*- coding: utf-8 -*-
"""Pro orchestrator: detect local DCC apps, drive them with scripts,
iterate on preview renders, batch jobs, resume, and emit an HTML report.

Requires the standard skill (image-to-3d-scene) to be installed. Its run.py
is invoked as a subprocess, so both skills stay independently updatable.

No UI clicking, no mouse simulation. All modelling is script-driven because
3D construction needs exact coordinates and hierarchy.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
import detect_apps
import make_report
import preview_compare


def _jread(path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def _jwrite(path, data):
    parent = os.path.dirname(os.path.abspath(path))
    if parent and not os.path.isdir(parent):
        os.makedirs(parent)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
    return path


def resolve_base(cfg):
    cands = [cfg.get("base_skill", ""), os.environ.get("I3D_BASE_SKILL", ""),
             os.path.abspath(os.path.join(HERE, "..", "..", "image-to-3d-scene"))]
    for c in cands:
        if c and os.path.isfile(os.path.join(c, "scripts", "run.py")):
            return os.path.abspath(c)
    return None


def _run(cmd, timeout, label, warnings):
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=timeout)
        out = (p.stdout or b"").decode("utf-8", "replace")
        err = (p.stderr or b"").decode("utf-8", "replace")
        if p.returncode != 0:
            warnings.append("%s exited %s: %s" % (label, p.returncode, (err or out)[-500:]))
        return {"returncode": p.returncode, "stdout_tail": out[-800:], "stderr_tail": err[-500:]}
    except subprocess.TimeoutExpired:
        warnings.append("%s timed out after %ss" % (label, timeout))
        return {"returncode": -1, "timeout": True}
    except Exception as exc:
        warnings.append("%s could not start: %s" % (label, exc))
        return {"returncode": -1, "error": str(exc)}


def build_portable(base, scene_copy, job_dir, image, timeout, warnings):
    script = os.path.join(base, "scripts", "run.py")
    cmd = [sys.executable, script, scene_copy, "--out", job_dir,
           "--formats", "glb,gltf,obj"]
    if image and os.path.isfile(image):
        cmd += ["--image", image]
    result = _run(cmd, timeout, "standard run.py", warnings)
    report_path = os.path.join(job_dir, "build_report.json")
    report = _jread(report_path) if os.path.isfile(report_path) else {}
    return result, report


def launch_blender(apps, base, job_dir, cfg, warnings):
    bl = apps["blender"]
    if not bl.get("exe"):
        return {"mode": "unavailable",
                "note": "Blender not detected; set BLENDER_PATH or install Blender"}
    script = os.path.join(base, "scripts", "build_blender.py")
    bcfg = {"scene": os.path.join(job_dir, "baked_scene.json"),
            "out": os.path.join(job_dir, "scene.blend"),
            "log": os.path.join(job_dir, "blender_build_log.json"),
            "samples": int(cfg.get("samples", 16))}
    if cfg.get("preview", True):
        bcfg["preview"] = os.path.join(job_dir, "preview.png")
    cfg_path = _jwrite(os.path.join(job_dir, "blender_build_config.json"), bcfg)
    cmd = [bl["exe"]]
    if not cfg.get("gui", False):
        cmd.append("-b")
    cmd += ["--python", script, "--", cfg_path]
    result = _run(cmd, int(cfg.get("timeout_sec", 180)), "Blender", warnings)
    log_path = bcfg["log"]
    log = _jread(log_path) if os.path.isfile(log_path) else {}
    ok = bool(log.get("output", {}).get("exists")) and not log.get("errors")
    return {"mode": "auto_gui" if cfg.get("gui") else "auto_headless",
            "ok": ok, "exe": bl["exe"], "subprocess": result,
            "build_log": log if log else None,
            "note": "" if ok else "Blender did not produce a .blend; check blender_build_log.json"}


def launch_c4d(apps, base, job_dir, cfg, warnings):
    c4d = apps["c4d"]
    script = os.path.join(base, "scripts", "build_c4d.py")
    ccfg = {"scene": os.path.join(job_dir, "baked_scene.json"),
            "out": os.path.join(job_dir, "scene.c4d"),
            "log": os.path.join(job_dir, "c4d_build_log.json")}
    cfg_path = _jwrite(os.path.join(job_dir, "c4d_build_config.json"), ccfg)

    c4dpy = c4d.get("c4dpy_usable") or c4d.get("c4dpy")
    smoke = c4d.get("smoke")
    c4dpy_usable = bool(c4dpy) and (smoke is None or smoke.get("available", False))
    if not c4dpy_usable:
        reason = ("c4dpy.exe not found" if not c4dpy else
                  str((smoke or {}).get("reason", "smoke test failed")))
        if smoke and smoke.get("results"):
            reason += " (tried %d candidates)" % len(smoke["results"])
        warnings.append("C4D automatic channel unavailable: %s" % reason)
        guide = os.path.join(job_dir, "C4D_操作指引.txt")
        with open(guide, "w", encoding="utf-8") as fh:
            fh.write("Cinema 4D 原生工程半自动通道\n")
            fh.write("原因：%s\n\n" % reason)
            fh.write("1) 已自动准备好的配置：%s\n" % cfg_path)
            fh.write("2) 脚本：%s\n" % script)
            fh.write("3) 在 Cinema 4D 中打开 脚本 > 脚本管理器，加载上述 .py 后点「执行」。\n")
            fh.write("4) 脚本会生成：%s\n" % ccfg["out"])
            fh.write("5) 已完成且可直接使用：%s（glTF 2.0，C4D 2023 可直接导入）\n\n" %
                     os.path.join(job_dir, "scene.glb"))
            fh.write("若只想快速看场景，直接把 scene.glb 拖进 C4D 视口。\n")
        launched = False
        if cfg.get("c4d_gui_launch", False) and c4d.get("gui_exe"):
            try:
                subprocess.Popen([c4d["gui_exe"]])
                launched = True
            except Exception as exc:
                warnings.append("Cinema 4D GUI could not be started: %s" % exc)
        return {"mode": "gui_script" if not launched else "gui_launched_plus_script",
                "ok": False, "reason": reason, "guide": guide,
                "gui_launched": launched,
                "detected_via": c4d.get("detected_via"),
                "candidates": c4d.get("c4dpy_candidates", []),
                "note": "半自动：软件/脚本/配置均已就位，最后一步在脚本管理器内执行"}

    result = _run([c4dpy, script, cfg_path], int(cfg.get("timeout_sec", 180)), "c4dpy", warnings)
    log_path = ccfg["log"]
    log = _jread(log_path) if os.path.isfile(log_path) else {}
    ok = bool(log.get("output", {}).get("exists")) and not log.get("errors")
    if not ok:
        warnings.append("c4dpy did not produce a .c4d; falling back to glTF import path")
    return {"mode": "auto_c4dpy", "ok": ok, "exe": c4dpy,
            "subprocess": result, "build_log": log if log else None}


def iterate(base, scene_copy, job_dir, cfg, apps, image, status):
    """Deterministic preview-driven parameter iteration."""
    rounds = int(cfg.get("iterations", 2))
    history = []
    if not image or not os.path.isfile(image):
        status["iteration_notes"] = ["无参考图，跳过迭代"]
        return
    for i in range(rounds):
        preview = os.path.join(job_dir, "preview.png")
        if not os.path.isfile(preview):
            status["iteration_notes"] = history and [x["note"] for x in history] or [
                "无渲染预览（Blender 未运行或预览未生成），跳过迭代"]
            break
        metrics = preview_compare.compare(image, preview)
        changes, notes, cont = preview_compare.suggest_adjustments(metrics, _jread(scene_copy), history)
        history.append({"round": i + 1, "similarity": metrics["similarity"],
                        "note": "; ".join(notes), "metrics": metrics, "changes": changes})
        if not cont or not changes:
            break
        scene = _jread(scene_copy)
        preview_compare.apply_changes(scene, changes)
        _jwrite(scene_copy, scene)
        warnings = status.setdefault("warnings", [])
        build_portable(base, scene_copy, job_dir, None, int(cfg.get("timeout_sec", 180)), warnings)
        if "blender" in cfg.get("targets", []) and apps["blender"].get("exe"):
            launch_blender(apps, base, job_dir, cfg, warnings)
        else:
            break
    status["iterations"] = history
    status["iteration_notes"] = [x["note"] for x in history] or ["未执行迭代"]


def process_job(job, idx, cfg, base, apps, dry_run):
    name = job.get("name") or ("job_%02d" % (idx + 1))
    job_dir = os.path.join(os.path.abspath(cfg["out"]), _safe(name))
    image = job.get("image", "")
    scene_src = job.get("scene", "")
    plan = {"name": name, "status": "dry-run", "targets": cfg.get("targets", []),
            "detected_targets": apps["summary"]["detected_targets"],
            "blender_detected_via": apps["blender"]["detected_via"],
            "c4d_detected_via": apps["c4d"]["detected_via"],
            "blender_exe": apps["blender"]["exe"],
            "c4d_exe": apps["c4d"]["gui_exe"],
            "c4dpy_exe": apps["c4d"]["c4dpy_usable"] or apps["c4d"]["c4dpy"],
            "auto_fallback": cfg.get("auto_fallback_target"),
            "source_image": image, "scene": scene_src, "job_dir": job_dir,
            "warnings": [], "errors": [], "outputs": [], "iterations": [],
            "iteration_notes": [], "created_at": time.strftime("%Y-%m-%d %H:%M:%S")}
    if dry_run:
        plan["notes"] = ["预演：不读取 scene.json、不启动任何软件、不写文件"]
        return plan
    os.makedirs(job_dir, exist_ok=True)
    scene_copy = os.path.join(job_dir, "scene.json")
    if not scene_src or not os.path.isfile(scene_src):
        plan["status"] = "failed"
        plan["errors"].append("scene.json 不存在：%s" % scene_src)
        _jwrite(os.path.join(job_dir, "status.json"), plan)
        return plan
    shutil.copyfile(scene_src, scene_copy)

    result, report = build_portable(base, scene_copy, job_dir, image,
                                    int(cfg.get("timeout_sec", 180)), plan["warnings"])
    plan["glb_verification"] = "PASS" if report.get("verification", {}).get("glb") == [] else str(
        report.get("verification", {}).get("glb", "未生成"))
    plan["outputs"] = sorted(report.get("outputs", {}).keys())
    plan["portable_run"] = result
    plan["warnings"] += report.get("validation_warnings", [])
    if report.get("validation_errors"):
        plan["warnings"] += report["validation_errors"]

    if "c4d" in cfg.get("targets", []):
        c = launch_c4d(apps, base, job_dir, cfg, plan["warnings"])
        plan["c4d"] = c
        plan["c4d_mode"] = c["mode"]
        if not c.get("ok"):
            plan["warnings"].append(c.get("note", "C4D 通道降级"))
    if "blender" in cfg.get("targets", []):
        b = launch_blender(apps, base, job_dir, cfg, plan["warnings"])
        plan["blender"] = b
        plan["blender_mode"] = b["mode"]
        if b.get("preview_path"):
            plan["preview"] = b["preview_path"]
        elif os.path.isfile(os.path.join(job_dir, "preview.png")):
            plan["preview"] = os.path.join(job_dir, "preview.png")
        if not b.get("ok"):
            plan["warnings"].append(b.get("note", "Blender 通道降级"))

    if cfg.get("preview", True) and cfg.get("iterations", 0):
        iterate(base, scene_copy, job_dir, cfg, apps, image, plan)

    produced = [f for f in ("scene.glb", "scene.obj", "scene.c4d", "scene.blend")
                if os.path.isfile(os.path.join(job_dir, f))]
    plan["produced_files"] = produced
    native_ok = any(f.endswith((".c4d", ".blend")) for f in produced)
    plan["status"] = "done" if produced and native_ok else ("partial" if produced else "failed")
    if plan["status"] != "done":
        plan["warnings"].append("未生成原生 .c4d/.blend；glTF/OBJ 交付仍完整可用")
    _jwrite(os.path.join(job_dir, "status.json"), plan)
    return plan


def _safe(name):
    return "".join(c if c.isalnum() or c in "-_" else "_" for c in str(name)).strip("_") or "job"


def _parse_only(text):
    if not text:
        return None
    out = set()
    for part in text.split(","):
        part = part.strip()
        if "-" in part:
            a, b = part.split("-", 1)
            out.update(range(int(a), int(b) + 1))
        elif part:
            out.add(int(part))
    return out


def main():
    ap = argparse.ArgumentParser(description="Pro: drive local C4D/Blender from scene.json")
    ap.add_argument("--config", required=True)
    ap.add_argument("--dry-run", action="store_true", help="print the plan, start nothing")
    ap.add_argument("--resume", action="store_true", help="skip jobs already marked done")
    ap.add_argument("--only", help="1-based job indices, e.g. 1,3-5")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--smoke", action="store_true", help="smoke-test c4dpy before use")
    ap.add_argument("--gui", action="store_true", help="launch Blender with a visible window")
    ap.add_argument("--c4d-gui-launch", action="store_true",
                    help="open the C4D GUI when c4dpy is unavailable")
    args = ap.parse_args()

    cfg = _jread(args.config)
    if args.gui:
        cfg["gui"] = True
    if args.c4d_gui_launch:
        cfg["c4d_gui_launch"] = True
    base = resolve_base(cfg)
    if not base:
        print("ERROR: standard skill not found. Set base_skill in the config or I3D_BASE_SKILL.")
        return 2
    cfg.setdefault("out", os.path.join(os.getcwd(), "pro_out"))
    cfg.setdefault("targets", ["c4d", "blender"])
    cfg.setdefault("iterations", 2)
    cfg.setdefault("timeout_sec", 180)

    apps = detect_apps.detect(args.smoke, int(cfg.get("smoke_timeout", 20)))
    if not args.dry_run:
        _jwrite(os.path.join(cfg["out"], "apps.json"), apps)

    detected = apps["summary"]["detected_targets"]
    automatable = apps["summary"]["automatable_targets"]
    targets = list(cfg.get("targets", ["c4d", "blender"]))
    fallback_pool = [t for t in ("blender", "c4d") if t in automatable]
    if fallback_pool and not any(t in automatable for t in targets):
        fallback = fallback_pool[0]
        cfg["targets"] = targets + [fallback]
        cfg["auto_fallback_target"] = fallback
        print("auto fallback: none of %s are fully automatable (detected %s); added %s"
              % (targets, detected, fallback))

    print("base skill : %s" % base)
    print("C4D        : %s (c4dpy %s)" % (apps["c4d"]["gui_exe"] or "not found",
                                          apps["c4d"]["c4dpy"] or "not found"))
    print("Blender    : %s" % (apps["blender"]["exe"] or "not found"))
    if args.smoke:
        print("c4dpy smoke: %s" % json.dumps(apps["c4d"].get("smoke"), ensure_ascii=False))

    jobs = cfg.get("jobs", [])
    only = _parse_only(args.only)
    picked, done_count = [], 0
    for i, job in enumerate(jobs, 1):
        if only is not None and i not in only:
            continue
        name = job.get("name") or ("job_%02d" % i)
        sp = os.path.join(cfg["out"], _safe(name), "status.json")
        if args.resume and os.path.isfile(sp):
            try:
                if _jread(sp).get("status") == "done":
                    done_count += 1
                    continue
            except Exception:
                pass
        if args.limit and len(picked) >= args.limit:
            break
        picked.append((i, job))
    print("jobs       : %d total, %d selected, %d skipped by resume" %
          (len(jobs), len(picked), done_count))

    results = []
    for i, job in picked:
        st = process_job(job, i - 1, cfg, base, apps, args.dry_run)
        results.append(st)
        print("[%s] %-24s %s" % (st["status"], st["name"],
                                 ", ".join(st.get("produced_files", [])) or "-"))
        for w in st.get("warnings", []):
            print("    warning: %s" % w)

    if not args.dry_run:
        path = make_report.build(cfg["out"])
        print("report: %s" % path)
    else:
        for st in results:
            print("DRY-RUN %s -> %s" % (st["name"], st["job_dir"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
