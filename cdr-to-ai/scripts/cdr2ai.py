#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
CDR → AI 转换引擎

用法：
  python cdr2ai.py check 文件.cdr --json
  python cdr2ai.py convert 文件.cdr --out ./输出目录 --mode edit --json
  python cdr2ai.py convert 文件.cdr --out ./输出目录 --mode outline --json

模式：
  edit    编辑优先：保留文字可编辑，便于改标题、价格、正文
  outline 外观优先：文字先转曲再导出，避免缺字体导致排版跑版（转曲后不能改字）

转换链路（按优先级自动选择，报告里注明实际走了哪条）：
  1. CorelDRAW COM 自动化 —— 本机装有 CorelDRAW 时优先走这条，原生导出 AI，保真度最高
  2. Inkscape —— CDR→PDF（--export-text-to-path 可转曲），PDF 兼容格式另存 .ai
  3. LibreOffice —— CDR→PDF，PDF 兼容格式另存 .ai（不支持转曲模式）

产物：
  <原名>.ai（单页）或 <原名>_P页码.ai（多页分文件）
  <原名>_预览_P页码.png
  转换报告.md / report.json
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile

AI_FILTER = 1305   # cdrFilter.cdrAI（传统 PostScript 版 AI，从 CorelDRAW 2022 类型库实测导出）
PDF_FILTER = 1333  # cdrFilter.cdrPDF == cdrAI9（AI 9+ 的 PDF 兼容格式）
CDR_FILTER = 1795  # cdrFilter.cdrCDR
TEXT_SHAPE = 6     # cdrShapeType.cdrTextShape


def _saveas(app, doc, path, filter_id):
    """Document.SaveAs 的正确签名是 (FileName, StructSaveAsOptions)"""
    opts = app.CreateStructSaveAsOptions()
    opts.Filter = filter_id
    opts.Overwrite = True
    doc.SaveAs(path, opts)

VERSION_NOTES = {
    "libcdr/LibreOffice 支持到 CDR X7（版本 17）",
    "CDR 2018+（版本 18 及以上）LibreOffice/Inkscape 打不开，需 CorelDRAW 原生转换或另存为 X7",
}


# ---------------------------------------------------------------- 预检

def _riff_info(raw):
    """解析 RIFF 容器的 CDR 头，返回 (版本字符, 描述)"""
    if len(raw) < 12 or raw[:4] != b"RIFF":
        return None, None
    if raw[8:11] != b"CDR":
        return None, None
    ch = raw[11:12]
    code = ch.decode("ascii", errors="replace")
    # 常见规律：'1'-'9' 即版本 1-9，字母按 A=10 递增（参考值，以实际打开为准）
    if code.isdigit():
        ver = int(code)
        desc = "CorelDRAW %d" % ver
    elif "A" <= code <= "Z":
        ver = 10 + ord(code) - ord("A")
        desc = "版本代码 %s（推测为版本 %d，%s）" % (code, ver, {13: "约 CDR 13",
              14: "约 CDR X4", 16: "约 CDR X6", 17: "约 CDR X7",
              18: "约 CDR 2018", 22: "约 CDR 2021", 24: "约 CDR 2022"}.get(ver, "仅参考"))
    else:
        ver = None
        desc = "版本代码 %s（非常见代码，以实际打开为准）" % code
    return ver, desc


def preflight(path):
    """文件预检：可读性、容器类型、版本、体积与风险提示"""
    rep = {"file": os.path.abspath(path), "readable": False,
           "container": None, "version": None, "version_desc": None,
           "size_mb": 0.0, "notes": [], "errors": []}
    if not os.path.isfile(path):
        rep["errors"].append("找不到文件：%s" % path)
        return rep
    rep["readable"] = True
    rep["size_mb"] = round(os.path.getsize(path) / 1048576.0, 2)
    with open(path, "rb") as fh:
        head = fh.read(64)
    if head[:4] == b"PK\x03\x04":
        rep["container"] = "zip（较新版本 CDR 的压缩容器）"
        try:
            import re
            import zipfile
            with zipfile.ZipFile(path) as z:
                names = z.namelist()
                rep["zip_entries"] = len(names)
                pages = sorted({int(m.group(1)) for n in names
                                for m in [re.match(
                                    r"(?:previews|content/data)/page(\d+)\.(?:png|dat)$",
                                    n, re.I)] if m})
                if pages:
                    rep["zip_pages"] = len(pages)
                    rep["notes"].append("容器内含 %d 页预览（第 %s 页起），打开后核对页数"
                                        % (len(pages), pages[0]))
                try:
                    xml = z.read("META-INF/textinfo.xml").decode("utf-8", "replace")
                    runs = re.findall(r"<TextRun[^>]*>([^<]*)</TextRun>", xml)
                    text = "".join(runs).strip()
                    if text:
                        rep["zip_text_sample"] = text[:60]
                        rep["notes"].append("文档含可编辑文字（样例：%s）"
                                            % (text[:24] + ("…" if len(text) > 24 else "")))
                except KeyError:
                    pass
                if any(n.lower() == "meta-inf/links.xml" for n in names):
                    try:
                        xml = z.read("META-INF/links.xml").decode("utf-8", "replace")
                        if "<linkInfo/>" not in xml.replace(" ", ""):
                            rep["notes"].append("文档含链接素材清单（links.xml），"
                                                "对方打开 AI 时若提示缺图，需要一并交付链接文件")
                    except Exception:
                        pass
        except Exception as e:
            rep["notes"].append("zip 容器解析失败（%s），不影响转换，转换时再看" % e)
    else:
        ver, desc = _riff_info(head)
        if ver is None and desc is None:
            rep["container"] = "非 RIFF/zip 头"
            rep["errors"].append("文件头不像 CDR（RIFF/zip 均不匹配），请确认扩展名和来源")
        else:
            rep["container"] = "RIFF（经典 CDR 容器）"
            rep["version"], rep["version_desc"] = ver, desc
    if rep["size_mb"] > 200:
        rep["notes"].append("文件较大（%.0f MB），转换耗时和内存占用会明显上升" % rep["size_mb"])
    return rep


# ---------------------------------------------------------------- 转换链路探测

def find_exe(candidates):
    for c in candidates:
        if c and os.path.isfile(c):
            return c
    return None


def find_inkscape():
    return find_exe([shutil.which("inkscape"),
                     r"C:\Program Files\Inkscape\bin\inkscape.exe",
                     r"C:\Program Files\Inkscape\inkscape.exe"])


def find_soffice():
    return find_exe([shutil.which("soffice"),
                     r"C:\Program Files\LibreOffice\program\soffice.exe",
                     r"C:\Program Files (x86)\LibreOffice\program\soffice.exe"])


def _is_ai(path):
    """AI 文件实质校验：新格式是 PDF，旧格式是 PostScript，伪装成功直接拦截"""
    try:
        with open(path, "rb") as fh:
            head = fh.read(8)
        return head[:4] == b"%PDF" or head[:5] == b"%!PS-"
    except OSError:
        return False


def _has_coreldraw():
    try:
        import win32com.client
        win32com.client.GetActiveObject("CorelDRAW.Application")
        return True
    except Exception:
        pass
    try:
        import win32com.client
        obj = win32com.client.Dispatch("CorelDRAW.Application")
        return obj is not None
    except Exception:
        return False


# ---------------------------------------------------------------- CorelDRAW 原生链路

def convert_via_coreldraw(path, out_dir, stem, mode, rep):
    """用 CorelDRAW 自己导出 AI：保真度最高，支持转曲模式"""
    import pythoncom
    import win32com.client
    pythoncom.CoInitialize()

    owned = False
    app = None
    doc = None
    try:
        try:
            app = win32com.client.GetActiveObject("CorelDRAW.Application")
            rep["chain"] = "CorelDRAW COM（附着到已打开的实例）"
        except Exception:
            app = win32com.client.Dispatch("CorelDRAW.Application")
            owned = True
            rep["chain"] = "CorelDRAW COM（新起后台实例）"
        try:
            app.Visible = False
        except Exception:
            pass

        doc = app.OpenDocument(os.path.abspath(path))
        pages = doc.Pages.Count
        rep["pages"] = pages
        try:
            rep["page_sizes"] = [
                [round(float(doc.Pages.Item(i + 1).SizeWidth), 1),
                 round(float(doc.Pages.Item(i + 1).SizeHeight), 1)]
                for i in range(pages)]
        except Exception:
            rep["page_sizes"] = None

        # 外观优先：全部文字转曲（ cdrTextShape=6 ）
        curved = 0
        if mode == "outline":
            for i in range(pages):
                page = doc.Pages.Item(i + 1)
                try:
                    shapes = page.Shapes.FindShapes(Type=TEXT_SHAPE, Recursive=True)
                except Exception:
                    shapes = page.Shapes.FindShapes("", TEXT_SHAPE, True)
                for s in shapes:
                    try:
                        s.ConvertToCurves()
                        curved += 1
                    except Exception:
                        pass
            rep["text_curved"] = curved
            if curved == 0:
                rep["notes"].append("没有找到可转曲的文字对象（可能原本已转曲）")

        ai_path = os.path.join(out_dir, stem + ".ai")
        if os.path.exists(ai_path):
            os.remove(ai_path)  # 双保险，避免"文件已存在"确认框卡住自动化
        _saveas(app, doc, ai_path, AI_FILTER)
        if not _is_ai(ai_path):
            raise RuntimeError("SaveAs 返回但文件头不是合法 AI/PDF，拒绝交付伪装成功的结果")
        rep["ai_files"] = [ai_path]

        # 另存一份 PDF：给预览图、字体提取和多页分文件用
        pdf_path = os.path.join(out_dir, stem + ".pdf")
        if os.path.exists(pdf_path):
            os.remove(pdf_path)
        try:
            _saveas(app, doc, pdf_path, PDF_FILTER)
        except Exception as e:
            pdf_path = None
            rep["notes"].append("PDF 副本导出失败（%s），预览图将不可用" % e)
        rep["pdf_ref"] = pdf_path
        if pdf_path:
            try:
                pdf_extras(pdf_path, out_dir, stem, rep)
            except Exception as e:
                rep["notes"].append("预览/字体提取失败：%s" % e)
        try:
            doc.Close()
        except Exception:
            pass
        doc = None
        return True
    finally:
        if owned and app is not None:
            try:
                app.Quit()
            except Exception:
                pass
        pythoncom.CoUninitialize()


# ---------------------------------------------------------------- 备选链路：Inkscape / LibreOffice

def _run(cmd, timeout=600):
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                       encoding="utf-8", errors="replace")
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def convert_via_inkscape(path, out_dir, stem, mode, rep):
    exe = find_inkscape()
    if not exe:
        return False
    pdf_path = os.path.join(out_dir, stem + ".pdf")
    cmd = [exe, os.path.abspath(path), "--export-type=pdf",
           "--export-filename=" + pdf_path]
    if mode == "outline":
        cmd.append("--export-text-to-path")
    code, log = _run(cmd)
    if code != 0 or not os.path.isfile(pdf_path):
        rep["notes"].append("Inkscape 转换失败：%s" % log.strip()[:300])
        return False
    rep["chain"] = "Inkscape → PDF（%s）" % ("文字已转曲" if mode == "outline" else "保留文字")
    return package_pdf(pdf_path, out_dir, stem, rep)


def convert_via_libreoffice(path, out_dir, stem, mode, rep):
    exe = find_soffice()
    if not exe:
        return False
    if mode == "outline":
        rep["notes"].append("LibreOffice 链路不支持转曲，本次按编辑优先处理；"
                            "如需转曲请改用 CorelDRAW 或 Inkscape 链路")
    code, log = _run([exe, "--headless", "--convert-to", "pdf",
                      "--outdir", out_dir, os.path.abspath(path)])
    pdf_path = os.path.join(out_dir, stem + ".pdf")
    if code != 0 or not os.path.isfile(pdf_path):
        rep["notes"].append("LibreOffice 转换失败：%s" % log.strip()[:300])
        return False
    rep["chain"] = "LibreOffice → PDF（保留文字）"
    return package_pdf(pdf_path, out_dir, stem, rep)


def pdf_extras(pdf_path, out_dir, stem, rep):
    """从 PDF 副本渲染各页预览图并提取字体清单"""
    import pymupdf
    rep.setdefault("previews", [])
    fonts = {}
    try:
        doc = pymupdf.open(pdf_path)
        for i, page in enumerate(doc):
            zoom = min(2.0, 1080.0 / max(1.0, page.rect.width))
            pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom))
            png = os.path.join(out_dir, "%s_预览_P%d.png" % (stem, i + 1))
            pix.save(png)
            if png not in rep["previews"]:
                rep["previews"].append(png)
            for f in page.get_fonts(full=True):
                # f = (xref, ext, type, basefont, name, encoding)
                base = f[3]
                fonts[base] = bool(f[1])  # ext 非空视为已嵌入
        doc.close()
    except Exception as e:
        rep["notes"].append("预览图/字体提取失败：%s" % e)
    rep["fonts"] = [{"name": k, "embedded": v} for k, v in sorted(fonts.items())]
    missing = [f["name"] for f in rep["fonts"] if not f["embedded"]]
    if missing:
        rep["notes"].append("以下字体在结果中未嵌入，对方电脑没装时会被替换，"
                            "转曲模式可规避：%s" % "、".join(missing))


def extract_zip_previews(path, out_dir, stem, rep):
    """CDR 2017+ zip 容器自带整页 PNG 预览，直接取出来最忠实于原稿显示"""
    if rep.get("previews"):
        return
    try:
        import re
        import zipfile
        with zipfile.ZipFile(path) as z:
            pages = sorted((int(m.group(1)), n) for n in z.namelist()
                           for m in [re.match(r"previews/page(\d+)\.png$", n, re.I)] if m)
            for num, name in pages:
                dst = os.path.join(out_dir, "%s_预览_P%d.png" % (stem, num))
                with z.open(name) as src, open(dst, "wb") as fh:
                    shutil.copyfileobj(src, fh)
                rep.setdefault("previews", []).append(dst)
            if pages:
                rep["notes"].append("预览图取自 CDR 容器内嵌的整页渲染，与原稿显示一致")
    except Exception:
        pass


def package_pdf(pdf_path, out_dir, stem, rep):
    """PDF 兼容打包为 .ai（单页 1 个 / 多页按页拆分），并渲染预览、提取字体"""
    from pypdf import PdfReader, PdfWriter
    import pymupdf

    reader = PdfReader(pdf_path)
    n = len(reader.pages)
    rep["pages"] = n
    try:
        box = reader.pages[0].mediabox
        rep["page_sizes"] = [[round(float(box.width), 1), round(float(box.height), 1)]]
    except Exception:
        rep["page_sizes"] = None

    rep["ai_files"] = []
    if n == 1:
        ai_path = os.path.join(out_dir, stem + ".ai")
        shutil.copyfile(pdf_path, ai_path)
        rep["ai_files"].append(ai_path)
    else:
        for i, page in enumerate(reader.pages):
            w = PdfWriter()
            w.add_page(page)
            ai_path = os.path.join(out_dir, "%s_P%d.ai" % (stem, i + 1))
            with open(ai_path, "wb") as fh:
                w.write(fh)
            rep["ai_files"].append(ai_path)
        rep["notes"].append("多页文档：LibreOffice/Inkscape 链路按原页序拆成 %d 个 AI 文件，"
                            "不合并不遗漏" % n)
    for f in rep["ai_files"]:
        if not _is_ai(f):
            raise RuntimeError("%s 文件头不是合法 AI/PDF，拒绝交付" % f)

    # 预览图 + 字体清单（PDF 视角）
    pdf_extras(pdf_path, out_dir, stem, rep)
    rep["pdf_ref"] = pdf_path
    return True


# ---------------------------------------------------------------- 报告

def write_report(rep, out_dir, stem, mode):
    lines = ["# CDR → AI 转换报告", ""]
    lines.append("- 源文件：%s" % rep.get("file", ""))
    lines.append("- 体积：%.2f MB" % rep.get("size_mb", 0))
    lines.append("- 版本：%s" % (rep.get("version_desc") or "未识别"))
    lines.append("- 转换链路：%s" % rep.get("chain", "未转换"))
    lines.append("- 模式：%s" % ("外观优先（文字转曲）" if mode == "outline" else "编辑优先（保留文字）"))
    if rep.get("text_curved") is not None:
        lines.append("- 转曲文字对象：%d 个" % rep["text_curved"])
    lines.append("- 页面数：%s" % rep.get("pages", "?"))
    if rep.get("page_sizes"):
        lines.append("- 页面尺寸：%s" % rep["page_sizes"])
    lines.append("")
    lines.append("## 产物")
    for f in rep.get("ai_files", []):
        lines.append("- AI：%s" % f)
    for f in rep.get("previews", []):
        lines.append("- 预览：%s" % f)
    if rep.get("pdf_ref"):
        lines.append("- PDF 副本：%s" % rep["pdf_ref"])
    if rep.get("fonts"):
        lines.append("")
        lines.append("## 字体清单（来自转换结果）")
        for f in rep["fonts"]:
            tag = "已嵌入" if f["embedded"] else "**未嵌入（对方需安装或转曲）**"
            lines.append("- %s：%s" % (f["name"], tag))
    if rep.get("notes"):
        lines.append("")
        lines.append("## 需人工复核")
        for n in rep["notes"]:
            lines.append("- " + n)
    if rep.get("errors"):
        lines.append("")
        lines.append("## 错误")
        for e in rep["errors"]:
            lines.append("- " + e)
    lines.append("")
    lines.append("> 说明：AI 文件为矢量格式，阴影/透明/特殊填充等效果在导出时可能被展开或栅格化；"
                 "颜色模式未做任何改动（CMYK/RGB 保持原样）。请打开预览图核对构图与文字。")
    md = os.path.join(out_dir, "转换报告.md")
    with open(md, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))
    js = os.path.join(out_dir, "report.json")
    with open(js, "w", encoding="utf-8") as fh:
        json.dump(rep, fh, ensure_ascii=False, indent=2, default=str)
    return md


# ---------------------------------------------------------------- 主流程

def do_convert(args):
    rep = preflight(args.image)
    mode = args.mode
    rep["mode"] = mode
    if rep["errors"]:
        return rep

    out_dir = os.path.abspath(args.out)
    os.makedirs(out_dir, exist_ok=True)
    stem = os.path.splitext(os.path.basename(args.image))[0]

    done = False
    if mode in ("edit", "outline"):
        try:
            done = convert_via_coreldraw(args.image, out_dir, stem, mode, rep)
        except Exception as e:
            rep["notes"].append("CorelDRAW 链路失败：%s" % str(e)[:300])
            done = False
    if not done:
        done = convert_via_inkscape(args.image, out_dir, stem, mode, rep)
    if not done:
        done = convert_via_libreoffice(args.image, out_dir, stem, mode, rep)
    if not done:
        rep["errors"].append(
            "三条链路都不可用：需要本机安装 CorelDRAW（已实测 2022 可用）、"
            "Inkscape 或 LibreOffice 之一。CorelDRAW 链路失败原因见上方 notes")
        return rep

    # 预检补充说明
    if rep.get("version") is not None and rep.get("version", 0) >= 18:
        rep["notes"].append("原文件为较新版本 CDR（2018+），LibreOffice/Inkscape 链路"
                            "无法直接读取，本次走的是 CorelDRAW 原生转换")
    if not rep.get("previews"):
        extract_zip_previews(args.image, out_dir, stem, rep)
    write_report(rep, out_dir, stem, mode)
    return rep


def main():
    ap = argparse.ArgumentParser(description="CDR → AI 转换引擎")
    sub = ap.add_subparsers(dest="cmd", required=True)

    ck = sub.add_parser("check", help="只做预检，不转换")
    ck.add_argument("image", help="CDR 文件路径")
    ck.add_argument("--json", action="store_true")

    cv = sub.add_parser("convert", help="预检 + 转换 + 报告")
    cv.add_argument("image", help="CDR 文件路径")
    cv.add_argument("--out", default="./cdr_ai_out", help="输出目录")
    cv.add_argument("--mode", choices=["edit", "outline"], default="edit",
                    help="edit=编辑优先（保留文字），outline=外观优先（转曲）")
    cv.add_argument("--json", action="store_true")

    args = ap.parse_args()
    if args.cmd == "check":
        rep = preflight(args.image)
    else:
        rep = do_convert(args)

    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=2, default=str))
    else:
        for k in ("container", "version_desc", "chain", "pages"):
            if rep.get(k):
                print("%s: %s" % (k, rep[k]))
        for f in rep.get("ai_files", []):
            print("AI -> " + f)
        for f in rep.get("previews", []):
            print("预览 -> " + f)
        for e in rep.get("errors", []):
            print("!! " + e)
        for n in rep.get("notes", []):
            print(" ! " + n)
    return 0 if not rep.get("errors") else 2


if __name__ == "__main__":
    sys.exit(main())
