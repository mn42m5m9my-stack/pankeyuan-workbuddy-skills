#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""COM 桥：把 ExtendScript 交给正在运行的 Photoshop / Illustrator 执行。

设计要点（与旧 psd-batch-fill 的差异）：
1. 优先复用已运行的实例，脚本结束**不退出应用**，不碰用户已打开的文档。
   旧方案靠 app.quit() 解决「PS 单实例再传脚本会静默失效」，代价是
   关掉用户所有未保存文档。这里改用 COM 的 DoJavaScript，随时可执行。
2. 结果一律走文件回传，不依赖 DoJavaScript 的返回值
   （返回对象会变成 IDispatch，PowerShell 转字符串会失真）。
3. jsx 与配置都放在纯 ASCII 目录：ExtendScript 按系统代码页读文件，
   路径或内容含中文会让脚本整段静默失败。

对外接口：
    run_jsx(app, jsx_text, ctx, timeout) -> dict
    app: "ps" | "ai"
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

IS_WIN = os.name == "nt"
IS_MAC = sys.platform == "darwin"

try:
    import winreg  # Windows 专用，注册表发现用
except Exception:  # pragma: no cover
    winreg = None

PROG_IDS = {"ps": "Photoshop.Application", "ai": "Illustrator.Application"}
APP_NAMES = {"ps": "Photoshop", "ai": "Illustrator"}
# 找不到报错时要给用户看的关键词
EXE_NAMES = {"ps": "Photoshop.exe", "ai": "Illustrator.exe"}
MAC_APPS = {"ps": "Adobe Photoshop", "ai": "Adobe Illustrator"}


# --------------------------------------------------------------------------
# 路径工具
# --------------------------------------------------------------------------
def short_path(p):
    """拿 Windows 8.3 短路径，把中文目录压成纯 ASCII。拿不到就返回原路径。"""
    if not IS_WIN:
        return str(p)
    p = str(p)
    try:
        out = subprocess.run(
            ["cmd", "/c", f'for %I in ("{p}") do @echo %~sI'],
            capture_output=True, text=True, errors="replace", timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        cand = (out.stdout or "").strip().splitlines()
        if cand:
            v = cand[-1].strip()
            if v and Path(v).exists() and v.isascii():
                return v
    except Exception:
        pass
    return p


def ascii_root():
    """返回一个纯 ASCII 的工作目录。中文用户名下短路径也可能失效，逐级兜底。"""
    env = os.environ.get("POSTER_TMP")
    cands = []
    if env:
        cands.append(env)
    cands.append(str(Path(tempfile.gettempdir()) / "poster-refresh"))
    for drive in ("C:", "D:", "E:"):
        if Path(drive + "\\").exists():
            cands.append(drive + "\\poster-refresh-tmp")
    for c in cands:
        if not c.isascii():
            continue
        try:
            Path(c).mkdir(parents=True, exist_ok=True)
            probe = Path(c) / ".w"
            probe.write_text("1", encoding="ascii")
            probe.unlink()
            return c
        except Exception:
            continue
    raise RuntimeError(
        "找不到可写的纯 ASCII 临时目录。ExtendScript 无法读取含中文的路径，"
        "请设置环境变量 POSTER_TMP 指向一个纯英文路径。"
    )


def _ps_quote(s):
    """PowerShell 单引号字符串转义：' -> ''"""
    return str(s).replace("'", "''")


# --------------------------------------------------------------------------
# 应用发现
# --------------------------------------------------------------------------
def _from_registry_apppaths(exe_name):
    """注册表 App Paths —— 最可靠的一路（PS/AI 安装时必写）。"""
    if not IS_WIN or winreg is None:
        return []
    hits = []
    for hive, root in (("HKLM", winreg.HKEY_LOCAL_MACHINE), ("HKCU", winreg.HKEY_CURRENT_USER)):
        sub = rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe_name}"
        try:
            with winreg.OpenKey(root, sub) as k:
                v, _ = winreg.QueryValueEx(k, "")
                if v and Path(v).exists():
                    hits.append(v)
        except Exception:
            pass
    return hits


def _from_drives(exe_name, product):
    """扫各盘 Program Files 与常见自定义安装目录。"""
    if not IS_WIN:
        return []
    hits = []
    roots = []
    for drive in ("C:", "D:", "E:", "F:", "A:", "B:"):
        d = Path(drive + "\\")
        if not d.exists():
            continue
        roots += [d / "Program Files" / "Adobe", d / "Program Files",
                  d / "Adobe", d]
    for r in roots:
        if not r.exists():
            continue
        try:
            for sub in r.iterdir():
                if not sub.is_dir():
                    continue
                if product.lower() not in sub.name.lower():
                    continue
                # 常见布局：<产品 版本>\<产品>.exe 或 <产品 版本>\Support Files\Contents\Windows\<产品>.exe
                for c in (sub / exe_name,
                          sub / "Support Files" / "Contents" / "Windows" / exe_name,
                          sub / "Contents" / "Windows" / exe_name):
                    if c.exists():
                        hits.append(str(c))
        except Exception:
            continue
    return hits


def _from_lnk(product):
    """开始菜单快捷方式兜底。"""
    if not IS_WIN:
        return []
    hits = []
    bases = [
        Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
        Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
    ]
    for b in bases:
        if not b.exists():
            continue
        try:
            for lnk in b.rglob("*.lnk"):
                if product.lower() not in lnk.name.lower():
                    continue
                ps = (
                    "$s=(New-Object -ComObject WScript.Shell).CreateShortcut('"
                    + _ps_quote(str(lnk)) + "'); $s.TargetPath"
                )
                out = subprocess.run(
                    ["powershell", "-NoProfile", "-Command", ps],
                    capture_output=True, text=True, errors="replace", timeout=20,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                t = (out.stdout or "").strip()
                if t and Path(t).exists():
                    hits.append(t)
        except Exception:
            continue
    return hits


def _version_key(path):
    """从路径里抠版本号，用于在多套安装中挑最新的。"""
    nums = re.findall(r"(?:20\d{2}|v?\d{2})[.\d]*", Path(path).parent.name + " " + str(path))
    best = 0.0
    for n in nums:
        n = n.lstrip("v")
        try:
            best = max(best, float(n.split(".")[0]) + (float(".".join(n.split(".")[1:3]) or 0) / 100 if "." in n else 0))
        except Exception:
            continue
    return best


def find_app(app):
    """返回可执行文件路径，找不到返回空串。"""
    exe = EXE_NAMES[app]
    product = APP_NAMES[app]
    hits = _from_registry_apppaths(exe) or []
    if not hits:
        hits = _from_drives(exe, product)
    if not hits and IS_WIN:
        hits = _from_lnk(product)
    if not hits:
        return ""
    # 去重 + 取版本最高的
    seen, uniq = set(), []
    for h in hits:
        k = os.path.normcase(os.path.abspath(h))
        if k in seen:
            continue
        seen.add(k)
        uniq.append(h)
    uniq.sort(key=_version_key, reverse=True)
    return uniq[0]


# --------------------------------------------------------------------------
# 运行状态
# --------------------------------------------------------------------------
def _process_running(app):
    if not IS_WIN:
        return False
    try:
        # 注意：errors= 会隐式开启文本模式，所以这里显式声明 encoding。
        # 中文系统的 tasklist 输出是 GBK，按 UTF-8 解会抛 UnicodeDecodeError。
        out = subprocess.run(
            ["tasklist", "/FI", f"IMAGENAME eq {EXE_NAMES[app]}", "/NH"],
            capture_output=True, encoding="gbk", errors="replace", timeout=20,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        txt = (out.stdout or "").lower()
        return EXE_NAMES[app].lower() in txt
    except Exception:
        return False


def _com_alive(app):
    """只读探测：能否连上已运行实例。不修改任何文档。"""
    if not IS_WIN:
        return False
    pid = PROG_IDS[app]
    ps = (
        "$ErrorActionPreference='Stop'; "
        f"$a=[Runtime.InteropServices.Marshal]::GetActiveObject('{_ps_quote(pid)}'); "
        "if($a){'1'}else{'0'}"
    )
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
            capture_output=True, text=True, errors="replace", timeout=60,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return "1" in (out.stdout or "")
    except Exception:
        return False


def ensure_running(app, launch=True, wait=180, verbose=True):
    """确保应用可用。返回 (ok, message)。

    已运行的实例优先复用——这是不破坏用户文档的前提。
    """
    if _com_alive(app):
        return True, f"{APP_NAMES[app]} 已连接（复用正在运行的实例，不会退出它）"

    if not launch:
        return False, f"{APP_NAMES[app]} 未运行，且已禁止自动启动"

    exe = find_app(app)
    if not exe and IS_WIN:
        return False, (
            f"没找到 {APP_NAMES[app]} 的安装路径。已尝试：注册表 App Paths → 各盘 Program Files "
            f"→ 开始菜单快捷方式。请用 --{app}-exe 手动指定 {EXE_NAMES[app]} 的完整路径。"
        )

    if verbose:
        print(f"  · {APP_NAMES[app]} 未运行，正在启动（首次启动可能要 30~90 秒）…")
    try:
        if IS_WIN:
            subprocess.Popen([exe], close_fds=True)
        else:
            subprocess.Popen(["open", "-a", MAC_APPS[app]])
    except Exception as e:
        return False, f"启动 {APP_NAMES[app]} 失败：{e}"

    t0 = time.time()
    while time.time() - t0 < wait:
        time.sleep(2.5)
        if _com_alive(app):
            time.sleep(2)  # 让界面初始化完
            return True, f"{APP_NAMES[app]} 已启动并连接（耗时 {int(time.time() - t0)}s）"
    return False, (
        f"{APP_NAMES[app]} 启动后 {wait}s 内仍未就绪。常见原因：正弹着登录/更新/字体缺失提示框，"
        f"或上次异常退出留有恢复对话框。请手动打开一次 {APP_NAMES[app]}，关掉弹窗后重试。"
    )


# --------------------------------------------------------------------------
# 执行
# --------------------------------------------------------------------------
def run_jsx(app, jsx_text, ctx, timeout=2400, verbose=True, engine_tag=""):
    """把 jsx 交给应用执行，返回 ctx 里声明的结果文件内容。

    ctx: 由调用方构造的字典，会被写成 JSON 让 jsx 读取。
         必须包含 key "resultPath"，jsx 负责把结果写进去。
    返回: (ok: bool, data: dict|str)
    """
    root = Path(ascii_root())
    tag = engine_tag or f"{app}_{os.getpid()}_{int(time.time() * 1000) % 1000000}"
    work = root / tag
    # a stale log from a previous run makes failures unreadable
    if work.exists():
        shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True, exist_ok=True)

    ctx_path = work / "ctx.json"
    jsx_path = work / "engine.jsx"
    log_path = work / "run.log"
    res_path = work / "result.json"

    ctx = dict(ctx)
    ctx.setdefault("resultPath", str(res_path).replace("\\", "/"))
    ctx.setdefault("logPath", str(log_path).replace("\\", "/"))
    ctx["workDir"] = str(work).replace("\\", "/")

    # jsx 只能含 ASCII：把注入的路径也做一次校验
    body = jsx_text
    for token, val in (("__CTX__", str(ctx_path).replace("\\", "/")),
                       ("__LOG__", str(log_path).replace("\\", "/")),
                       ("__RES__", str(res_path).replace("\\", "/"))):
        body = body.replace(token, val)
    if not body.isascii():
        bad = sorted({c for c in body if ord(c) > 127})[:10]
        raise RuntimeError(
            "引擎脚本里出现了非 ASCII 字符（%r）。ExtendScript 会整段静默失败，已中止。"
            % ("".join(bad),)
        )

    ctx_path.write_text(json.dumps(ctx, ensure_ascii=True), encoding="ascii")
    jsx_path.write_text(body, encoding="ascii")
    if res_path.exists():
        res_path.unlink()

    pid = PROG_IDS[app]
    ps1 = work / "drive.ps1"
    # 关掉一切可能弹窗的交互；DoJavaScript 同步等待脚本跑完
    ps1.write_text(
        "$ErrorActionPreference='Stop'\n"
        "$ProgressPreference='SilentlyContinue'\n"
        f"$app=[Runtime.InteropServices.Marshal]::GetActiveObject('{_ps_quote(pid)}')\n"
        f"$r=$app.DoJavaScript(\"$.evalFile(new File('{_ps_quote(str(jsx_path).replace(chr(92), '/'))}'))\")\n"
        "Write-Output 'DONE'\n",
        encoding="utf-8-sig",
    )

    t0 = time.time()
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
             "-File", str(ps1)],
            capture_output=True, text=True, errors="replace", timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired:
        tail = _tail(log_path, 20)
        return False, (
            f"{APP_NAMES[app]} 执行超时（{timeout}s）。最常见原因：应用正弹着对话框"
            f"（缺字体、更新提示、登录），DoJavaScript 被阻塞。\n脚本日志末尾：\n{tail}"
        )

    stderr = (proc.stderr or "").strip()
    stdout = (proc.stdout or "").strip()

    data = None
    if res_path.exists():
        try:
            data = json.loads(res_path.read_text(encoding="utf-8"))
        except Exception:
            try:
                data = res_path.read_text(encoding="utf-8", errors="replace")
            except Exception:
                data = None

    if data is None:
        tail = _tail(log_path, 25)
        # 区分「应用拒绝执行」和「脚本自己崩了」
        hint = ""
        if "0x80020009" in stderr or "Exception" in stderr or "异常" in stderr:
            hint = (
                "\n脚本在执行中抛错。常见原因：文档里有脚本不认识的图层类型、"
                "或文件被别的程序占用。"
            )
        elif not stdout:
            hint = (
                "\n应用没有响应脚本。检查是否弹着对话框（缺字体提示最常见），"
                "关掉后重试。"
            )
        return False, (
            f"{APP_NAMES[app]} 未返回结果。{hint}\n"
            f"引擎日志（{log_path.name}）末尾：\n{tail}\n"
            f"PowerShell 输出：{stdout[:400]}\n{stderr[:800]}"
        )

    if isinstance(data, dict) and data.get("fatal"):
        return False, f"{APP_NAMES[app]} 报告致命错误：{data['fatal']}\n引擎日志：\n{_tail(log_path, 20)}"

    if verbose:
        print(f"  · {APP_NAMES[app]} 执行完成，耗时 {time.time() - t0:.1f}s")
    return True, data


def _tail(p, n=20):
    try:
        lines = Path(p).read_text(encoding="utf-8", errors="replace").splitlines()
        return "\n".join("    " + x for x in lines[-n:])
    except Exception:
        return "    （无日志）"


def cleanup(tag=None):
    """清掉临时目录。默认只清本次进程的。"""
    root = Path(ascii_root())
    if tag:
        shutil.rmtree(root / tag, ignore_errors=True)


if __name__ == "__main__":
    # 自检
    for a in ("ps", "ai"):
        exe = find_app(a)
        print(f"{APP_NAMES[a]}: exe={exe or '(未找到)'} running={_process_running(a)} com={_com_alive(a)}")
