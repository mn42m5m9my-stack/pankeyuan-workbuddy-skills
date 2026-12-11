#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""PSD 批量套版驱动：读产品表 → 填 PSD 模板 → 每个产品导出一张图。

用法：
  python run_batch.py 配置.json [--limit N] [--dry-run] [--ps 路径]

配置（配置.json）示例：
{
  "template": "模板.psd",
  "xlsx": "产品表.xlsx",
  "out": "出图",
  "format": "jpg",
  "quality": 10,
  "naming": "{序号}_{商品名称+型号}",
  "skip_missing_image": true,
  "texts": [
    {"layer": "海信智能互联网电视", "from": "商品名称+型号", "maxWidth": 602},
    {"layer": "180°恒动平躺 AI双主力", "from": "商品重要参数", "maxWidth": 470, "maxHeight": 46},
    {"layer": "5999", "from": "活动价", "number": true, "maxWidth": 240},
    {"layer": "1000", "from": "$直降", "number": true, "maxWidth": 160}
  ],
  "images": [
    {"layer": "huaban-7102670377", "from": "LOGO及商品图片",
     "box": [158,271,641,859], "mode": "cover", "hide": ["huaban-7102670377 拷贝"]}
  ]
}
"""
import argparse
import difflib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
sys.path.insert(0, str(Path(__file__).parent))

import xlsx_read  # noqa: E402

HERE = Path(__file__).parent
IS_WIN = os.name == "nt"
IS_MAC = sys.platform == "darwin"

# 中间文件目录：可用 PSD_BATCH_TMP 覆盖；默认用系统临时目录，
# 保证换到任何机器（包括没有 ~/.workbuddy 的机器）都能跑
def _short_path(p):
    """拿 Windows 8.3 短路径，把中文目录压成纯 ASCII。"""
    if not IS_WIN:
        return str(p)
    try:
        out = subprocess.run(["cmd", "/c", f'for %I in ("{p}") do @echo %~sI'],
                             capture_output=True, text=True, errors="replace", timeout=15,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        cand = (out.stdout or "").strip().splitlines()
        if cand:
            v = cand[-1].strip()
            if v and Path(v).exists():
                return v
    except Exception:
        pass
    return str(p)


def ascii_work_root():
    """JSX 只能含 ASCII：PS 按系统代码页读脚本，路径里带中文会整段静默失败。

    中文用户名（C:/Users/张三/...）在别人机器上很常见，所以这里先试短路径，
    再不行就退到盘符根目录下的固定文件夹。
    """
    want = os.environ.get("PSD_BATCH_TMP") or str(Path(tempfile.gettempdir()) / "psd-batch-fill")
    for cand in (want, _short_path(want)):
        try:
            if all(ord(c) < 128 for c in cand):
                p = Path(cand)
                p.mkdir(parents=True, exist_ok=True)
                return p
        except Exception:
            continue
    for drive in ("C:", "D:", "E:"):
        p = Path(f"{drive}/psd-batch-fill-work")
        try:
            p.mkdir(parents=True, exist_ok=True)
            return p
        except Exception:
            continue
    raise SystemExit("找不到可写的纯英文临时目录，请设置环境变量 PSD_BATCH_TMP 指向一个纯英文路径")


WORK_ROOT = ascii_work_root()
ILLEGAL = re.compile(r'[\\/:*?"<>|\r\n\t]')


def _ps_from_registry():
    """Windows 注册表：Adobe > Photoshop > 版本 > 语言 > ApplicationPath"""
    if not IS_WIN:
        return []
    try:
        import winreg
    except ImportError:
        return []
    found = []
    for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            base = winreg.OpenKey(root, r"SOFTWARE\Adobe\Photoshop")
        except OSError:
            continue
        i = 0
        while True:
            try:
                ver = winreg.EnumKey(base, i)
            except OSError:
                break
            i += 1
            keys = [base]
            try:
                keys.insert(0, winreg.OpenKey(base, ver))
            except OSError:
                pass
            for k in keys:
                try:
                    val, _ = winreg.QueryValueEx(k, "ApplicationPath")
                except OSError:
                    val = ""
                if val:
                    exe = Path(val) / "Photoshop.exe"
                    if exe.exists():
                        found.append(str(exe))
    return found


def _ps_from_drives():
    """盘符遍历：有些机器装在 D:/A: 等非系统盘，或 Program Files 被改过名"""
    found = []
    if IS_WIN:
        roots = [f"{d}:/Program Files/Adobe" for d in "CDEFGH"]
        roots += [f"{d}:/Program Files (x86)/Adobe" for d in "CDEFGH"]
        roots += [f"{d}:/Adobe" for d in "CDEFGH"]
        for r in roots:
            base = Path(r)
            if not base.is_dir():
                continue
            for d in base.glob("*Photoshop*"):
                exe = d / "Photoshop.exe"
                if exe.exists():
                    found.append(str(exe))
    elif IS_MAC:
        for d in Path("/Applications").glob("Adobe Photoshop*"):
            for app in d.glob("*.app"):
                macos = app / "Contents" / "MacOS"
                if macos.is_dir():
                    for exe in macos.iterdir():
                        if exe.is_file() and "Photoshop" in exe.name:
                            found.append(str(exe))
    return found


def _ps_from_lnk():
    """开始菜单快捷方式里抠路径（兜底，覆盖自定义安装）"""
    found = []
    if not IS_WIN:
        return found
    lnk_dirs = [
        Path(os.environ.get("ProgramData", "C:/ProgramData")) / "Microsoft/Windows/Start Menu/Programs",
        Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs",
    ]
    for d in lnk_dirs:
        if not d.is_dir():
            continue
        for lnk in d.rglob("*Photoshop*.lnk"):
            try:
                raw = lnk.read_bytes().decode("mbcs", "ignore")
            except Exception:
                continue
            for m in re.finditer(r"[A-Za-z]:\\[^\x00-\x1f\"<>|]{0,120}Photoshop\.exe", raw):
                if Path(m.group(0)).exists():
                    found.append(m.group(0))
    return found


def find_ps(explicit=""):
    if explicit:
        if Path(explicit).exists():
            return explicit
        print(f"      指定的 Photoshop 不存在：{explicit}")
    buckets = []
    for fn in (_ps_from_registry, _ps_from_drives, _ps_from_lnk):
        try:
            buckets.extend(fn())
        except Exception:
            pass
    if not buckets:
        return ""
    # 去重 + 版本号大的优先（Adobe Photoshop 2026 > 2025 > 2024）
    uniq = []
    for b in buckets:
        if b not in uniq:
            uniq.append(b)

    def ver(p):
        m = re.findall(r"(\d{4})", p)
        return int(m[-1]) if m else 0

    uniq.sort(key=lambda p: (ver(p), p), reverse=True)
    return uniq[0]


def ps_running():
    try:
        if IS_MAC:
            out = subprocess.run(["pgrep", "-f", "Adobe Photoshop"],
                                 capture_output=True, text=True, errors="replace", timeout=15)
            return out.returncode == 0 and bool((out.stdout or "").strip())
        if not IS_WIN:
            return False
        # 中文系统的 tasklist 输出是 GBK，用 text=True 硬解 UTF-8 会在子线程抛
        # UnicodeDecodeError 并糊一屏 traceback
        out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq Photoshop.exe", "/NH"],
                             capture_output=True, text=True, errors="replace", timeout=15,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return "Photoshop.exe" in (out.stdout or "")
    except Exception:
        return False


def kill_ps():
    try:
        if IS_MAC:
            subprocess.run(["pkill", "-f", "Adobe Photoshop"], capture_output=True, timeout=30)
            time.sleep(2)
            return True
        if not IS_WIN:
            return False
        subprocess.run(["taskkill", "/IM", "Photoshop.exe", "/F"], capture_output=True,
                       timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        time.sleep(2)
        return True
    except Exception:
        return False


def to_number(v):
    if v is None:
        return ""
    s = str(v)
    m = re.search(r"-?\d+(?:\.\d+)?", s.replace(",", ""))
    return m.group(0) if m else ""


def load_cfg(path):
    """配置文件可能是记事本存的 GBK、Excel 导出的 utf-8-sig，逐个试。"""
    raw = Path(path).read_bytes()
    last = None
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return json.loads(raw.decode(enc))
        except UnicodeDecodeError as e:
            last = e
        except json.JSONDecodeError as e:
            raise SystemExit(
                f"配置文件不是合法 JSON（{e.msg}，第 {e.lineno} 行第 {e.colno} 列）：{path}\n"
                f"常见原因：多了一个逗号、用了中文引号“”、注释没删掉"
            )
    raise SystemExit(f"配置文件编码无法识别（试过 utf-8 / gb18030）：{path}\n{last}")


# 这些字段由脚本自己算，或允许缺失，不参与「列名是否存在」的校验
VIRTUAL_FIELDS = {"$直降", "$序号", "序号"}


def safe_name(s, fallback="item"):
    s = ILLEGAL.sub("_", str(s or "")).strip().strip(".")
    return (s[:60] or fallback)


def check_fields(cfg, header):
    """配置里的 from 拼错列名时，脚本原本静默当成空值，出图保留模板原文，
    用户以为跑成功了。所以在开跑前挡掉，并给出最接近的列名。"""
    known = list(header)
    fatal, warns = [], []

    def probe(where, layer, field):
        if not field:
            fatal.append(f"{where}「{layer}」没有写 from")
            return
        if field in known or field in VIRTUAL_FIELDS:
            return
        hint = difflib.get_close_matches(field, known, n=1, cutoff=0.4)
        tail = f"，是不是「{hint[0]}」？" if hint else f"；表头为：{'、'.join(known[:12])}"
        fatal.append(f"{where}「{layer}」的 from=「{field}」在表里不存在{tail}")

    for t in cfg.get("texts", []):
        probe("文本层", t.get("layer", ""), t.get("from", ""))
    for im in cfg.get("images", []):
        probe("图片层", im.get("layer", ""), im.get("from", ""))

    tf = cfg.get("title_field")
    if tf and tf not in known:
        hint = difflib.get_close_matches(tf, known, n=1, cutoff=0.4)
        warns.append(f"title_field=「{tf}」不在表头里"
                     + (f"，是不是「{hint[0]}」？" if hint else ""))

    for m in re.findall(r"\{([^}]+)\}", str(cfg.get("naming", ""))):
        if m not in known and m not in VIRTUAL_FIELDS:
            hint = difflib.get_close_matches(m, known, n=1, cutoff=0.4)
            warns.append(f"naming 里的 {{{m}}} 不是表格列名"
                         + (f"，是不是「{hint[0]}」？" if hint else "，出图时这段会是空白"))
    return fatal, warns


def build_rows(data, cfg):
    """把表格行变成派生字段齐全的记录。"""
    rows = []
    for r in data["rows"]:
        vals = dict(r["values"])
        # 派生字段：$直降 = 门店价 - 活动价
        store = to_number(vals.get("门店价") or vals.get("原价") or vals.get("日常价"))
        price = to_number(vals.get("活动价") or vals.get("到手价") or vals.get("售价"))
        vals["$直降"] = ""
        if store and price:
            try:
                diff = float(store) - float(price)
                if diff > 0:
                    vals["$直降"] = str(int(round(diff)))
            except ValueError:
                pass
        vals["$序号"] = vals.get("序号", "")
        rows.append({"row": r["row"], "values": vals, "images": r["images"]})
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("config")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--ps", default="")
    ap.add_argument("--keep-work", action="store_true")
    ap.add_argument("--no-retry", action="store_true", help="PS 超时后不自动关闭重试")
    ap.add_argument("--force", action="store_true",
                    help="Photoshop 已经打开时仍然运行（跑完会关掉 PS，你自己没保存的文档会丢）")
    a = ap.parse_args()

    cfg_path = Path(a.config).resolve()
    cfg = load_cfg(cfg_path)

    def resolve(p):
        """配置里的相对路径按配置文件所在目录算，整个文件夹搬走也不散架"""
        q = Path(str(p))
        return q if q.is_absolute() else (cfg_path.parent / q)

    tpl = resolve(cfg["template"])
    xlsx = resolve(cfg["xlsx"])
    out_dir = resolve(cfg["out"])
    for p, label in ((tpl, "模板 PSD"), (xlsx, "产品表")):
        if not p.exists():
            raise SystemExit(f"{label}不存在：{p}")

    stamp = time.strftime("%Y%m%d-%H%M%S")
    work = WORK_ROOT / f"run-{stamp}"
    img_dir = work / "img"
    img_dir.mkdir(parents=True, exist_ok=True)

    print(f"[1/5] 读表格 {xlsx.name}")
    data = xlsx_read.extract(str(xlsx), cfg.get("sheet", ""), str(img_dir))
    for w in data["warnings"]:
        print("      警告:", w)
    rows = build_rows(data, cfg)
    print(f"      工作表「{data['sheet']}」共 {len(rows)} 行，图片列 {data['image_cols']}")
    if len(data.get("sheets", [])) > 1:
        print(f"      提示：这个 xlsx 还有 {len(data['sheets']) - 1} 个工作表没读，"
              f"需要用别的表就在配置里写 \"sheet\": \"表名\"")

    # 列名写错会静默出一堆「还是模板原文」的图，必须在启动 PS 之前挡掉
    fatal, warns = check_fields(cfg, data["header"])
    for w in warns:
        print("      警告:", w)
    if fatal:
        print("\n配置里的列名对不上表格，先改配置再跑：")
        for f in fatal:
            print("  ×", f)
        print("\n表格实际列名：", "、".join(data["header"]))
        print("（想让某个层保留模板原文，就不要给它写 texts 条目，而不是把 from 留空）")
        raise SystemExit(1)

    if len(cfg.get("images", [])) > 1:
        print("      注意：配置了多个图片位，但每一行只有一张图，"
              "所有图片位都会填同一张；要各填各的请拆成多次运行")

    # 生成任务
    jobs = []
    skipped = []
    empty_rows = 0
    img_key = cfg["images"][0]["from"] if cfg.get("images") else ""
    for rec in rows:
        v = rec["values"]
        title = v.get(cfg.get("title_field", "商品名称+型号"), "")
        img = rec["images"].get(img_key, "")
        if not title and not img:
            empty_rows += 1
            continue
        if not img:
            skipped.append({"row": rec["row"], "why": "缺产品图", "title": title})
            if cfg.get("skip_missing_image", True):
                continue
        jobs.append((rec, img))
    if a.limit:
        jobs = jobs[: a.limit]
    if not jobs:
        raise SystemExit("没有可生成的任务：请检查标题列/图片列是否配对")

    fmt = str(cfg.get("format", "jpg")).lower().lstrip(".")
    if fmt in ("jpeg", "jpe"):
        fmt = "jpg"
    if fmt not in ("jpg", "png"):
        raise SystemExit(f"format 只支持 jpg / png，配置里写的是「{cfg.get('format')}」")

    print(f"[2/5] 准备 {len(jobs)} 个任务")
    if skipped or empty_rows:
        extra = f"，{empty_rows} 行整行为空" if empty_rows else ""
        print(f"      注意：表里 {len(rows)} 行，其中 {len(skipped)} 行缺产品图{extra}，"
              f"都没进任务（报告 skipped 段有行号）")
    shutil.copy2(tpl, work / "template.psd")
    tasks = []
    used_names = {}
    for i, (rec, img) in enumerate(jobs, start=1):
        v = rec["values"]
        idx = v.get("序号") or str(i)
        ext = os.path.splitext(img)[1].lower() or ".jpg"
        local_img = work / f"p{i:03d}{ext}"
        shutil.copy2(img, local_img)

        name_tpl = cfg.get("naming", "{序号}_{title}")
        base = name_tpl.replace("{序号}", str(idx)).replace("{title}", v.get("商品名称+型号", ""))
        base = re.sub(r"\{([^}]+)\}", lambda m: str(v.get(m.group(1), "")), base)

        # safe_name 截到 60 字，长型号容易撞名；撞了不处理会互相覆盖，
        # 报告还写着「全部成功」
        stem = safe_name(base, f"item{i}")
        if stem in used_names:
            used_names[stem] += 1
            stem = f"{stem}_{used_names[stem]}"
        else:
            used_names[stem] = 1
        out_name = stem + "." + fmt

        texts = []
        for t in cfg.get("texts", []):
            field = t["from"]
            val = v.get(field, "")
            if t.get("number"):
                val = to_number(val)
            if val == "":
                skipped.append({"row": rec["row"], "why": f"字段「{field}」为空", "title": base})
                continue
            item = {k: t[k] for k in ("layer", "maxWidth", "maxHeight", "minRatio",
                                      "align", "overflow", "panel") if k in t}
            item["value"] = val
            texts.append(item)

        images = []
        for im in cfg.get("images", []):
            item = {"layer": im["layer"], "path": str(local_img).replace("\\", "/")}
            for k in ("box", "mode", "hide", "mask", "clamp",
                      "gap", "minKeep", "vAlign"):
                if k in im:
                    item[k] = im[k]
            images.append(item)

        tasks.append({"id": f"{i:03d}", "outName": out_name, "row": rec["row"], "texts": texts, "images": images})

    task_cfg = {
        "template": str(work / "template.psd").replace("\\", "/"),
        "outDir": str(work / "out").replace("\\", "/"),
        "format": fmt,
        "quality": cfg.get("quality", 10),
        "push": cfg.get("push", []),
        "imageGap": cfg.get("imageGap", 14),
        "jobs": tasks,
    }
    (work / "tasks.json").write_text(json.dumps(task_cfg, ensure_ascii=False, indent=2), encoding="utf-8")

    jsx = (HERE / "fill.jsx").read_text(encoding="utf-8")
    jsx = (jsx.replace("__CFG__", str(work / "tasks.json").replace("\\", "/"))
              .replace("__LOG__", str(work / "fill_log.txt").replace("\\", "/"))
              .replace("__RES__", str(work / "fill_result.json").replace("\\", "/")))
    bad = [ln for ln in jsx.splitlines() if any(ord(c) > 127 for c in ln)]
    if bad:
        raise SystemExit("脚本里出现非 ASCII 字符，PS 会读不了：\n  " + bad[0][:120] +
                         "\n请把工作目录设成纯英文路径（环境变量 PSD_BATCH_TMP）")
    (work / "run.jsx").write_text(jsx, encoding="utf-8")

    if a.dry_run:
        print(f"[dry-run] 任务已生成：{work / 'tasks.json'}")
        for t in tasks[:5]:
            print("  ", t["id"], t["outName"], [x["layer"] for x in t["texts"]])
        return

    ps = find_ps(a.ps)
    if not ps:
        raise SystemExit("找不到 Photoshop，请用 --ps 指定完整路径")
    print(f"[3/5] 启动 Photoshop：{ps}")

    res_path = work / "fill_result.json"
    timeout = max(120, 30 * len(tasks) + 90)
    already = ps_running()
    if already and not a.force:
        raise SystemExit(
            "Photoshop 正开着，先关掉它再跑。\n"
            "原因：PS 是单实例程序，脚本只能借用你这个实例；跑完脚本会执行 app.quit()，\n"
            "      你自己开着、还没保存的文档会被一起关掉。\n"
            "      确认没有未保存的东西，可以加 --force 跳过这个检查。"
        )
    if already:
        print("      --force：Photoshop 已在运行，跑完会被关闭，请确认自己的文档已保存")

    def launch_cmd():
        """Windows 直接执行 exe；macOS 的 PS 在 .app 包里，必须让 open 去拉，
        直接执行 Contents/MacOS 下的二进制不会把 -r 参数传进已注册的实例。"""
        if IS_MAC:
            b = Path(ps).resolve()
            for parent in b.parents:
                if parent.suffix == ".app":
                    return ["open", "-a", str(parent), "--args", "-r", str(work / "run.jsx")]
        return [ps, "-r", str(work / "run.jsx")]

    def launch():
        # 工作目录钉死在临时目录，别让 PS 把 NVIDIA/缓存日志写进 skill 文件夹
        subprocess.Popen(launch_cmd(),
                         cwd=str(work),
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        end = time.time() + timeout
        while time.time() < end:
            if res_path.exists() and res_path.stat().st_size > 0:
                return True
            time.sleep(2)
        return False

    ok = launch()
    if not ok and already and not a.no_retry:
        # 最典型的跨机失败：对方 PS 开着，脚本被吞掉。清掉重来一次。
        print("      超时。检测到 Photoshop 原本就在运行，关闭后重试一次")
        if kill_ps():
            ok = launch()
    if not ok:
        print("      超时：PS 没有返回结果")
        print("      日志：", (work / "fill_log.txt"))
        tail = ""
        try:
            lines = (work / "fill_log.txt").read_text(encoding="utf-8", errors="replace").splitlines()
            tail = "\n".join("        " + x for x in lines[-12:])
        except Exception:
            pass
        if tail:
            print("      日志末尾：")
            print(tail)
        print("      排查：1) Photoshop 是否被其他窗口占用 2) 是否被杀毒软件拦截脚本"
              " 3) 模板是否有未栅格化的超大智能对象")
        raise SystemExit(2)
    time.sleep(1)

    result = None
    for _ in range(6):
        try:
            result = json.loads(res_path.read_text(encoding="utf-8"))
            break
        except (json.JSONDecodeError, UnicodeDecodeError):
            time.sleep(0.5)
    if result is None:
        raise SystemExit(f"PS 返回的结果文件不完整（脚本可能中途崩溃）：{res_path}\n"
                         f"日志：{work / 'fill_log.txt'}")
    meta = result.get("meta") or {}
    missing = meta.get("missingFonts") or []
    if missing:
        print("      ⚠ 缺字体：" + "、".join(missing))
        print("        排版会与模板不一致，请把字体装到本机（或改模板字体）后重跑")
    print(f"[4/5] PS 执行完毕：成功 {result['ok']}，失败 {result['fail']}")
    if result.get("errors"):
        for e in result["errors"]:
            print("      错误:", e)

    print(f"[5/5] 收集成品到 {out_dir}")
    out_dir.mkdir(parents=True, exist_ok=True)
    report = {"template": str(tpl), "xlsx": str(xlsx), "out": str(out_dir),
              "canvas": [meta.get("w"), meta.get("h")],
              "missingFonts": missing,
              "ok": 0, "fail": 0, "files": [], "warnings": [], "skipped": skipped}
    for mf in missing:
        report["warnings"].append(f"缺字体 {mf}：排版可能与模板不一致")
    for jr in result["jobs"]:
        src = Path(jr["out"])
        if jr.get("written") and src.exists():
            dst = out_dir / Path(jr["out"]).name
            try:
                shutil.copy2(src, dst)
            except Exception as e:
                report["fail"] += 1
                report.setdefault("failed", []).append(
                    {"id": jr["id"], "why": f"复制到输出目录失败：{e}"})
                for w in jr.get("warnings", []):
                    report["warnings"].append(f"{jr['id']}: {w}")
                continue
            layout = []
            for t in jr.get("texts", []):
                layout.append({"layer": t["layer"], "anchor": t.get("anchor"),
                               "panel": t.get("panel") or None, "box": t["box"]})
            for i in jr.get("images", []):
                layout.append({"layer": i["layer"], "kind": "image", "vAlign": i.get("vAlign"),
                               "box": i["box"]})
            report["files"].append({"id": jr["id"], "file": dst.name,
                                    "size": dst.stat().st_size, "layout": layout})
            report["ok"] += 1
        else:
            report["fail"] += 1
            # 失败必须能说清是哪张、为什么，否则用户只知道「少了三张」
            report.setdefault("failed", []).append({
                "id": jr["id"], "out": Path(jr["out"]).name,
                "why": "PS 没有导出这张（图层找不到 / 图片缺失 / 导出被拒）",
                "detail": jr.get("warnings", [])[-3:]})
        for w in jr.get("warnings", []):
            report["warnings"].append(f"{jr['id']}: {w}")

    (out_dir / "套版报告.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"      完成 {report['ok']} 张，失败 {report['fail']} 张")
    if report.get("failed"):
        print("      失败清单（详见报告 failed 段）：")
        for f in report["failed"][:8]:
            print(f"        - {f['id']}  {f.get('why', '')}")
    if skipped:
        n_rows = len({s["row"] for s in skipped})
        print(f"      跳过 {n_rows} 行（缺图或字段为空），详见报告 skipped 段")
    if not a.keep_work:
        shutil.rmtree(work, ignore_errors=True)
    print("      输出目录：", out_dir)


if __name__ == "__main__":
    main()
