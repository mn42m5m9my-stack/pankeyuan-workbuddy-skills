#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Illustrator 批量套版：按一份表格把 .ai 模板复制成 N 个画板，每个画板改文案。

用法：
  python ai_batch.py 配置.json [--limit N] [--dry-run] [--ai 路径]

配置（配置.json）示例：
{
  "template": "A:/人事/飞鹰计划姓名牌.ai",
  "xlsx":     "A:/人事/姓名贴名单.xlsx",
  "out":      "A:/人事/飞鹰计划姓名牌_批量.ai",
  "headerRow": 0,
  "fields": [
    {"matchContent": "王国平",  "from": "姓名",   "maxWidth": 200},
    {"matchContent": "集团CEO", "from": "事业部", "maxWidth": 120}
  ],
  "blankAs": ["/", "-", "无"],
  "cols": 6,
  "gap": 30,
  "naming": "{姓名}"
}

和 PSD 版的分工：PS 走 Photoshop ExtendScript（每个产品一张图）；
这里走 Illustrator（每个姓名一个画板，最后交一个多画板 .ai）。

Illustrator 是单实例：已经开着 Illustrator 时 `-r` 参数会被吞掉，脚本不执行。
所以跑之前必须关掉 Illustrator（和 PS 版的要求一致），脚本会自己检查。
"""

import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).parent
IS_WIN = os.name == "nt"

# AI 未打开时用来跑脚本；已打开时这个参数不会生效
AI_CANDIDATES = [
    r"A:/design software/Adobe Illustrator 2024/Support Files/Contents/Windows/Illustrator.exe",
    r"C:/Program Files/Adobe/Adobe Illustrator 2024/Support Files/Contents/Windows/Illustrator.exe",
    r"C:/Program Files/Adobe/Adobe Illustrator 2023/Support Files/Contents/Windows/Illustrator.exe",
]


def find_ai(explicit=""):
    if explicit:
        return explicit if Path(explicit).exists() else ""
    for p in AI_CANDIDATES:
        if Path(p).exists():
            return p
    # 兜底：各盘符下扫一层常见目录
    for drive in ("A:", "C:", "D:", "E:"):
        for base in (f"{drive}/design software", f"{drive}/Program Files/Adobe",
                     f"{drive}/Program Files"):
            try:
                for d in Path(base).glob("Adobe Illustrator*"):
                    exe = d / "Support Files/Contents/Windows/Illustrator.exe"
                    if exe.exists():
                        return str(exe).replace("\\", "/")
            except Exception:
                pass
    return ""


def ai_running():
    if not IS_WIN:
        return False
    try:
        out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq Illustrator.exe", "/NH"],
                             capture_output=True, text=True, errors="replace", timeout=15,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return "Illustrator.exe" in (out.stdout or "")
    except Exception:
        return False


def wait_ai_exit(timeout=40):
    """等 Illustrator 完全退出。

    脚本结尾的 app.quit() 是异步的，进程往往还要挂十几秒。这时候再启动
    新实例，参数会被转交给那个「正在退出」的实例，而且转交过程会把
    C:////Users////... 改写成 /Users/...，于是弹一个 File not found。
    """
    end = time.time() + timeout
    while time.time() < end:
        if not ai_running():
            return True
        time.sleep(1)
    return False


def kill_ai():
    if not IS_WIN:
        return
    try:
        subprocess.run(["taskkill", "/IM", "Illustrator.exe", "/F"], capture_output=True,
                       timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception:
        pass


def ascii_tmp():
    """工作目录必须是纯 ASCII：ExtendScript 按系统编码读脚本，中文路径会读失败"""
    root = os.environ.get("PSD_BATCH_TMP") or os.environ.get("TEMP") or "/tmp"
    try:
        root.encode("ascii")
    except UnicodeEncodeError:
        root = "C:/Windows/Temp" if IS_WIN else "/tmp"
    p = Path(root) / "ai-batch-fill"
    p.mkdir(parents=True, exist_ok=True)
    return p


def render_jsx(cfg_path, res_path):
    """把两个 ASCII 路径注入 JSX。脚本本身必须保持纯 ASCII。"""
    src = (HERE / "fill_ai.jsx").read_text(encoding="utf-8")
    out = (src.replace("__CFG__", str(cfg_path).replace("\\", "/"))
              .replace("__RES__", str(res_path).replace("\\", "/")))
    bad = [ln for ln in out.splitlines() if any(ord(c) > 127 for c in ln)]
    if bad:
        raise SystemExit("fill_ai.jsx 里出现非 ASCII 字符，Illustrator 会读不了：\n  "
                         + bad[0][:120])
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("config")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--ai", default="", help="Illustrator.exe 完整路径")
    ap.add_argument("--skip-suspect", action="store_true",
                    help="跳过疑似非姓名的长文本（如表格末尾的备注行）")
    a = ap.parse_args()

    cfg_path = Path(a.config).resolve()
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))

    def resolve(p):
        q = Path(str(p))
        return q if q.is_absolute() else (cfg_path.parent / q)

    tpl = resolve(cfg["template"])
    xlsx = resolve(cfg["xlsx"])
    out_ai = resolve(cfg["out"])
    for p, label in ((tpl, "模板 .ai"), (xlsx, "名单表格")):
        if not p.exists():
            raise SystemExit(f"{label}不存在：{p}")
    if tpl.suffix.lower() != ".ai":
        raise SystemExit(f"模板要是 .ai 文件，收到的是「{tpl.suffix}」：{tpl}")

    import xlsx_read

    work = ascii_tmp() / time.strftime("run-%Y%m%d-%H%M%S")
    work.mkdir(parents=True, exist_ok=True)

    print(f"[1/4] 读表格 {xlsx.name}")
    data = xlsx_read.extract(str(xlsx), cfg.get("sheet", ""), str(work / "img"),
                             header_row=cfg.get("headerRow", 0))
    for w in data["warnings"]:
        print("      警告:", w)
    print(f"      工作表「{data['sheet']}」共 {len(data['rows'])} 行 | 表头："
          + "、".join(data["header"]))

    # fields 支持一次替换多个文本框；只写 text 时等价于单字段（兼容旧配置）
    fields = cfg.get("fields") or []
    if not fields and cfg.get("text"):
        fields = [dict(cfg["text"])]
    if not fields:
        raise SystemExit("配置里要用 fields（或旧写法 text）指定至少一个文本框映射")
    for f in fields:
        if not f.get("matchContent"):
            raise SystemExit("每个 field 都要写 matchContent（模板里那个文本框的原内容）")
        if not f.get("from"):
            raise SystemExit(f"field「{f['matchContent']}」没写 from（取表格哪一列）")
        if f["from"] not in data["header"]:
            raise SystemExit(f"field 的 from=「{f['from']}」不在表头里；表头为："
                             + "、".join(data["header"]))
    field = fields[0]["from"]
    blanks = cfg.get("blankAs", ["/", "-", "无", "N/A"])

    naming = cfg.get("naming", "{%s}" % field)
    rows, skipped, suspect = [], [], []
    max_len = int(cfg.get("suspectNameMaxLen", 8))
    for r in data["rows"]:
        v = dict(r["values"])
        values = {k: str(v.get(k, "") or "").strip() for k in data["header"]}
        val = values.get(field, "")
        if not val:
            skipped.append({"row": r["row"], "why": "空值"})
            continue
        # 名单表末尾常混着「在设计20张空白的」这种备注，字数和姓名不是一个量级
        if len(val) > max_len and "·" not in val and "•" not in val:
            suspect.append({"row": r["row"], "value": val})
            continue
        label = naming
        label = label.replace("{%s}" % field, val)
        label = re.sub(r"\{([^}]+)\}", lambda m: str(values.get(m.group(1), "")), label)
        rows.append({"value": val, "values": values, "label": _safe(label, val)})

    if suspect and not a.skip_suspect:
        print(f"\n以下 {len(suspect)} 行文字太长，不像姓名（多半是表格末尾的备注）：")
        for s in suspect[:10]:
            print(f"    行 {s['row']}：{s['value']}")
        print('  确认是备注就加 --skip-suspect 跳过；真的是长姓名就把 suspectNameMaxLen 调大')
        raise SystemExit(1)

    if a.limit:
        rows = rows[: a.limit]
    if not rows:
        raise SystemExit("没有可生成的行")

    print(f"[2/4] 准备 {len(rows)} 个画板"
          + (f"（跳过空值 {len(skipped)} 行）" if skipped else "")
          + (f"（跳过疑似备注 {len(suspect)} 行）" if suspect else ""))
    for f in fields:
        print(f"      文本框「{f['matchContent']}」← 表格列「{f['from']}」"
              + (f"（字宽上限 {f['maxWidth']}pt）" if f.get("maxWidth") else ""))
    print(f"      输出：{out_ai}")

    job_fields = []
    for f in fields:
        jf = {
            "matchContent": str(f["matchContent"]),
            "from": str(f["from"]),
            "maxWidth": float(f.get("maxWidth", 0) or 0),
            "blankAs": blanks,
        }
        if f.get("color"):
            jf["color"] = [float(x) for x in f["color"]]
        job_fields.append(jf)
    job = {
        "template": str(tpl).replace("\\", "/"),
        "out": str(out_ai).replace("\\", "/"),
        "rows": rows,
        "cols": int(cfg.get("cols", 6)),
        "gap": float(cfg.get("gap", 30)),
        "fields": job_fields,
        "recolorWhite": bool(cfg.get("recolorWhite", False)),
        "text": {           # 兼容旧版 fill_ai.jsx
            "matchContent": job_fields[0]["matchContent"],
            "maxWidth": job_fields[0]["maxWidth"],
        },
    }
    cfg_json = work / "job.json"
    cfg_json.write_text(json.dumps(job, ensure_ascii=False, indent=2), encoding="utf-8")
    res_path = work / "result.json"
    jsx_path = work / "run.jsx"
    jsx_path.write_text(render_jsx(cfg_json, res_path), encoding="utf-8")

    if a.dry_run:
        print(f"[dry-run] 作业已生成：{cfg_json}")
        for r in rows[:5]:
            bits = " / ".join(f"{f['from']}={r['values'].get(f['from'], '')}" for f in fields)
            print("   ", r["label"], "<-", bits)
        return

    print("[3/4] 启动 Illustrator")
    if ai_running():
        print("      检测到 Illustrator 还在运行，等它退出（最多 40 秒）…")
        if not wait_ai_exit(40):
            raise SystemExit(
                "Illustrator 一直没退出，请手动保存并关掉它再跑。\n"
                "原因：Illustrator 是单实例程序，命令行 -r 参数会被已开的实例接管，"
                "而且接管时会把路径改写成 Unix 风格，脚本根本找不到。"
            )
        print("      已退出，继续")
    exe = find_ai(a.ai)
    if not exe:
        raise SystemExit("找不到 Illustrator.exe，请用 --ai 指定完整路径")

    proc = subprocess.Popen([exe, "-r", str(jsx_path)],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    timeout = max(180, 8 * len(rows) + 120)
    print(f"      等待脚本完成（上限 {timeout} 秒）…")
    end = time.time() + timeout
    while time.time() < end:
        if res_path.exists() and res_path.stat().st_size > 0:
            break
        if proc.poll() is not None and not res_path.exists():
            time.sleep(3)
            if res_path.exists():
                break
            raise SystemExit("Illustrator 退出了但没留下结果文件：\n"
                             f"  脚本：{jsx_path}\n  作业：{cfg_json}")
        time.sleep(2)
    else:
        raise SystemExit(f"等待超时（{timeout} 秒）。可能是 Illustrator 弹了对话框，"
                         f"或 -r 参数没被接收。\n  脚本：{jsx_path}\n  日志：{res_path}")

    # 脚本自己 quit 了最好；没退干净就替它关，免得下次启动又被接管
    if ai_running():
        if not wait_ai_exit(8):
            kill_ai()
            wait_ai_exit(8)

    result = json.loads(res_path.read_text(encoding="utf-8"))
    print(f"[4/4] 完成：{result.get('artboards', 0)} 个画板"
          f" | 解锁 {result.get('unlocked', 0)} 个锁定层/对象"
          f" | 每张复制 {result.get('collected', 0)} 个对象")
    for w in result.get("warnings", [])[:8]:
        print("      提示:", w)
    if not result.get("ok"):
        print("      错误:", result.get("error"))
        print("      脚本日志：")
        for ln in result.get("log", [])[-8:]:
            print("        " + ln)
        raise SystemExit(2)
    print(f"      输出文件：{out_ai}")
    print(f"      脚本日志：")
    for ln in result.get("log", [])[-6:]:
        print("        " + ln)


def _safe(s, fallback):
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(s or "")).strip().strip(".")
    return s[:60] or fallback


if __name__ == "__main__":
    main()
