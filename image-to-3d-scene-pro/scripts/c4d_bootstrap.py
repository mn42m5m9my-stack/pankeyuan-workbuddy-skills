# -*- coding: ascii -*-
"""One-time Cinema 4D command-line license bootstrap.

c4dpy.exe stops at an interactive prompt when no license model is configured:

    Error running authentication: No License Model defined
    Enter the license method:
      1) Maxon App   2) Maxon Account   3) Maxon License Server   4) RLM   Q) Quit
    Please select:

Piped stdin cannot answer it; c4dpy reads a real console. This script creates
a Windows pseudo console (ConPTY), types the answer, and reports what happened.
It does NOT log in, does NOT store credentials, and does NOT bypass licensing:
Maxon App must still grant the entitlement on the machine.

Usage:
  python c4d_bootstrap.py --c4dpy "C:/.../c4dpy.exe" --answer 1
  python c4d_bootstrap.py --c4dpy ... --answer 1 --open-mxapp --wait 90

Exit code 0 means the sentinel script ran, i.e. the command-line channel works.
"""

import argparse
import ctypes
import ctypes.wintypes as wt
import json
import os
import sys
import tempfile
import threading
import time

PROC_THREAD_ATTRIBUTE_PSEUDOCONSOLE = 0x00020016
EXTENDED_STARTUPINFO_PRESENT = 0x00080000
STARTF_USESTDHANDLES = 0x00000100

SENTINEL = "I3D_C4D_BOOTSTRAP_OK"


class COORD(ctypes.Structure):
    _fields_ = [("X", ctypes.c_short), ("Y", ctypes.c_short)]


class STARTUPINFOW(ctypes.Structure):
    _fields_ = [
        ("cb", wt.DWORD), ("lpReserved", wt.LPWSTR), ("lpDesktop", wt.LPWSTR),
        ("lpTitle", wt.LPWSTR), ("dwX", wt.DWORD), ("dwY", wt.DWORD),
        ("dwXSize", wt.DWORD), ("dwYSize", wt.DWORD),
        ("dwXCountChars", wt.DWORD), ("dwYCountChars", wt.DWORD),
        ("dwFillAttribute", wt.DWORD), ("dwFlags", wt.DWORD),
        ("wShowWindow", wt.WORD), ("cbReserved2", wt.WORD),
        ("lpReserved2", ctypes.c_void_p),
        ("hStdInput", wt.HANDLE), ("hStdOutput", wt.HANDLE), ("hStdError", wt.HANDLE),
    ]


class PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [("hProcess", wt.HANDLE), ("hThread", wt.HANDLE),
                ("dwProcessId", wt.DWORD), ("dwThreadId", wt.DWORD)]


class SECURITY_ATTRIBUTES(ctypes.Structure):
    _fields_ = [("nLength", wt.DWORD), ("lpSecurityDescriptor", ctypes.c_void_p),
                ("bInheritHandle", wt.BOOL)]


class STARTUPINFOEXW(ctypes.Structure):
    _fields_ = [("StartupInfo", STARTUPINFOW), ("lpAttributeList", ctypes.c_void_p)]


def _api():
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreatePseudoConsole.argtypes = [COORD, wt.HANDLE, wt.HANDLE, wt.DWORD,
                                       ctypes.POINTER(wt.HANDLE)]
    k32.CreatePseudoConsole.restype = ctypes.c_long
    k32.ClosePseudoConsole.argtypes = [wt.HANDLE]
    k32.InitializeProcThreadAttributeList.argtypes = [
        ctypes.c_void_p, wt.DWORD, wt.DWORD, ctypes.POINTER(ctypes.c_size_t)]
    k32.UpdateProcThreadAttribute.argtypes = [
        ctypes.c_void_p, wt.DWORD, ctypes.c_void_p, ctypes.c_void_p,
        ctypes.c_size_t, ctypes.c_void_p, ctypes.c_void_p]
    return k32


def _pipe(k32):
    r, w = wt.HANDLE(), wt.HANDLE()
    sa = SECURITY_ATTRIBUTES()
    sa.nLength = ctypes.sizeof(sa)
    sa.bInheritHandle = True
    if not k32.CreatePipe(ctypes.byref(r), ctypes.byref(w), ctypes.byref(sa), 0):
        raise ctypes.WinError(ctypes.get_last_error())
    return r, w


def run_in_console(cmdline, answers, wait_seconds=90, on_text=None):
    """Run cmdline in a ConPTY. answers: list of (predicate, bytes)."""
    k32 = _api()
    in_r, in_w = _pipe(k32)
    out_r, out_w = _pipe(k32)
    hpc = wt.HANDLE()
    hr = k32.CreatePseudoConsole(COORD(120, 30), in_r, out_w, 0, ctypes.byref(hpc))
    if hr != 0:
        raise OSError("CreatePseudoConsole failed hr=0x%08x" % (hr & 0xffffffff))

    size = ctypes.c_size_t(0)
    k32.InitializeProcThreadAttributeList(None, 1, 0, ctypes.byref(size))
    buf = ctypes.create_string_buffer(size.value)
    attr = ctypes.cast(buf, ctypes.c_void_p)
    if not k32.InitializeProcThreadAttributeList(attr, 1, 0, ctypes.byref(size)):
        raise ctypes.WinError(ctypes.get_last_error())
    if not k32.UpdateProcThreadAttribute(
            attr, 0, PROC_THREAD_ATTRIBUTE_PSEUDOCONSOLE, hpc,
            ctypes.sizeof(hpc), None, None):
        raise ctypes.WinError(ctypes.get_last_error())

    si = STARTUPINFOEXW()
    si.StartupInfo.cb = ctypes.sizeof(STARTUPINFOEXW)
    si.StartupInfo.dwFlags = STARTF_USESTDHANDLES
    si.StartupInfo.hStdInput = None
    si.StartupInfo.hStdOutput = None
    si.StartupInfo.hStdError = None
    si.lpAttributeList = attr
    pi = PROCESS_INFORMATION()
    ok = k32.CreateProcessW(None, ctypes.c_wchar_p(cmdline), None, None, False,
                            EXTENDED_STARTUPINFO_PRESENT, None, None,
                            ctypes.byref(si), ctypes.byref(pi))
    if not ok:
        raise ctypes.WinError(ctypes.get_last_error())

    import msvcrt
    fd_out = msvcrt.open_osfhandle(out_r.value, os.O_RDONLY)
    fd_in = msvcrt.open_osfhandle(in_w.value, os.O_WRONLY)
    k32.CloseHandle(in_r)
    k32.CloseHandle(out_w)

    chunks = []
    stop = threading.Event()

    def reader():
        while not stop.is_set():
            try:
                data = os.read(fd_out, 4096)
            except OSError:
                break
            if not data:
                break
            chunks.append(data)

    threading.Thread(target=reader, daemon=True).start()

    pending = list(answers)
    deadline = time.time() + wait_seconds
    sentinel_seen = False
    while time.time() < deadline:
        text = b"".join(chunks).decode("utf-8", "replace")
        if SENTINEL in text:
            sentinel_seen = True
            break
        if pending:
            predicate, payload = pending[0]
            if predicate(text):
                try:
                    os.write(fd_in, payload)
                except OSError:
                    pass
                pending.pop(0)
        if on_text:
            on_text(text)
        if k32.WaitForSingleObject(pi.hProcess, 250) == 0:
            break
        time.sleep(0.15)

    text = b"".join(chunks).decode("utf-8", "replace")
    sentinel_seen = sentinel_seen or (SENTINEL in text)
    try:
        os.write(fd_in, b"Q\r\n")
    except OSError:
        pass
    k32.TerminateProcess(pi.hProcess, 0)
    time.sleep(0.3)
    stop.set()
    k32.ClosePseudoConsole(hpc)
    k32.CloseHandle(pi.hProcess)
    k32.CloseHandle(pi.hThread)
    return {"sentinel": sentinel_seen, "text": text,
            "pending": [p[1] for p in pending]}


def main():
    ap = argparse.ArgumentParser(description="Bootstrap the c4dpy license prompt once")
    ap.add_argument("--c4dpy", required=True)
    ap.add_argument("--answer", default="1",
                    help="license method number: 1 Maxon App, 2 Account, 3 Server, 4 RLM")
    ap.add_argument("--wait", type=int, default=90)
    ap.add_argument("--retries", type=int, default=2,
                    help="how many times to press Enter after fixing the license")
    ap.add_argument("--open-mxapp", action="store_true",
                    help="open the mxapp:// deep link that Maxon App needs")
    ap.add_argument("--out", help="write the JSON report here")
    args = ap.parse_args()

    if os.name != "nt":
        print("ConPTY bootstrap is Windows-only")
        return 2
    if not os.path.isfile(args.c4dpy):
        print("c4dpy not found: %s" % args.c4dpy)
        return 2

    probe = os.path.join(tempfile.gettempdir(), "i3d_c4d_bootstrap_probe.py")
    with open(probe, "w", encoding="ascii") as fh:
        fh.write("import os\nprint('%s')\nos._exit(0)\n" % SENTINEL)

    opened = {"done": False}

    def open_link(text):
        if not args.open_mxapp or opened["done"]:
            return
        marker = "mxapp://"
        idx = text.find(marker)
        if idx < 0:
            return
        end = text.find(" ", idx)
        url = text[idx:end if end > 0 else len(text)].strip()
        try:
            os.startfile(url)
            opened["done"] = True
        except Exception:
            pass

    answers = [
        (lambda t: "Please select" in t, (args.answer + "\r\n").encode("ascii")),
    ]
    for _ in range(max(0, args.retries)):
        answers.append((lambda t: "press return" in t.lower(), b"\r\n"))

    result = run_in_console('"%s" "%s"' % (args.c4dpy, probe),
                            answers, args.wait, open_link)
    report = {
        "c4dpy": args.c4dpy,
        "answer": args.answer,
        "sentinel": result["sentinel"],
        "mxapp_opened": opened["done"],
        "license_prompt_seen": "Enter the license method" in result["text"],
        "needs_maxon_app": "Please fix the license" in result["text"],
        "log_tail": result["text"][-1500:],
        "ok": bool(result["sentinel"]),
    }
    if args.out:
        parent = os.path.dirname(os.path.abspath(args.out))
        if parent and not os.path.isdir(parent):
            os.makedirs(parent)
        with open(args.out, "w", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=2)
    print(json.dumps({k: report[k] for k in
                      ("ok", "sentinel", "license_prompt_seen", "needs_maxon_app",
                       "mxapp_opened")}, ensure_ascii=False))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
