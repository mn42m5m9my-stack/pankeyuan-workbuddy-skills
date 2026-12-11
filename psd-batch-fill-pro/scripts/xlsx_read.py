#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""零依赖读取产品表 xlsx：表头、行数据、单元格内嵌图片。

不依赖 openpyxl，直接解 xlsx 的 zip 结构，因此任何机器、任何 Python 3.8+ 都能跑。
支持：Excel 浮动图片（drawing 锚点）、WPS DISPIMG 嵌图、共享字符串、合并单元格。

用法：
  python xlsx_read.py "产品表.xlsx" --out data.json [--imgdir 图片目录] [--sheet 表名]

输出 JSON：
{
  "sheet": "...", "header_row": 1, "header": [...], "columns": [...],
  "rows": [{"row":2, "values":{...}, "images":{"图片":"路径"}}],
  "image_cols": [...], "warnings": [...]
}
"""
import argparse
import datetime
import json
import os
import posixpath
import re
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

NS = {
    "m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "pr": "http://schemas.openxmlformats.org/package/2006/relationships",
    "xdr": "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
}


def col_to_idx(letters):
    n = 0
    for ch in letters:
        n = n * 26 + (ord(ch) - 64)
    return n


def idx_to_col(n):
    s = ""
    while n > 0:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def split_ref(ref):
    m = re.match(r"([A-Z]+)(\d+)", ref.upper())
    if not m:
        return None, None
    return col_to_idx(m.group(1)), int(m.group(2))


def read_shared_strings(zf):
    try:
        root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
    except KeyError:
        return []
    out = []
    for si in root.findall("m:si", NS):
        # 富文本会有多个 r/t，也可能有拼音 rPh（要排除）
        parts = []
        for t in si.iter("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}t"):
            parts.append(t.text or "")
        out.append("".join(parts))
    return out


def read_sheet_paths(zf):
    """返回 [(sheet名, zip内路径), ...]，保持工作簿顺序。"""
    wb = ET.fromstring(zf.read("xl/workbook.xml"))
    rels = {}
    try:
        rroot = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
        for rel in rroot:
            rels[rel.get("Id")] = rel.get("Target", "")
    except KeyError:
        pass
    out = []
    for sh in wb.find("m:sheets", NS):
        name = sh.get("name")
        rid = sh.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id")
        target = rels.get(rid, "")
        target = target.lstrip("/")
        if target and not target.startswith("xl/"):
            target = "xl/" + target
        if target:
            out.append((name, target))
    return out


def read_date_styles(zf):
    """哪些 cellXfs 索引是日期格式。

    Excel 把 2026-11-01 存成整数序列号（46388），只带一个样式索引。不认样式的话，
    模板里的日期会被写成 46388——展会海报最常见的字段之一。
    """
    try:
        root = ET.fromstring(zf.read("xl/styles.xml"))
    except KeyError:
        return set()
    fmt_map = {}
    node = root.find("m:numFmts", NS)
    if node is not None:
        for nf in node.findall("m:numFmt", NS):
            try:
                fmt_map[int(nf.get("numFmtId"))] = nf.get("formatCode", "") or ""
            except (TypeError, ValueError):
                pass
    builtin = set(range(14, 23)) | {27, 30, 36, 45, 46, 47, 50, 57}
    out = set()
    xfs = root.find("m:cellXfs", NS)
    if xfs is None:
        return out
    for i, xf in enumerate(xfs.findall("m:xf", NS)):
        try:
            fid = int(xf.get("numFmtId", "0"))
        except (TypeError, ValueError):
            continue
        code = fmt_map.get(fid, "")
        plain = re.sub(r'"[^"]*"|\[[^\]]*\]', "", code)
        if fid in builtin or (plain and re.search(r"[yYmMdD]", plain) and not re.search(r"[#?]", plain)):
            out.add(i)
    return out


def serial_to_date(txt):
    """Excel 1900 日期系统：序列号 1 = 1900-01-01，用 1899-12-30 做基准可绕过闰年 bug。"""
    try:
        v = float(txt)
    except (TypeError, ValueError):
        return txt
    if v <= 0 or v > 2958465:
        return txt
    d = datetime.datetime(1899, 12, 30) + datetime.timedelta(days=v)
    return d.strftime("%Y-%m-%d") if v == int(v) else d.strftime("%Y-%m-%d %H:%M")


BUILTIN_DECIMALS = {1: 0, 2: 2, 3: 0, 4: 2, 9: 0, 10: 2, 11: 2,
                    37: 0, 38: 0, 39: 2, 40: 2, 48: 2}


def read_decimals(zf):
    """哪些 cellXfs 索引要保留几位小数。

    Excel 的价格常是数值 + 「0.00」格式，屏幕上显示 2800.00。只读原始值会丢掉
    这两位，成品上变成 2800——用户要求「照表格原样」，这里按样式补回来。
    没写小数位的样式（常规、整数）不返回，避免 2800 被补成 2800.00。
    """
    try:
        root = ET.fromstring(zf.read("xl/styles.xml"))
    except KeyError:
        return {}
    fmt_map = {}
    node = root.find("m:numFmts", NS)
    if node is not None:
        for nf in node.findall("m:numFmt", NS):
            try:
                fmt_map[int(nf.get("numFmtId"))] = nf.get("formatCode", "") or ""
            except (TypeError, ValueError):
                pass
    out = {}
    xfs = root.find("m:cellXfs", NS)
    if xfs is None:
        return out
    for i, xf in enumerate(xfs.findall("m:xf", NS)):
        try:
            fid = int(xf.get("numFmtId", "0"))
        except (TypeError, ValueError):
            continue
        if fid in BUILTIN_DECIMALS:
            out[i] = BUILTIN_DECIMALS[fid]
            continue
        code = fmt_map.get(fid, "")
        plain = re.sub(r'"[^"]*"|\[[^\]]*\]', "", code)
        if re.search(r"[yYmMdD]", plain) and not re.search(r"[#?]", plain):
            continue          # 日期样式不参与小数位
        m = re.search(r"\.([0#]+)", plain)
        if m:
            out[i] = len(m.group(1))
    return out


def read_cell_value(c, sst, date_styles=None, decimals=None):
    t = c.get("t")
    if t == "inlineStr":
        node = c.find("m:is", NS)
        if node is None:
            return ""
        return "".join(x.text or "" for x in node.iter("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}t"))
    v = c.find("m:v", NS)
    f = c.find("m:f", NS)
    if t == "s" and v is not None and v.text is not None:
        try:
            return sst[int(v.text)]
        except (ValueError, IndexError):
            return ""
    if f is not None and f.text and "DISPIMG" in f.text:
        return f.text  # 交给上层解析图片 ID
    if v is None or v.text is None:
        return ""
    if t == "b":
        return "TRUE" if v.text == "1" else "FALSE"
    txt = v.text
    if t == "d":  # Excel 2010+ 的显式日期类型，本身就是 ISO 字符串
        s = txt.replace("T", " ").strip()
        if s.endswith(" 00:00:00"):
            s = s[:10]
        return s[:19]
    if date_styles and t in (None, "n"):
        sidx = c.get("s")
        try:
            if sidx is not None and int(sidx) in date_styles:
                return serial_to_date(txt)
        except (TypeError, ValueError):
            pass
    # 表格里设了「0.00」这类小数位，就按表格显示的样子输出（2800.00 不变成 2800）
    if decimals and t in (None, "n"):
        sidx = c.get("s")
        try:
            d = decimals.get(int(sidx)) if sidx is not None else None
            if d:
                return ("%." + str(d) + "f") % float(txt)
        except (TypeError, ValueError):
            pass
    if re.fullmatch(r"-?\d+\.0+", txt):
        return txt.split(".")[0]
    return txt


def read_merges(zf, sheet_path):
    """合并单元格：把左上角的值填到整块区域。"""
    try:
        root = ET.fromstring(zf.read(sheet_path))
    except KeyError:
        return {}
    fills = {}
    mc = root.find("m:mergeCells", NS)
    if mc is None:
        return fills
    for m in mc:
        ref = m.get("ref", "")
        if ":" not in ref:
            continue
        a, b = ref.split(":")
        c1, r1 = split_ref(a)
        c2, r2 = split_ref(b)
        if None in (c1, r1, c2, r2):
            continue
        for rr in range(r1, r2 + 1):
            for cc in range(c1, c2 + 1):
                fills[(rr, cc)] = (r1, c1)
    return fills


def zip_join(base, *parts):
    """zip 内部路径永远用 / 分隔，不能用 os.path.join（Windows 会给反斜杠）。"""
    return "/".join([p for p in base.split("/") if p] + list(parts))


def read_drawing_images(zf, sheet_path, rels_dir):
    """Excel 浮动图片：sheet -> drawing -> 锚点行列 -> media 文件。"""
    rels_path = zip_join(os.path.dirname(sheet_path), "_rels", os.path.basename(sheet_path) + ".rels")
    try:
        rroot = ET.fromstring(zf.read(rels_path))
    except KeyError:
        return []
    drawing = None
    for rel in rroot:
        if rel.get("Type", "").endswith("/drawing"):
            drawing = rel.get("Target", "")
            break
    if not drawing:
        return []
    drawing = drawing.lstrip("/")
    if not drawing.startswith("xl/"):
        drawing = "xl/" + drawing.replace("../", "")
    try:
        droot = ET.fromstring(zf.read(drawing))
    except KeyError:
        return []
    # drawing 的 rels：rId -> media
    drels = {}
    drel_path = zip_join(os.path.dirname(drawing), "_rels", os.path.basename(drawing) + ".rels")
    try:
        dr = ET.fromstring(zf.read(drel_path))
        for rel in dr:
            tgt = rel.get("Target", "")
            # rels 的 Target 是相对于「drawing 文件所在目录」解析的。
            # 有的表把图片放在 xl/media/，有的放在 xl/drawings/media/，
            # 一律按 drawing 所在目录做相对解析，不能写死 "xl/" 前缀。
            if tgt.startswith("/"):
                tgt = tgt.lstrip("/")
            else:
                tgt = posixpath.normpath(posixpath.join(os.path.dirname(drawing), tgt))
            drels[rel.get("Id")] = tgt
    except KeyError:
        pass

    out = []
    for anchor in list(droot):
        tag = anchor.tag.split("}")[-1]
        if tag not in ("twoCellAnchor", "oneCellAnchor", "absoluteAnchor"):
            continue
        frm = anchor.find("xdr:from", NS)
        row = col = None
        if frm is not None:
            rn = frm.find("xdr:row", NS)
            cn = frm.find("xdr:col", NS)
            if rn is not None and cn is not None:
                row = int(rn.text) + 1
                col = int(cn.text) + 1
        blip = anchor.find(".//a:blip", NS)
        if blip is None:
            continue
        rid = blip.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed")
        media = drels.get(rid)
        if media and media in zf.namelist():
            out.append({"row": row, "col": col, "media": media})
    return out


def read_wps_cellimages(zf):
    """WPS 表格的单元格图片：ID_xxx -> media 路径。"""
    try:
        xml = zf.read("xl/cellimages.xml").decode("utf-8", "ignore")
    except KeyError:
        return {}
    rels = {}
    try:
        rxml = zf.read("xl/_rels/cellimages.xml.rels").decode("utf-8", "ignore")
        for m in re.finditer(r'Id="([^"]+)"[^>]*?Target="([^"]+)"', rxml):
            tgt = m.group(2).lstrip("/")
            if not tgt.startswith("xl/"):
                tgt = "xl/" + tgt.replace("../", "")
            rels[m.group(1)] = tgt
    except KeyError:
        pass
    mapping = {}
    for block in re.findall(r"<etc:cellImage>.*?</etc:cellImage>", xml, re.S):
        mid = re.search(r'name="(ID_[^"]+)"', block)
        rid = re.search(r'r:embed="([^"]+)"', block)
        if mid and rid:
            media = rels.get(rid.group(1))
            if media:
                mapping[mid.group(1)] = media
    return mapping


def extract(path, sheet_name="", imgdir="", header_row=0):
    warnings = []
    p = Path(path)
    if p.suffix.lower() in (".xls", ".csv", ".et", ".ett", ".tsv"):
        raise SystemExit(
            f"只支持 .xlsx / .xlsm，{p.suffix} 是旧格式或纯文本表。\n"
            f"用 Excel 或 WPS 打开「{p.name}」，另存为 .xlsx 再跑。"
        )
    try:
        zf = zipfile.ZipFile(p)
    except zipfile.BadZipFile:
        raise SystemExit(
            f"打不开「{p.name}」：它不是一个正常的 xlsx（xlsx 本质是 zip 包）。\n"
            f"常见原因：文件是 .xls 改了扩展名、下载没完成、或加了密码。\n"
            f"处理：用 Excel/WPS 打开后「另存为 → Excel 工作簿(.xlsx)」。"
        )
    if not p.exists():
        raise SystemExit(f"找不到文件：{p}")
    sst = read_shared_strings(zf)
    date_styles = read_date_styles(zf)
    cell_decimals = read_decimals(zf)
    sheets = read_sheet_paths(zf)
    if not sheets:
        raise SystemExit("读不到工作表列表，文件可能损坏或不是 xlsx")

    if sheet_name:
        picked = [(n, t) for n, t in sheets if n == sheet_name]
        if not picked:
            warnings.append(f"没找到工作表「{sheet_name}」，改用「{sheets[0][0]}」")
            picked = [sheets[0]]
    else:
        picked = [sheets[0]]
    sname, spath = picked[0]

    out_dir = Path(imgdir) if imgdir else (p.parent / "extracted_images")
    out_dir.mkdir(parents=True, exist_ok=True)

    root = ET.fromstring(zf.read(spath))
    grid = {}
    max_row = max_col = 0
    hidden_rows = set()
    for row in root.iter("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}row"):
        if row.get("hidden") in ("1", "true"):
            try:
                hidden_rows.add(int(row.get("r")))
            except (TypeError, ValueError):
                pass
        for c in row.findall("m:c", NS):
            ref = c.get("r")
            ci, ri = split_ref(ref) if ref else (None, None)
            if ci is None:
                continue
            grid[(ri, ci)] = read_cell_value(c, sst, date_styles, cell_decimals)
            max_row = max(max_row, ri)
            max_col = max(max_col, ci)

    merges = read_merges(zf, spath)
    for (ri, ci), (r0, c0) in merges.items():
        if (ri, ci) not in grid and (r0, c0) in grid:
            grid[(ri, ci)] = grid[(r0, c0)]

    # 图片：先解出 media 到本地
    media_files = {}
    for item in read_drawing_images(zf, spath, ""):
        media = item["media"]
        if media not in media_files:
            data = zf.read(media)
            target = out_dir / f"img_{os.path.basename(media)}"
            target.write_bytes(data)
            media_files[media] = str(target)
        if item["row"] and item["col"]:
            grid.setdefault(("__img__", item["row"], item["col"]), media_files[media])

    wps = read_wps_cellimages(zf)
    wps_cache = {}

    # 表头识别：跳过整行只有一个格子的大标题，优先选带业务关键词、列数够多的行
    KEYWORDS = ("序号", "编号", "产品", "商品", "名称", "价格", "售价", "标价", "原价",
                "图片", "品牌", "规格", "型号", "尺寸", "颜色", "备注",
                # 人事 / 名单类表格：姓名贴、桌牌、工牌最常用
                "姓名", "名字", "部门", "事业部", "职务", "职位", "岗位",
                "工号", "手机", "电话", "邮箱", "所属")
    forced_header = int(header_row or 0)
    header_row = None
    first_filled = None
    for r in range(1, max_row + 1):
        filled = [c for c in range(1, max_col + 1) if str(grid.get((r, c), "")).strip()]
        if not filled:
            continue
        if forced_header and r == forced_header:
            header_row = r
            break
        if first_filled is None:
            first_filled = r
        if len(filled) < 2:  # 合并大标题
            continue
        texts = [str(grid.get((r, c), "")).strip() for c in filled]
        score = sum(1 for t in texts if any(k in t for k in KEYWORDS))
        if score >= 2 or len(filled) >= 4:
            header_row = r
            break
    if header_row is None:
        header_row = first_filled
    if header_row is None:
        raise SystemExit("表格是空的")

    # 两级表头：表头下一行如果也全是「短标签、不含数字」，多半是二级表头，
    # 当成数据会多出一行垃圾图
    data_start = header_row + 1
    probe = [str(grid.get((data_start, c), "")).strip() for c in range(1, max_col + 1)]
    probe = [x for x in probe if x]
    # 「短标签」阈值收到 4 字：名单表的第一行数据常常也是「梁铠 / 工业事业部」
    # 这种短词，用 6 字会把真实数据行当二级表头吞掉，第一张牌就少一个人
    if probe and len(probe) >= max(2, int(max_col * 0.7)) \
            and all(len(x) <= 4 and not re.search(r"\d", x) for x in probe):
        warnings.append(f"第 {data_start} 行像是第二层表头，已跳过")
        data_start += 1

    header, columns = [], []
    for c in range(1, max_col + 1):
        name = str(grid.get((header_row, c), "")).strip() or f"列{c}"
        # 列名去重
        base, k = name, 1
        while name in header:
            k += 1
            name = f"{base}_{k}"
        header.append(name)
        columns.append({"idx": c - 1, "letter": idx_to_col(c), "name": name})

    rows = []
    notes_rows = []
    for r in range(data_start, max_row + 1):
        if r in hidden_rows:
            continue
        values, images = {}, {}
        has_any = False
        for ci, cname in enumerate(header, start=1):
            raw = str(grid.get((r, ci), "")).strip()
            if re.search(r"DISPIMG\(", raw):
                m = re.search(r'DISPIMG\("([^"]+)"', raw)
                media = wps.get(m.group(1)) if m else None
                if media:
                    if media not in wps_cache:
                        target = out_dir / f"wps_{m.group(1)}{os.path.splitext(media)[1]}"
                        target.write_bytes(zf.read(media))
                        wps_cache[media] = str(target)
                    images[cname] = wps_cache[media]
                else:
                    warnings.append(f"第 {r} 行「{cname}」的 WPS 嵌图没解出来（{raw[:40]}）")
                values[cname] = ""
                continue
            values[cname] = raw
            if raw:
                has_any = True
            img = grid.get(("__img__", r, ci))
            if img:
                images[cname] = img
        if has_any or images:
            # 填表说明行：一格里塞着「1.所有产品价格不可高于…2.配套买赠」这种长文，
            # 且整行没有产品图。不拦下来会生成一张把规则文字当标题的废图
            if not images:
                long_cells = sum(1 for vv in values.values() if len(str(vv)) > 30)
                if long_cells >= 2 and len(notes_rows) < 3:
                    notes_rows.append(r)
                    warnings.append(f"第 {r} 行有 {long_cells} 个超长文字单元格、又没有产品图，"
                                    f"像是填表说明不是产品数据，别当成产品行")
            rows.append({"row": r, "values": values, "images": images})

    zf.close()
    if not rows:
        warnings.append("表头下面没有数据行")
    skipped_hidden = [r for r in hidden_rows if r >= data_start]
    if skipped_hidden:
        warnings.append(f"表里有 {len(skipped_hidden)} 行被隐藏，已跳过（要一起出图请先取消隐藏）")

    return {
        "sheet": sname,
        "sheets": [n for n, _ in sheets],
        "header_row": header_row,
        "header": header,
        "columns": columns,
        "rows": rows,
        "image_cols": sorted({c for r in rows for c in r["images"]}),
        "warnings": warnings,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("xlsx")
    ap.add_argument("--out", default="")
    ap.add_argument("--sheet", default="")
    ap.add_argument("--imgdir", default="")
    a = ap.parse_args()
    if not Path(a.xlsx).exists():
        raise SystemExit(f"找不到文件：{a.xlsx}")
    res = extract(a.xlsx, a.sheet, a.imgdir)
    txt = json.dumps(res, ensure_ascii=False, indent=2)
    if a.out:
        Path(a.out).write_text(txt, encoding="utf-8")
        print(f"OK sheet={res['sheet']} 行={len(res['rows'])} 图片列={res['image_cols']} -> {a.out}")
    else:
        print(txt)


if __name__ == "__main__":
    main()
