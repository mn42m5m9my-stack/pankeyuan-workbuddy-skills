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
import psd_probe   # noqa: E402

# 图片预处理是可选增强：没装 Pillow 时 img_prep 内部会自己降级成直接拷贝
try:
    import img_prep  # noqa: E402
except Exception:
    img_prep = None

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
# 空格也必须换掉：PS 的 SaveForWeb 会把文件名里的空格写成 "-"，
# Python 侧再按原名找导出文件就会误判「导出失败」。全角/不间断空格同理。
ILLEGAL = re.compile(r'[\\/:*?"<>|\s]+')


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
VIRTUAL_FIELDS = {"$直降", "$序号", "序号", "$品牌", "$标题"}


PUNCT_BREAK = "，。、；：,.;:!?！？|/ "
# 破折点：允许断在这里，但符号本身留在上一行末尾（不影响可读性）
SOFT_BREAK = "+＋~～·"
CLOSERS = "）】」』”’》"
OPENERS = "（【「『“‘《"


def wrap_text(s, limit, by_punct=True):
    """把长卖点按字数断行。断点优先落在标点/加号上，每行长度均衡，
    并且不把数字劈成两半、不把收尾括号丢到下一行行首。"""
    s = str(s).replace("\r\n", "\n").replace("\r", "\n").strip()
    if limit <= 0:
        return s
    out = []
    for para in s.split("\n"):
        para = para.strip()
        if not para:
            continue
        if len(para) <= limit:
            out.append(para)
            continue
        rest = para
        # 允许最后一行溢出 2 个字，比把「柜（套餐）」硬掰成两行好看
        while len(rest) > limit + 2:
            # 每切一刀都按剩余长度重算行宽，否则前面断得早、后面会崩成一行一个字
            rows_left = -(-len(rest) // limit)
            size = -(-len(rest) // rows_left)
            cut = -1
            if by_punct:
                # 断点不能离目标太远，否则会切出「6椅+」这种三个字一行
                lo = max(3, int(size * 0.6))
                hi = min(limit, len(rest) - 1)
                for i in range(hi, lo - 1, -1):
                    if rest[i - 1] in PUNCT_BREAK or rest[i - 1] in SOFT_BREAK:
                        cut = i
                        break
            if cut < 0:
                cut = min(size, len(rest) - 1)
                # 别把「Y3000FVP」「DL20F」这类字母数字型号从中间劈开：
                # 往后吞到这一串结束，最多多吞 8 个字符。中文不参与（isascii 为假）。
                extra = 0
                while (cut < len(rest) - 1
                       and rest[cut - 1].isascii() and rest[cut - 1].isalnum()
                       and rest[cut].isascii() and rest[cut].isalnum()
                       and extra < 8):
                    cut += 1
                    extra += 1
            if cut < len(rest) and rest[cut] in CLOSERS:
                cut += 1          # 「（套餐）」的右括号跟着上一行走
            while cut > 2 and rest[cut - 1] in OPENERS:
                cut -= 1          # 左括号不留行尾
            head = rest[:cut].strip().rstrip("".join(c for c in PUNCT_BREAK if c != " "))
            if head:
                out.append(head)
            rest = rest[cut:].lstrip(" " + PUNCT_BREAK + SOFT_BREAK)
        if rest:
            out.append(rest)
    return "\n".join(out)


def parse_only(spec):
    """--only 3,5-8 -> {3,5,6,7,8}；空字符串表示不筛"""
    sel = set()
    for part in str(spec).replace("，", ",").split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            lo, _, hi = part.partition("-")
            try:
                for x in range(int(lo), int(hi) + 1):
                    sel.add(x)
            except ValueError:
                raise SystemExit(f"--only 写法不对：{part}（示例：3,5-8）")
        else:
            try:
                sel.add(int(part))
            except ValueError:
                raise SystemExit(f"--only 写法不对：{part}（示例：3,5-8）")
    return sel


def safe_name(s, fallback="item"):
    s = ILLEGAL.sub("_", str(s or "")).strip().strip(".")
    return (s[:60] or fallback)

def check_fields(cfg, header):
    """配置里的 from 拼错列名时，脚本原本静默当成空值，出图保留模板原文，
    用户以为跑成功了。所以在开跑前挡掉，并给出最接近的列名。"""
    known = list(header)
    fatal, warns = [], []

    def probe(where, layer, field, label="from"):
        if not field:
            fatal.append(f"{where}「{layer}」没有写 {label}")
            return
        if field in known or field in VIRTUAL_FIELDS:
            return
        hint = difflib.get_close_matches(field, known, n=1, cutoff=0.4)
        tail = f"，是不是「{hint[0]}」？" if hint else f"；表头为：{'、'.join(known[:12])}"
        fatal.append(f"{where}「{layer}」的 {label}=「{field}」在表里不存在{tail}")

    for t in cfg.get("texts", []):
        probe("文本层", t.get("layer", ""), t.get("from", ""))
        if t.get("prefixFrom"):
            probe("文本层前缀", t.get("layer", ""), t["prefixFrom"], "prefixFrom")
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


def fmt_num(x):
    """数字转字符串：整数不加 .00，有小数就保留到有意义的那一位。"""
    try:
        s = ("%.4f" % float(x)).rstrip("0").rstrip(".")
    except (TypeError, ValueError):
        return str(x)
    return s if s else "0"


def brand_cfg(cfg):
    """品牌配置归一化。字符串写法等价于整批固定品牌。"""
    b = cfg.get("brand")
    if isinstance(b, str):
        return {"fixed": b}
    return b if isinstance(b, dict) else {}


def build_rows(data, cfg):
    """把表格行变成派生字段齐全的记录。

    $直降（Pro）：一行里有多个价格时，取**最高价 − 最低价**，保留小数。
    参与计算的价格列：配置写 "cutFrom": ["日常价", "活动价"] 就用指定列；
    不写则自动认领——列名带「价」/「价格」且不是直降本身的列（「评价」除外）。

    $品牌 / $标题（Pro）：商品标题必须带品牌名。品牌来源有两个：表格里含
    「品牌」的列，或配置 brand.fixed（整批同一品牌）。两个都没有、或某些行
    是空的，都记进 issues 交给上层拦下来——标题没品牌的图发出去就是废图。
    """
    header = [str(c) for c in (data.get("header") or [])]
    cut_from = cfg.get("cutFrom")
    if cut_from:
        price_cols = [str(c) for c in cut_from]
    else:
        price_cols = []
        for c in header:
            low = c.lower()
            if "直降" in c or c.startswith("$") or "评价" in c:
                continue
            if "价" in c or "price" in low or "价格" in c:
                price_cols.append(c)

    bcfg = brand_cfg(cfg)
    in_title = bcfg.get("inTitle", True)
    sep = str(bcfg.get("separator", " "))
    pos = str(bcfg.get("position") or "front").lower()
    fixed = str(bcfg.get("fixed") or "").strip()
    brand_col = str(bcfg.get("field") or "").strip()
    if not brand_col and in_title:
        for c in header:
            if "品牌" in c:
                brand_col = c
                break
    title_field = cfg.get("title_field", "商品名称+型号")

    issues = []
    if in_title and not brand_col and not fixed:
        issues.append(
            "标题必须带品牌名，但没找到品牌来源：\n"
            "    x 表格里没有含「品牌」的列\n"
            "    x 配置里也没写 brand.fixed\n"
            "  两种解法：\n"
            "    1) 表里加一列「品牌」，每行填上\n"
            '    2) 整批同一品牌：配置写 "brand": {"fixed": "你的品牌"}\n'
            '  这批确实不需要品牌，写 "brand": {"inTitle": false} 关掉这条规则')

    rows = []
    missing = []
    for r in data["rows"]:
        vals = dict(r["values"])
        prices = []
        for c in price_cols:
            n = to_number(vals.get(c))
            if n:
                try:
                    prices.append(float(n))
                except ValueError:
                    pass
        vals["$直降"] = ""
        if len(prices) >= 2:
            diff = max(prices) - min(prices)
            if diff > 0:
                vals["$直降"] = fmt_num(diff)

        brand = ""
        if brand_col:
            brand = str(vals.get(brand_col, "") or "").strip()
        if not brand:
            brand = fixed
        title = str(vals.get(title_field, "") or "").strip()
        vals["$品牌"] = brand
        if in_title and brand and title:
            vals["$标题"] = (brand + sep + title) if pos == "front" else (title + sep + brand)
        else:
            vals["$标题"] = title
        if in_title and not brand and (brand_col or fixed) and (title or any(v for v in vals.values())):
            missing.append({"row": r["row"], "title": title})

        vals["$序号"] = vals.get("序号", "")
        rows.append({"row": r["row"], "values": vals, "images": r["images"]})

    if missing and not bcfg.get("allowMissing", False):
        lines = ["    行 %s：%s" % (m["row"], m["title"] or "（标题也为空）")
                 for m in missing[:12]]
        if len(missing) > 12:
            lines.append("    ...另有 %d 行" % (len(missing) - 12))
        issues.append("以下 %d 行没有品牌名，标题按规则加不上品牌：\n%s\n"
                      "  补上品牌再跑；或者先看看效果，写 "
                      '"brand": {"allowMissing": true} 用原标题出图'
                      % (len(missing), "\n".join(lines)))

    return rows, issues


def find_unused_slots(tpl, used):
    """找出模板里「看起来是产品图位、但配置没用到」的层。

    这类层必须处理掉：一个双产品版式只填左边，右边会留着模板里原来那个产品，
    出图照样写「成功」，人不细看就把别人的产品一起发出去了。
    判定沿用 psd_probe 的图位规则（完整在画布内、纵向 4%~86%、面积 5%~70%），
    只有像素层与智能对象参与，形状层不算。
    """
    try:
        res = psd_probe.parse(str(tpl))
    except Exception:
        return [], []
    W, H = res["size"]
    canvas = W * H
    used = {str(u) for u in used}
    layers = res.get("image_layers", [])

    # 重名层不能碰：按名字定位会命中第一个，隐藏错了就是缺块
    seen = {}
    for l in layers:
        seen[l["name"]] = seen.get(l["name"], 0) + 1

    out = []
    used_boxes = []
    for l in layers:
        name = l["name"]
        if l.get("visible") and name in used and l.get("kind") in ("smartobject", "pixel"):
            used_boxes.append(l["bbox"])
        if not l.get("visible") or name in used:
            continue
        if l.get("kind") not in ("smartobject", "pixel"):
            continue
        if seen.get(name, 0) > 1:
            continue
        b = l["bbox"]
        w = b[2] - b[0]
        h = b[3] - b[1]
        if w <= 0 or h <= 0:
            continue
        # 和 psd_probe 识别主图位用同一套几何；放宽会误杀价格面板/装饰色条
        if b[0] < -2 or b[1] < -2 or b[2] > W + 2 or b[3] > H + 2:
            continue
        area = w * h
        if not (0.05 * canvas <= area <= 0.70 * canvas):
            continue
        if b[1] < H * 0.04 or b[3] > H * 0.86:
            continue
        if not (0.25 <= float(w) / h <= 4.0):
            continue
        out.append({"name": name, "box": b})
    return out, used_boxes


def write_html_report(report, out_dir):
    """把套版结果写成一页可视化 HTML：成品缩略图 + 图层落位 + 成功/失败/警告。

    单文件、离线可打开，直接发给领导或客户验收，比 JSON 报告专业。
    """
    import base64

    def thumb_b64(path, size=260):
        try:
            from PIL import Image
            im = Image.open(path)
            im.thumbnail((size, size), Image.LANCZOS)
            if im.mode not in ("RGB", "RGBA"):
                im = im.convert("RGB")
            import io
            buf = io.BytesIO()
            im.save(buf, "JPEG", quality=82)
            return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()
        except Exception:
            return ""

    def esc(s):
        return (str(s).replace("&", "&amp;").replace("<", "&lt;")
                .replace(">", "&gt;").replace('"', "&quot;"))

    cards = []
    for f in report.get("files", []):
        fp = out_dir / f["file"]
        img = thumb_b64(fp) if fp.exists() else ""
        rows = []
        for l in f.get("layout", []):
            if l.get("kind") == "image":
                label = "图片 " + l.get("layer", "")
            else:
                label = "文字 " + l.get("layer", "")
            box = l.get("box") or []
            pos = ("[%s,%s,%s,%s]" % tuple(box)) if len(box) == 4 else ""
            extra = l.get("anchor") or l.get("vAlign") or ""
            rows.append("<tr><td>%s</td><td>%s</td><td>%s</td></tr>"
                        % (esc(label), esc(pos), esc(extra or "—")))
        variants = ""
        if f.get("variants"):
            variants = "<div class=var>派生：" + "、".join(
                "%s（%s×%s）" % (esc(v["file"].split("/")[-1]),
                                 v.get("w", ""), v.get("h", ""))
                for v in f["variants"]) + "</div>"
        cards.append(
            '<div class=card><div class=thumb>%s</div>'
            '<div class=meta><div class=fname>%s</div>'
            '<div class=fsize>%s · %.0f KB</div>%s</div>'
            '<table>%s</table></div>'
            % (('<img src="%s">' % img) if img else '<div class=noimg>无图</div>',
               esc(f["file"]),
               "%s×%s" % (report.get("canvas", [0, 0])[0], report.get("canvas", [0, 0])[1])
               if not f.get("variants") else "主图",
               f["size"] / 1024.0,
               variants,
               "".join(rows)))

    failed_html = ""
    for x in report.get("failed", []):
        failed_html += '<li>%s：%s</li>' % (esc(x.get("id", "")), esc(x.get("why", "")))

    warn_html = "".join("<li>%s</li>" % esc(w) for w in report.get("warnings", []))

    html = """<!DOCTYPE html>
<html lang="zh"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>套版报告</title>
<style>
body{font-family:-apple-system,"Segoe UI","Microsoft YaHei",sans-serif;margin:0;background:#f5f6f8;color:#1f2937}
header{padding:24px 32px;background:#111827;color:#fff}
header h1{margin:0 0 6px;font-size:20px}
header .sub{color:#9ca3af;font-size:13px}
.stats{display:flex;gap:16px;padding:16px 32px;background:#fff;border-bottom:1px solid #e5e7eb}
.stat{font-size:14px}.stat b{font-size:22px;margin-right:4px}
.stat.ok b{color:#059669}.stat.fail b{color:#dc2626}.stat.warn b{color:#d97706}
main{padding:20px 32px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:16px}
.card{background:#fff;border:1px solid #e5e7eb;border-radius:10px;overflow:hidden}
.thumb{height:200px;display:flex;align-items:center;justify-content:center;background:#f9fafb;overflow:hidden}
.thumb img{max-width:100%%;max-height:200px;object-fit:contain}
.noimg{color:#9ca3af;font-size:13px}
.meta{padding:10px 12px}
.fname{font-size:13px;font-weight:600;word-break:break-all}
.fsize{font-size:12px;color:#6b7280;margin-top:2px}
.var{font-size:12px;color:#4f46e5;margin-top:4px}
table{width:100%%;border-collapse:collapse;font-size:12px}
td{padding:4px 12px;border-top:1px solid #f3f4f6;color:#374151}
td:last-child{text-align:right;color:#6b7280}
h2{font-size:15px;margin:28px 0 8px}
ul{margin:0;padding-left:20px;font-size:13px;color:#4b5563;line-height:1.7}
.empty{color:#9ca3af;font-size:13px}
</style></head><body>
<header><h1>PSD 批量套版 · 出图报告</h1>
<div class=sub>模板 %s &nbsp;·&nbsp; 表格 %s &nbsp;·&nbsp; 画布 %s×%s</div></header>
<div class=stats>
<div class="stat ok"><b>%d</b>成功</div>
<div class="stat fail"><b>%d</b>失败</div>
<div class="stat"><b>%d</b>派生</div>
<div class="stat warn"><b>%d</b>警告</div>
</div>
<main>
<h2>成品</h2>
<div class=grid>%s</div>
%s
%s
</main></body></html>""" % (
        esc(report.get("template", "")), esc(report.get("xlsx", "")),
        report.get("canvas", [0, 0])[0], report.get("canvas", [0, 0])[1],
        report.get("ok", 0), report.get("fail", 0), report.get("variants", 0),
        len(report.get("warnings", [])),
        "".join(cards) or '<div class=empty>没有成品</div>',
        '<h2>警告</h2><ul>%s</ul>' % (warn_html or '<li class=empty>无</li>'),
        ('<h2>失败</h2><ul>%s</ul>' % (failed_html or '<li class=empty>无</li>'))
        if report.get("failed") else "")
    (out_dir / "套版报告.html").write_text(html, encoding="utf-8")
    return out_dir / "套版报告.html"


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
    ap.add_argument("--resume", action="store_true",
                    help="断点续跑：输出目录里已经有的图直接跳过，只补没出的")
    ap.add_argument("--only", default="",
                    help="只跑表格里的指定行，如 3,5-8（行号就是 Excel 左侧的行号）")
    ap.add_argument("--keep-unused", action="store_true",
                    help="模板里没参与套版的图片位保留原图（默认自动隐藏）")
    ap.add_argument("--no-bg", action="store_true",
                    help="关闭产品图背景处理（纯色背景抠图 / 按内容裁边）")
    a = ap.parse_args()

    cfg_path = Path(a.config).resolve()
    cfg = load_cfg(cfg_path)

    def resolve(p):
        """配置里的相对路径按配置文件所在目录算，整个文件夹搬走也不散架"""
        q = Path(str(p))
        return q if q.is_absolute() else (cfg_path.parent / q)

    # 多模板连跑：一张表一次套多个模板（橱窗图 + 爆品图 + 详情页）。
    # 顺序复用单模板主流程，每个模板输出到各自的子目录，各带独立报告。
    templates = cfg.get("templates")
    if templates:
        print(f"[多模板] 共 {len(templates)} 个模板，逐个跑")
        ps_was_running = ps_running()
        import tempfile as _tf
        sub_stamp = time.strftime("%Y%m%d-%H%M%S")
        tmp_dir = Path(_tf.gettempdir()) / "psd-batch-pro-sub"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        for ti, sc in enumerate(templates, start=1):
            sub = dict(cfg)
            sub.pop("templates", None)
            sub.update(sc)
            tpl_stem = safe_name(str(Path(sc.get("template", "")).stem), f"模板{ti}")
            sub["out"] = str(Path(str(cfg["out"])) / f"{ti:02d}_{tpl_stem}")
            tmp_cfg = tmp_dir / f"{sub_stamp}-{ti}.json"
            tmp_cfg.write_text(json.dumps(sub, ensure_ascii=False, indent=2),
                               encoding="utf-8")
            print(f"      [{ti}/{len(templates)}] {sc.get('template')}")
            cmd = [sys.executable, str(HERE / "run_batch.py"), str(tmp_cfg)]
            if a.dry_run:
                cmd.append("--dry-run")
            if a.limit:
                cmd += ["--limit", str(a.limit)]
            if a.ps:
                cmd += ["--ps", str(a.ps)]
            if a.force:
                cmd.append("--force")
            if a.keep_work:
                cmd.append("--keep-work")
            if a.resume:
                cmd.append("--resume")
            if a.only:
                cmd += ["--only", a.only]
            rc = subprocess.call(cmd)
            if rc != 0:
                raise SystemExit(f"模板 {ti}（{tpl_stem}）跑失败，退出码 {rc}，中止")
            # app.quit() 后 PS 进程是异步退出的，下一个模板若立刻启动
            # 会误判「PS 正开着」；这里等它完全退出再继续。
            # 等 30 秒还没退（quit 被卡住是真实会发生的事），而 PS 又是
            # 本轮脚本自己启动的，就强杀兜底——否则整个连跑卡死在这。
            waited = False
            for _ in range(30):
                if not ps_running():
                    break
                waited = True
                time.sleep(1)
            if waited and ps_running() and not ps_was_running:
                print("      PS 未在 30 秒内退出，强制关闭后继续")
                kill_ps()
            try:
                tmp_cfg.unlink()
            except Exception:
                pass
        print("[多模板] 全部完成，输出在：", cfg["out"])
        return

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
    rows, brand_issues = build_rows(data, cfg)
    print(f"      工作表「{data['sheet']}」共 {len(rows)} 行，图片列 {data['image_cols']}")
    if brand_issues:
        print("\n品牌规则没通过，先处理再跑：")
        for iss in brand_issues:
            print("  " + iss)
        raise SystemExit(1)
    bc = brand_cfg(cfg)
    if bc.get("inTitle", True):
        bf = str(bc.get("field") or "").strip()
        if not bf:
            for c in data["header"]:
                if "品牌" in str(c):
                    bf = str(c)
                    break
        src = f"表格列「{bf}」" if bf else f"固定品牌「{bc.get('fixed')}」"
        print(f"      标题品牌：{src}，前缀拼接")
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

    # 每个图片位可以指向不同的列；没写 from 的沿用第一个图位的列
    img_specs = cfg.get("images", [])
    default_field = img_specs[0].get("from", "") if img_specs else ""
    fields = []
    for sp in img_specs:
        f = sp.get("from") or default_field
        sp["_field"] = f
        if f and f not in fields:
            fields.append(f)
    if len(img_specs) > 1:
        print(f"      多个图片位：{len(img_specs)} 个，取图列 "
              f"{'、'.join(fields) if fields else '（未指定）'}")

    # 模板里没参与的图位默认隐藏（双产品版式只填一个时，另一个留着模板原图）
    used_layers = [sp.get("layer", "") for sp in img_specs]
    unused, used_boxes = ([], []) if a.keep_unused else find_unused_slots(tpl, used_layers)
    if unused:
        print("      模板里还有 %d 个没参与套版的图片位：%s"
              % (len(unused), "、".join(u["name"] for u in unused)))
        print("      已自动隐藏，避免出图里挂着模板原来的产品（要保留原图加 --keep-unused）")
        bx = list(used_boxes) + [u["box"] for u in unused]
        if used_boxes:
            x1 = min(b[0] for b in bx); y1 = min(b[1] for b in bx)
            x2 = max(b[2] for b in bx); y2 = max(b[3] for b in bx)
            print("      想让这一个产品居中占满整块：把 images[0] 的 "
                  "\"box\" 写成 [%d,%d,%d,%d]、\"mode\" 写成 \"contain\"、\"clamp\" 写成 false" % (x1, y1, x2, y2))
            print("      （不加 clamp:false 的话，框会被夹回原图层大小，等于没改）")

    # 生成任务
    jobs = []
    skipped = []
    empty_rows = 0
    only = parse_only(a.only)
    filtered = 0
    for rec in rows:
        if only and rec["row"] not in only:
            filtered += 1
            continue
        v = rec["values"]
        title = v.get(cfg.get("title_field", "商品名称+型号"), "")
        got = {f: rec["images"].get(f, "") for f in fields}
        if not title and not any(got.values()):
            empty_rows += 1
            continue
        if not any(got.values()):
            skipped.append({"row": rec["row"], "why": "缺产品图", "title": title})
            if cfg.get("skip_missing_image", True):
                continue
        jobs.append((rec, got))
    if a.limit:
        jobs = jobs[: a.limit]
    if not jobs:
        if filtered:
            raise SystemExit(f"--only 指定的行在表里没找到（跳过了 {filtered} 行）")
        raise SystemExit("没有可生成的任务：请检查标题列/图片列是否配对")

    fmt = str(cfg.get("format", "jpg")).lower().lstrip(".")
    if fmt in ("jpeg", "jpe"):
        fmt = "jpg"
    if fmt not in ("jpg", "png"):
        raise SystemExit(f"format 只支持 jpg / png，配置里写的是「{cfg.get('format')}」")

    # 多格式导出：jpg 主图 + 透明 png 一次出；每一项可带自己的后缀
    fmts = []
    for f in (cfg.get("formats") or []):
        if isinstance(f, str):
            f = {"format": f, "suffix": ""}
        f2 = str(f.get("format", "jpg")).lower().lstrip(".")
        if f2 in ("jpeg", "jpe"):
            f2 = "jpg"
        if f2 not in ("jpg", "png"):
            raise SystemExit(f"formats 里的 format 只支持 jpg / png：{f}")
        suf = safe_name(str(f.get("suffix", "")), "")
        if suf and not suf.startswith(("_", "-")):
            suf = "_" + suf
        fmts.append({"format": f2, "suffix": suf})
    if not fmts:
        fmts = [{"format": fmt, "suffix": ""}]
    # 去重（同格式同后缀只导一次）
    seen_k = set()
    _dedup = []
    for x in fmts:
        k = (x["format"], x["suffix"])
        if k in seen_k:
            continue
        seen_k.add(k)
        _dedup.append(x)
    fmts = _dedup

    # 一套版多尺寸派生：主图 / 长图 / 高清一次出齐，尺寸按画布等比缩放
    sizes = []
    for sz in (cfg.get("sizes") or []):
        try:
            w = int(sz.get("w") or 0)
        except (TypeError, ValueError):
            raise SystemExit(f"sizes 里的 w 不是数字：{sz}")
        if w < 200 or w > 8000:
            raise SystemExit(f"sizes 里的 w 要在 200–8000 之间：{sz}")
        suffix = safe_name(sz.get("suffix") or f"_{w}px", f"_{w}px")
        if not suffix.startswith(("_", "-")):
            suffix = "_" + suffix
        sizes.append({"w": w, "suffix": suffix})

    # 画布宽，用于跳过「和主图同尺寸」的变体
    try:
        canvas_w = int(psd_probe.parse(str(tpl))["size"][0])
    except Exception:
        canvas_w = 0

    print(f"[2/5] 准备 {len(jobs)} 个任务" + (f"（另有 {filtered} 行被 --only 排除）" if filtered else ""))
    if skipped or empty_rows:
        extra = f"，{empty_rows} 行整行为空" if empty_rows else ""
        print(f"      注意：表里 {len(rows)} 行，其中 {len(skipped)} 行缺产品图{extra}，"
              f"都没进任务（报告 skipped 段有行号）")
    if sizes:
        print("      多尺寸派生：" + "、".join(f"{s['w']}px{s['suffix']}" for s in sizes))
    if len(fmts) > 1:
        print("      多格式导出：" + "、".join(
            f"{f['format']}{f['suffix'] or ''}" for f in fmts))
    shutil.copy2(tpl, work / "template.psd")

    # 图片预处理：纯色背景抠图 / 按内容裁边 / 按图框降采样
    bg_mode = "off" if a.no_bg else str(cfg.get("imageBg", "auto")).lower()
    if bg_mode not in ("auto", "off", "force"):
        bg_mode = "auto"
    trim = bool(cfg.get("imageTrim", True)) and bg_mode != "off"
    max_px = int(cfg.get("imageMaxPx", 0) or 0)
    if not max_px:
        try:
            max_px = max(1200, int(psd_probe.parse(str(tpl))["size"][0] * 2))
        except Exception:
            max_px = 1600
    bg_tol = cfg.get("imageBgTol")
    prep_notes = []
    cut_count = 0
    trim_count = 0

    tasks = []
    used_names = {}
    resumed = []
    for i, (rec, got) in enumerate(jobs, start=1):
        v = rec["values"]
        idx = v.get("序号") or str(i)

        # 每个图位按自己的列取图；文件名只用序号+列序，保证纯 ASCII
        local = {}
        for k, f in enumerate(fields, start=1):
            src_img = got.get(f, "")
            if not src_img:
                continue
            stem_img = work / f"p{i:03d}_{k}"
            if img_prep is not None:
                m = img_prep.prepare(src_img, str(stem_img) + ".png", bg=bg_mode,
                                     trim=trim, max_px=max_px, tol=bg_tol)
                local[f] = m["out"]
                if m.get("mode") == "cut":
                    cut_count += 1
                if m.get("trimmed"):
                    trim_count += 1
                if m.get("note"):
                    prep_notes.append(f"行{rec['row']}：{m['note']}")
            else:
                ext = os.path.splitext(src_img)[1].lower() or ".jpg"
                dst = str(stem_img) + ext
                shutil.copy2(src_img, dst)
                local[f] = dst

        name_tpl = cfg.get("naming", "{序号}_{title}")
        base = name_tpl.replace("{序号}", str(idx)).replace("{title}", v.get("商品名称+型号", ""))
        base = re.sub(r"\{([^}]+)\}", lambda m: str(v.get(m.group(1), "")), base)

        # 命名支持子目录：{分类}/{序号}_{商品} → 自动建子目录归档
        subdir = ""
        if "/" in base:
            parts = [p for p in base.split("/") if str(p).strip()]
            if len(parts) > 1:
                subdir = "/".join(safe_name(p, "_") for p in parts[:-1])
                base = parts[-1]

        # safe_name 截到 60 字，长型号容易撞名；撞了不处理会互相覆盖，
        # 报告还写着「全部成功」
        stem = safe_name(base, f"item{i}")
        if stem in used_names:
            used_names[stem] += 1
            stem = f"{stem}_{used_names[stem]}"
        else:
            used_names[stem] = 1
        out_name = f"{subdir + '/' if subdir else ''}{stem}{fmts[0]['suffix']}.{fmts[0]['format']}"

        # 断点续跑：这张已经出过就跳过，中断后重跑不用从头来过
        if a.resume and (out_dir / out_name).exists():
            resumed.append({"row": rec["row"], "file": out_name})
            continue

        texts = []
        for t in cfg.get("texts", []):
            field = t["from"]
            # 标题层自动换成带品牌前缀的 $标题（品牌规则开着时才不同）
            if field == cfg.get("title_field", "商品名称+型号") and v.get("$标题"):
                field = "$标题"
            val = v.get(field, "")
            if t.get("number"):
                val = to_number(val)
            # prefixFrom：把品牌名等前缀列拼到文案前面（如「萤石指纹锁 DL20F」）。
            # 源单元格里自带的换行在这个场景没有意义，统一压成空格再交给断行。
            pf = t.get("prefixFrom")
            if pf:
                brand = str(v.get(pf, "") or "").strip()
                if brand:
                    sep = str(t.get("prefixSep", " "))
                    val = brand + sep + str(val).replace("\r", " ").replace("\n", " ").strip()
            if val == "":
                skipped.append({"row": rec["row"], "why": f"字段「{field}」为空", "title": base})
                continue
            item = {k: t[k] for k in ("layer", "maxWidth", "maxHeight", "minRatio",
                                      "align", "overflow", "panel", "fixedRatio",
                                      "fit", "anchorBottom") if k in t}
            # fit=wrap：锁死模板原字号，超宽靠分行，不靠缩字
            if item.get("fit") == "wrap" and "fixedRatio" not in item:
                item["fixedRatio"] = 1
            # 长卖点按字数断行：PS 里一行被撑到画布外，比断行难看得多
            wr = t.get("wrap")
            if wr:
                if isinstance(wr, dict):
                    lim = int(wr.get("maxChars") or 0)
                    by_p = wr.get("byPunct", True)
                else:
                    lim = int(wr)
                    by_p = True
                val = wrap_text(val, lim, by_p)
            item["value"] = val
            texts.append(item)

        images = []
        for sp in img_specs:
            f = sp.get("_field") or default_field
            p = local.get(f)
            if not p:
                skipped.append({"row": rec["row"],
                                "why": f"图片列「{f}」这行没图",
                                "title": base})
                continue
            item = {"layer": sp["layer"], "path": p.replace("\\", "/")}
            for k in ("box", "mode", "mask", "clamp", "gap", "minKeep", "vAlign"):
                if k in sp:
                    item[k] = sp[k]
            # 伴随层 + 没参与套版的图位一起隐藏，出完图由 JSX 统一恢复
            hide = [h for h in sp.get("hide", [])]
            for u in unused:
                if u["name"] not in hide and u["name"] != sp.get("layer"):
                    hide.append(u["name"])
            if hide:
                item["hide"] = hide
            images.append(item)


        # 导出清单：附加格式（主图尺寸）+ 变体 × 格式（跳过与主图同尺寸的变体）
        exports = []
        for f in fmts[1:]:
            exports.append({"outName": f"{stem}{f['suffix']}.{f['format']}",
                            "format": f["format"]})
        for s in sizes:
            if canvas_w and abs(s["w"] - canvas_w) < 1:
                continue
            for f in fmts:
                exports.append({"outName": f"{stem}{s['suffix']}{f['suffix']}.{f['format']}",
                                "format": f["format"], "w": s["w"]})
        tasks.append({"id": f"{i:03d}", "outName": out_name, "row": rec["row"],
                      "subdir": subdir, "format": fmts[0]["format"],
                      "texts": texts, "images": images, "exports": exports})

    if not tasks:
        if resumed:
            print(f"      断点续跑：{len(resumed)} 张都已经出过，没有要补的")
            print("      输出目录：", out_dir)
            return
        raise SystemExit("没有可生成的任务（所有行的字段都为空）")

    if img_specs:
        if img_prep is None:
            print("      提示：没装 Pillow，产品图未做抠图/裁边/降采样"
                  "（装了就自动启用：pip install pillow）")
        else:
            bits = []
            if cut_count:
                bits.append(f"纯色背景抠图 {cut_count} 张")
            if trim_count:
                bits.append(f"按内容裁边 {trim_count} 张")
            if max_px:
                bits.append(f"长边压到 {max_px}px")
            if bits:
                print("      图片预处理：" + "，".join(bits))
            else:
                print("      图片预处理：未触发（背景非纯色，按原图直出）")
        for n in prep_notes[:5]:
            print("      ·", n)
        if len(prep_notes) > 5:
            print(f"      · 另有 {len(prep_notes) - 5} 条提示，见套版报告")

    task_cfg = {
        "template": str(work / "template.psd").replace("\\", "/"),
        "outDir": str(work / "out").replace("\\", "/"),
        "format": fmt,
        "quality": cfg.get("quality", 10),
        "push": cfg.get("push", []),
        "imageGap": cfg.get("imageGap", 14),
        # 有 fit=wrap 的文本时，文字优先：图允许让出更多空间（默认 0.62 -> 0.45）
        "imageMinKeep": cfg.get(
            "imageMinKeep", 0.45 if any(x.get("fit") == "wrap" for x in cfg.get("texts", [])) else 0.62),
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
    timeout = max(120, int(30 * len(tasks) * (1 + 0.6 * len(sizes))) + 90)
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
              "missingFonts": missing, "sizes": [s["w"] for s in sizes],
              "ok": 0, "fail": 0, "variants": 0, "resumed": resumed,
              "files": [], "warnings": [], "skipped": skipped}
    for mf in missing:
        report["warnings"].append(f"缺字体 {mf}：排版可能与模板不一致")
    for n in prep_notes:
        report["warnings"].append(n)
    if unused:
        report["hiddenImageSlots"] = [u["name"] for u in unused]
        report["warnings"].append(
            "以下图片位没参与套版、已自动隐藏：%s"
            % "、".join(u["name"] for u in unused))
    task_by_id = {t["id"]: t for t in tasks}
    job_warn = {jr["id"]: jr.get("warnings", []) for jr in result["jobs"]}
    work_out = Path(task_cfg["outDir"])
    for jr in result["jobs"]:
        src = Path(jr["out"])
        if jr.get("written") and src.exists():
            dst = out_dir / src.relative_to(work_out)
            dst.parent.mkdir(parents=True, exist_ok=True)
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
            entry = {"id": jr["id"], "file": str(dst.relative_to(out_dir)),
                     "size": dst.stat().st_size, "layout": layout, "variants": []}
            # 附加格式 + 派生尺寸：同一张成品的其他版本
            for vr in jr.get("variants", []):
                vsrc = Path(vr.get("out", ""))
                if vr.get("written") and vsrc.exists():
                    try:
                        vdst = out_dir / vsrc.relative_to(work_out)
                        vdst.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(vsrc, vdst)
                        entry["variants"].append({"file": str(vdst.relative_to(out_dir)),
                                                  "format": vr.get("format"),
                                                  "w": vr.get("w"), "h": vr.get("h"),
                                                  "size": vdst.stat().st_size})
                        report["variants"] += 1
                    except Exception as e:
                        report["warnings"].append(f"{jr['id']}: 附加导出复制失败 {vsrc.name}：{e}")
                else:
                    report["warnings"].append(
                        f"{jr['id']}: 附加导出没写出来 {vr.get('out')} {vr.get('error', '')}")
            report["files"].append(entry)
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

    # 出图清单：交差用。utf-8-sig 保证 Excel 双击打开不乱码
    import csv as _csv
    cw, ch = report["canvas"][0], report["canvas"][1]
    csv_path = out_dir / "出图清单.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as fh:
        wtr = _csv.writer(fh)
        wtr.writerow(["序号", "文件名", "表格行", "像素", "体积KB", "状态", "备注"])
        for f in report["files"]:
            t = task_by_id.get(f["id"], {})
            note = "；".join(x for x in job_warn.get(f["id"], [])[:3])
            wtr.writerow([f["id"], f["file"], t.get("row", ""), f"{cw}x{ch}",
                          f"{f['size'] / 1024:.0f}", "成功", note])
            for v in f.get("variants", []):
                wtr.writerow([f["id"], v["file"], t.get("row", ""), f"{v['w']}x{v['h']}",
                              f"{v['size'] / 1024:.0f}", "派生", ""])
        for x in report.get("failed", []):
            t = task_by_id.get(x["id"], {})
            wtr.writerow([x["id"], x.get("out", ""), t.get("row", ""), "", "",
                          "失败", x.get("why", "")])

    print(f"      完成 {report['ok']} 张，失败 {report['fail']} 张"
          + (f"，另派生 {report['variants']} 张" if report["variants"] else ""))
    if resumed:
        print(f"      断点续跑：跳过已存在的 {len(resumed)} 张")
    print(f"      清单：{csv_path.name}（Excel 直接打开）")
    html_path = write_html_report(report, out_dir)
    print(f"      报告：{html_path.name}（浏览器打开，成品缩略图 + 落位 + 告警）")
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
