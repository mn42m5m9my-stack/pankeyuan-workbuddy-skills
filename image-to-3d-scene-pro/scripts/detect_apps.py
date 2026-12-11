# -*- coding: ascii -*-
"""Detect local Cinema 4D and Blender installations without the registry.

Discovery sources, in priority order:
  1. environment overrides (BLENDER_PATH / C4D_PATH / ...)
  2. Windows Start Menu .lnk shortcuts (user + common, all subfolders)
  3. PATH
  4. well-known install locations on EVERY drive letter A-Z
  5. portable / Steam / macOS / Linux locations

Windows registry is deliberately not queried: reg.exe can be blocked by
endpoint security policy. Start Menu shortcuts are the reliable substitute,
because they point at the real executable even when it sits on a non-system
drive or inside a custom folder with spaces.

Optionally smoke-tests every discovered c4dpy.exe with a short timeout.
A crash, timeout or non-zero exit is recorded as unavailable with raw
evidence, never as a success.
"""

import argparse
import glob
import json
import os
import re
import shutil
import string
import subprocess
import sys
import tempfile

IS_WINDOWS = os.name == "nt"
EXE_RE = re.compile(r"[A-Za-z]:[\\/][^\x00-\x1f<>\"|?*]{1,260}?\.exe", re.IGNORECASE)
SHORTCUT_MAX = 2000


def write_json(path, data):
    parent = os.path.dirname(os.path.abspath(path))
    if parent and not os.path.isdir(parent):
        os.makedirs(parent)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
    return path


def _uniq(items):
    return list(dict.fromkeys(items))


def _drives():
    """All mounted drive letters, including A: and B:."""
    if not IS_WINDOWS:
        return ["/"]
    out = []
    for letter in string.ascii_uppercase:
        d = "%s:/" % letter
        if os.path.isdir(d):
            out.append(d)
    return out or ["C:/"]


def _start_menu_roots():
    roots = []
    for var in ("APPDATA", "PROGRAMDATA", "ALLUSERSPROFILE", "USERPROFILE"):
        base = os.environ.get(var)
        if not base:
            continue
        roots.append(os.path.join(base, "Microsoft", "Windows", "Start Menu", "Programs"))
        roots.append(os.path.join(base, "AppData", "Roaming", "Microsoft",
                                  "Windows", "Start Menu", "Programs"))
    if IS_WINDOWS:
        roots.append(r"C:\ProgramData\Microsoft\Windows\Start Menu\Programs")
    return [r for r in _uniq([os.path.abspath(r) for r in roots]) if os.path.isdir(r)]


def _lnk_exe_paths(path):
    """Extract absolute .exe paths from a Windows .lnk without COM or pywin32."""
    try:
        with open(path, "rb") as fh:
            blob = fh.read(131072)
    except OSError:
        return []
    text = [s.decode("ascii", "replace") for s in re.findall(rb"[\x20-\x7e]{6,}", blob)]
    text += [s.decode("utf-16le", "replace")
             for s in re.findall(rb"(?:[\x20-\x7e]\x00){6,}", blob)]
    out = []
    for chunk in text:
        for m in EXE_RE.finditer(chunk):
            p = m.group(0).strip()
            if p not in out:
                out.append(p)
    return out


def _scan_shortcuts():
    """Scan user and common Start Menu shortcuts. Returns (hits, scanned, matched).

    hits: {"blender": [(exe, lnk), ...], "c4d": [(exe, lnk), ...]}
    Shortcut names are NOT filtered, so a renamed shortcut is still found.
    """
    hits = {"blender": [], "c4d": []}
    scanned, matched = 0, []
    for root in _start_menu_roots():
        for dirpath, dirnames, filenames in os.walk(root):
            rel = os.path.relpath(dirpath, root)
            depth = 0 if rel == "." else rel.count(os.sep) + 1
            if depth > 4:
                dirnames[:] = []
                continue
            for fn in filenames:
                if not fn.lower().endswith(".lnk") or scanned >= SHORTCUT_MAX:
                    continue
                lnk = os.path.join(dirpath, fn)
                scanned += 1
                for exe in _lnk_exe_paths(lnk):
                    low = exe.lower().replace("/", "\\")
                    if "blender" in low:
                        hits["blender"].append((exe, lnk))
                        matched.append(lnk)
                    if ("cinema 4d" in low or "maxon cinema" in low or
                            "commandline" in low or "c4dpy" in low):
                        hits["c4d"].append((exe, lnk))
                        matched.append(lnk)
    return hits, scanned, _uniq(matched)


def _normalize_blender(exe):
    """blender-launcher.exe points at the launcher; prefer blender.exe beside it."""
    if not exe:
        return None
    if os.path.basename(exe).lower() != "blender.exe":
        sibling = os.path.join(os.path.dirname(exe), "blender.exe")
        if os.path.isfile(sibling):
            return os.path.abspath(sibling)
    return os.path.abspath(exe) if os.path.isfile(exe) else None


def _blender_pairs(shortcut_hits):
    pairs = []
    for var in ("BLENDER_PATH", "BLENDER_EXE"):
        p = os.environ.get(var)
        if p:
            n = _normalize_blender(p)
            if n:
                pairs.append((n, "environment:" + var))
    for exe, lnk in shortcut_hits:
        n = _normalize_blender(exe)
        if n:
            pairs.append((n, "start-menu:" + lnk))
    which = shutil.which("blender") or shutil.which("blender.exe")
    if which:
        n = _normalize_blender(which)
        if n:
            pairs.append((n, "PATH"))
    for d in _drives():
        patterns = [
            os.path.join(d, "Program Files", "Blender Foundation", "Blender *", "blender.exe"),
            os.path.join(d, "Program Files (x86)", "Blender Foundation", "Blender *", "blender.exe"),
            os.path.join(d, "Program Files", "Blender*", "blender.exe"),
            os.path.join(d, "Program Files", "WindowsApps", "*Blender*", "blender.exe"),
            os.path.join(d, "*Blender*", "blender.exe"),
            os.path.join(d, "*", "*Blender*", "blender.exe"),
            os.path.join(d, "*", "blender.exe"),
            os.path.join(d, "*", "*", "blender.exe"),
            os.path.join(d, "*", "Steam", "steamapps", "common", "Blender", "blender.exe"),
        ]
        for pat in patterns:
            for p in glob.glob(pat):
                pairs.append((os.path.abspath(p), "glob:" + pat))
    for p in ("/usr/bin/blender", "/usr/local/bin/blender",
              "/Applications/Blender.app/Contents/MacOS/Blender"):
        pairs.append((p, "unix-default"))
    return _uniq(pairs)


def _c4d_root_pairs(shortcut_hits):
    pairs = []
    for var in ("C4D_PATH", "MAXON_C4D_PATH", "CINEMA4D_PATH"):
        p = os.environ.get(var)
        if p and os.path.isdir(p):
            pairs.append((p, "environment:" + var))
    for exe, lnk in shortcut_hits:
        root = os.path.dirname(exe)
        if os.path.isdir(root):
            pairs.append((root, "start-menu:" + lnk))
    for d in _drives():
        patterns = [
            os.path.join(d, "Program Files", "Maxon Cinema 4D*"),
            os.path.join(d, "Program Files", "MAXON", "Cinema 4D*"),
            os.path.join(d, "Program Files", "Maxon", "Cinema 4D*"),
            os.path.join(d, "*", "Maxon Cinema 4D*"),
            os.path.join(d, "Maxon Cinema 4D*"),
        ]
        for pat in patterns:
            for p in glob.glob(pat):
                if os.path.isdir(p):
                    pairs.append((os.path.abspath(p), "glob:" + pat))
    return _uniq(pairs)


def _first_existing(pairs):
    for path, via in pairs:
        if path and os.path.isfile(path):
            return os.path.abspath(path), via
    return None, None


def smoke_test_c4dpy(candidates, timeout=20):
    """Try every discovered c4dpy.exe by executing a real script file.

    A script file is used instead of -c because c4dpy does not reliably accept
    -c, and a silent hang there would look like an unavailable install for the
    wrong reason. If the sentinel never appears, c4dpy is stuck before user
    code runs (GUI / license init), which is recorded as such.
    """
    results = []
    usable = None
    smoke_script = os.path.join(tempfile.gettempdir(), "i3d_c4dpy_smoke.py")
    with open(smoke_script, "w", encoding="ascii") as fh:
        fh.write("print('I3D_SMOKE_OK')\n")
    for c in _uniq([p for p in candidates if p])[:3]:
        ev = {"candidate": c, "timeout_sec": timeout, "available": False,
              "smoke_script": smoke_script}
        try:
            proc = subprocess.run([c, smoke_script], capture_output=True, timeout=timeout)
            out = (proc.stdout or b"").decode("utf-8", "replace")
            err = (proc.stderr or b"").decode("utf-8", "replace")
            ev["returncode"] = proc.returncode
            ev["stdout_tail"] = out[-400:]
            ev["stderr_tail"] = err[-400:]
            ev["available"] = ("I3D_SMOKE_OK" in out and proc.returncode == 0)
            if not ev["available"]:
                ev["reason"] = "sentinel not printed or non-zero exit"
        except subprocess.TimeoutExpired as exc:
            partial = ""
            if getattr(exc, "stdout", None):
                partial = exc.stdout.decode("utf-8", "replace")[-200:]
            ev["stdout_tail"] = partial
            if "Enter the license method" in partial or "No License Model defined" in partial:
                ev["license_prompt"] = True
                ev["reason"] = (
                    "c4dpy stopped at the interactive license prompt (No License Model defined); "
                    "run it once in a desktop terminal and choose 1) Maxon App, then rerun --smoke. "
                    "Piped stdin cannot answer this prompt.")
            elif "I3D_SMOKE_OK" in partial:
                ev["reason"] = "script ran but c4dpy did not exit (message loop still alive)"
            else:
                ev["reason"] = ("timed out before the script ran (stuck in GUI / license init); "
                                "this is not a script error")
        except Exception as exc:
            ev["reason"] = "launch failed: %s" % exc
        results.append(ev)
        if ev["available"]:
            usable = c
            break
    return {"tested": True, "available": bool(usable), "usable": usable,
            "reason": "" if usable else (results[-1].get("reason", "no candidate")
                                         if results else "c4dpy.exe not found"),
            "results": results}


def _probe_version(exe, timeout=8):
    if not exe:
        return ""
    try:
        proc = subprocess.run([exe, "--version"], capture_output=True, timeout=timeout)
        lines = (proc.stdout or b"").decode("utf-8", "replace").splitlines()
        return lines[0].strip() if lines else ""
    except Exception:
        return ""


def detect(smoke=False, timeout=20, probe_version=True):
    shortcut_hits, scanned, matched = _scan_shortcuts()

    bl_pairs = _blender_pairs(shortcut_hits.get("blender", []))
    blender, blender_via = _first_existing(bl_pairs)
    c4d_pairs = _c4d_root_pairs(shortcut_hits.get("c4d", []))

    def find_in_roots(filename):
        return _first_existing([(os.path.join(root, filename), via)
                                for root, via in c4d_pairs])

    c4d_gui, c4d_gui_via = find_in_roots("Cinema 4D.exe")
    c4d_cmd, _ = find_in_roots("Commandline.exe")
    c4d_py_candidates = [os.path.join(root, "c4dpy.exe") for root, _ in c4d_pairs]
    c4d_py, c4d_py_via = _first_existing([(p, "root") for p in c4d_py_candidates])

    bl = {"found": bool(blender), "exe": blender,
          "detected_via": blender_via,
          "version": _probe_version(blender) if (probe_version and blender) else "",
          "candidates_checked": [p for p, _ in bl_pairs]}

    c4d = {"found": bool(c4d_gui or c4d_py),
           "gui_exe": c4d_gui, "c4dpy": c4d_py, "commandline": c4d_cmd,
           "c4dpy_candidates": _uniq(c4d_py_candidates),
           "c4dpy_usable": None,
           "detected_via": c4d_gui_via or c4d_py_via,
           "roots_checked": [r for r, _ in c4d_pairs],
           "smoke": None}
    if smoke:
        c4d["smoke"] = smoke_test_c4dpy(c4d_py_candidates, timeout)
        c4d["c4dpy_usable"] = c4d["smoke"]["usable"]

    detected = []
    if bl["found"]:
        detected.append("blender")
    if c4d["found"]:
        detected.append("c4d")
    automatable = []
    if bl["found"]:
        automatable.append("blender")
    if smoke and c4d.get("c4dpy_usable"):
        automatable.append("c4d")

    return {
        "c4d": c4d,
        "blender": bl,
        "shortcuts": {"roots": _start_menu_roots(), "scanned": scanned,
                      "matched": matched},
        "summary": {
            "detected_targets": detected,
            "automatable_targets": automatable,
            "has_any_detected": bool(detected),
            "has_any_automatable": bool(automatable),
            "drives_checked": _drives(),
        },
        "platform": sys.platform,
        "notes": [
            "Discovery uses environment overrides, Start Menu .lnk targets, PATH, "
            "and filesystem globs on every drive letter A-Z.",
            "Windows registry is not queried; reg.exe can be blocked by endpoint policy.",
            "Installs on custom drives or folders with spaces are found through Start Menu shortcuts.",
            "blender-launcher.exe is normalized to blender.exe in the same directory.",
            "Detection does not start any GUI application; --smoke only runs c4dpy with a timeout.",
            "If both are missed, set BLENDER_PATH or C4D_PATH to the executable / install folder.",
        ],
    }


def main():
    ap = argparse.ArgumentParser(description="Detect local C4D and Blender installations")
    ap.add_argument("--out", help="write detection JSON here")
    ap.add_argument("--smoke", action="store_true", help="smoke-test every discovered c4dpy")
    ap.add_argument("--timeout", type=int, default=20)
    ap.add_argument("--no-version", action="store_true", help="skip the blender --version probe")
    args = ap.parse_args()
    data = detect(args.smoke, args.timeout, not args.no_version)
    if args.out:
        write_json(args.out, data)
        print("wrote %s" % args.out)
    else:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    print("C4D     : %s (via %s)" % (data["c4d"]["gui_exe"] or "not found",
                                     data["c4d"]["detected_via"] or "-"))
    print("c4dpy   : %s | usable: %s" % (data["c4d"]["c4dpy"] or "not found",
                                         data["c4d"]["c4dpy_usable"] or "not tested"))
    print("Blender : %s (via %s) %s" % (data["blender"]["exe"] or "not found",
                                        data["blender"]["detected_via"] or "-",
                                        data["blender"]["version"]))
    print("shortcuts scanned: %d | detected: %s | automatable: %s" %
          (data["shortcuts"]["scanned"], data["summary"]["detected_targets"],
           data["summary"]["automatable_targets"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
