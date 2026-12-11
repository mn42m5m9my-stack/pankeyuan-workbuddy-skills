#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
parse_brand.py —— 品牌表格 + 产品图 -> job.json

只读，不修改任何源文件。核心纪律：
  - 列名按【表头文字】匹配（不同 sheet 列序不同），绝不按列号硬编码
  - 图文按【商品名称】匹配；普通版优先排除 _高清；0 张 / 仍多张 一律停下问
  - 表头或值匹配模糊 -> 写入 needs_user_input[]，主流程拒绝启动，绝不猜
  - 按活动类型（sheet）分别处理；忽略指定 sheet；空表跳过
  - 排序 = 同批所有商品按优惠力度降序，从 1 开始编号

用法：
  python parse_brand.py --xlsx "A:\\...\\康宝.xlsx" --images "D:\\...\\出图" --show-header
  python parse_brand.py --xlsx "..." --images "..." --out job.json
"""
import argparse
import json
import os
import re
import sys
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

SKILL_DIR = Path(__file__).resolve().parent.parent
DEFAULT_MAP = SKILL_DIR / "config" / "field_map.json"
IMG_EXT = (".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp")


def norm(s):
    if s is None:
        return ""
    s = str(s).strip()
    s = s.replace("（", "(").replace("）", ")").replace("＋", "+").replace("＊", "*")
    s = s.replace("　", "")
    return re.sub(r"\s+", "", s)


def load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def header_index(ws, row, aliases, strict_keys=None):
    """返回 (映射, 歧义列表)。精确匹配优先；strict_keys 禁止模糊包含匹配。"""
    strict_keys = set(strict_keys or [])
    cells = {}
    for c in range(1, ws.max_column + 1):
        v = ws.cell(row, c).value
        if v is not None:
            cells[c] = norm(v).replace(" ", "")
    out, amb = {}, []
    for key, names in aliases.items():
        wanted = [norm(n).replace(" ", "") for n in names]
        exact = [c for c, txt in cells.items() if txt in wanted]
        if len(exact) > 1:
            amb.append("字段 %s 同时精确命中多列：%s" % (
                key, ",".join(get_column_letter(c) for c in exact)))
            continue
        hit = exact[0] if exact else None
        if hit is None and key not in strict_keys:
            loose = [c for c, txt in cells.items()
                     if any(w and (w in txt or txt in w) for w in wanted)]
            if len(loose) > 1:
                amb.append("字段 %s 模糊命中多列：%s（需人工指定）" % (
                    key, ",".join(get_column_letter(c) for c in loose)))
                continue
            if loose:
                hit = loose[0]
        if hit is not None:
            out[key] = hit
    # 两个标准字段落到同一列 = 映射冲突
    seen = {}
    for k, c in out.items():
        if c in seen:
            amb.append("字段 %s 与 %s 都指向 %s 列（映射冲突）" % (
                seen[c], k, get_column_letter(c)))
        seen[c] = k
    return out, amb


def is_data_row(ws, r, idx, product_col):
    seq = ws.cell(r, idx["seq"]).value if "seq" in idx else None
    if isinstance(seq, (int, float)) and float(seq).is_integer() and int(seq) > 0:
        return True
    if isinstance(seq, str) and seq.strip().isdigit():
        return True
    if product_col:
        v = ws.cell(r, product_col).value
        if v is not None and 0 < len(str(v).strip()) < 120:
            return True
    return False


def collect_images(images_dir):
    if not images_dir or not os.path.isdir(images_dir):
        return []
    found = []
    for root, _dirs, files in os.walk(images_dir):
        for f in files:
            if f.lower().endswith(IMG_EXT):
                found.append(os.path.join(root, f))
    return sorted(found)


def match_images(product_name, images, exclude_suffix=None):
    key = norm(product_name).replace(" ", "")
    if not key:
        return [], []
    raw = []
    for p in images:
        stem = norm(Path(p).stem).replace(" ", "")
        if key in stem or stem in key:
            raw.append(p)
        else:
            cleaned = re.sub(r"^[\d_\-]+", "", stem)
            cleaned = re.sub(r"_高清$|_hd$", "", cleaned, flags=re.I)
            cleaned = re.sub(r"[\d_\-]+$", "", cleaned)
            if key and (key in cleaned or cleaned in key):
                raw.append(p)
    if not exclude_suffix:
        return raw, raw
    kept = [p for p in raw if not any(
        norm(Path(p).stem).lower().endswith(s.lower()) for s in exclude_suffix)]
    return (kept or raw), raw


def make_display_name(brand, full_name, rule):
    """【品牌】+主品名（第一个左括号之前）。模糊情况返回 (值, 需问列表)。"""
    asks = []
    brand = ("" if brand is None else str(brand)).strip()
    full = ("" if full_name is None else str(full_name)).strip()
    if not brand:
        asks.append("品牌名称为空，无法拼商品名称")
    if not full:
        asks.append("商品名称+完整型号为空，无法拼商品名称")
        return None, asks
    parts = re.split(r"[（(]", full, maxsplit=1)
    short = parts[0].strip()
    if len(parts) == 1:
        asks.append("商品名称+完整型号里没有括号，是否直接用整列作为主品名：%r" % full)
    if not short:
        short = full
        asks.append("括号前主品名为空，是否改用整列：%r" % full)
    tpl = rule.get("template", "【{brand}】{short_name}")
    val = tpl.format(brand=brand, short_name=short)
    return val, asks


def to_number(v):
    if v is None or v == "":
        return None
    try:
        return float(str(v).replace(",", "").replace("元", "").strip())
    except (TypeError, ValueError):
        return None


def compute_sort_ranks(items, cfg):
    """按优惠力度降序、从 1 开始编号；同值按表格出现顺序（稳定）。"""
    rule = cfg.get("sort_rule", {})
    priority = rule.get("baseline_priority", ["sheet_market_price", "store_price"])
    scored = []
    for i, it in enumerate(items):
        f = it["fields"]
        base, used = None, None
        for k in priority:
            n = to_number(f.get(k))
            if n is not None:
                base, used = n, k
                break
        home = to_number(f.get("home_expo_price"))
        if base is None or home is None:
            it.setdefault("needs_user_input", []).append(
                "排序算不出优惠力度（基准价或家博价缺失/非数字）")
            it["discount_metric"] = None
            it["sort"] = None
            continue
        metric = base - home
        it["discount_metric"] = metric
        it["discount_baseline_column"] = used
        scored.append((i, metric))
    order = sorted(scored, key=lambda x: -x[1])  # 稳定排序，同值保持原顺序
    for rank, (i, _m) in enumerate(order, int(rule.get("rank_start", 1))):
        items[i]["sort"] = rank
        items[i]["sort_rank"] = rank
    return items


def derive_backend_values(fields, image, backend, settings, cfg, computed):
    """按 backend_mapping 的 source 派生后台字段值；不猜：取不到就留空。"""
    fixed = settings.get("fixed_values", {})
    runtime = dict(settings.get("runtime_this_run", {}))
    unit_wl = cfg.get("unit_whitelist", settings.get("unit_whitelist", []))
    out, asks = {}, []
    for name, rule in backend.items():
        src = rule.get("source", "")
        if rule.get("status") == "SKIP" or src in ("none", "system_default", "system_default+append", "image", None):
            continue
        if src.startswith("table:"):
            col = src.split(":", 1)[1]
            if col in fields:
                v = fields[col]
                if rule.get("validate") == "unit_whitelist" and str(v).strip() not in unit_wl:
                    asks.append("『%s』列值 %r 不像单位（白名单：%s），请确认该填什么" % (
                        col, v, "/".join(unit_wl)))
                    continue
                out[name] = v
        elif src.startswith("fixed:"):
            k = src.split(":", 1)[1]
            if k in fixed:
                out[name] = fixed[k]
            elif "fixed_value" in rule:
                out[name] = rule["fixed_value"]
        elif src == "runtime":
            if name in runtime:
                out[name] = runtime[name]
            elif "default_this_run" in rule:
                out[name] = rule["default_this_run"]
        elif src == "computed:display_name":
            if computed.get("display_name"):
                out[name] = computed["display_name"]
        elif src == "computed:discount_rank":
            if computed.get("sort") is not None:
                out[name] = computed["sort"]
    if image:
        out["橱窗图"] = image
    # 服务保障说明：系统默认不改，只准备追加片段
    sep = cfg.get("append_rule", {}).get("service_note_separator", "； ")
    parts = [str(fields[k]).strip() for k in ("delivery_note", "aftersale_note") if fields.get(k)]
    if parts:
        out["服务保障说明_追加"] = sep.join(parts)
    return out, asks


def main():
    ap = argparse.ArgumentParser(description="品牌表格+产品图 -> job.json（只读）")
    ap.add_argument("--xlsx", required=True)
    ap.add_argument("--images", default="")
    ap.add_argument("--sheet", default="", help="只处理指定工作表；不填则按活动类型处理全部未忽略的表")
    ap.add_argument("--out", default="")
    ap.add_argument("--map", default=str(DEFAULT_MAP))
    ap.add_argument("--show-header", action="store_true")
    args = ap.parse_args()

    if not os.path.isfile(args.xlsx):
        print("ERROR 表格文件不存在：%s" % args.xlsx, file=sys.stderr)
        return 2

    cfg = load_json(args.map)
    settings = load_json(SKILL_DIR / "config" / "settings.json")
    header_row = int(cfg.get("header_row", 2))
    aliases = cfg.get("table_columns", {})
    strict_keys = cfg.get("strict_exact_columns", [])
    skip_sheets = cfg.get("skip_sheets", [])
    wb = load_workbook(args.xlsx, data_only=True)

    if args.show_header:
        for ws in wb.worksheets:
            tag = " [IGNORED]" if ws.title in skip_sheets else ""
            print("SHEET %s  (%d x %d)%s" % (ws.title, ws.max_row, ws.max_column, tag))
            for c in range(1, ws.max_column + 1):
                v = ws.cell(header_row, c).value
                if v is not None and str(v).strip():
                    print("   %-3s %s" % (get_column_letter(c), str(v).strip()))
            idx, amb = header_index(ws, header_row, aliases, strict_keys)
            print("   MAPPED", json.dumps({k: get_column_letter(v) for k, v in idx.items()}, ensure_ascii=False))
            if amb:
                print("   AMBIGUOUS", amb)
            print()
        return 0

    images = collect_images(args.images)
    backend = cfg.get("backend_mapping", {})
    unconfirmed_fields = [k for k, v in backend.items() if v.get("status") == "UNCONFIRMED"]
    items, groups = [], []

    for ws in wb.worksheets:
        if ws.title in skip_sheets:
            print("IGNORE sheet %s（用户指定忽略）" % ws.title)
            continue
        if args.sheet and ws.title != args.sheet:
            continue
        idx, amb = header_index(ws, header_row, aliases, strict_keys)
        if "product_name" not in idx:
            print("SKIP sheet %s（找不到商品名称列；按活动类型本表不产出商品）" % ws.title)
            continue
        pc = idx["product_name"]
        sheet_items = []
        for r in range(int(cfg.get("data_start_row", 5)), ws.max_row + 1):
            if not is_data_row(ws, r, idx, pc):
                continue
            pname = ws.cell(r, pc).value
            if pname is None or not str(pname).strip():
                continue
            fields = {}
            for key, c in idx.items():
                v = ws.cell(r, c).value
                if v is None:
                    continue
                if isinstance(v, str):
                    v = v.strip()
                    if v == "" or v.startswith("=DISPIMG("):
                        continue
                fields[key] = v
            pname = str(pname).strip()
            display, name_asks = make_display_name(
                fields.get("brand"), pname, cfg.get("display_name_rule", {}))
            hits, raw_hits = match_images(pname, images, settings.get("image_rules", {}).get("exclude_suffix"))
            warnings, asks = [], list(name_asks) + list(amb)
            if len(hits) == 0:
                status = "NO_IMAGE"
                asks.append("按商品名称没找到产品图，请指定图片文件")
            elif len(hits) > 1:
                status = "AMBIGUOUS"
                asks.append("排除高清派生版后仍命中 %d 张图，需人工指定：%s" % (
                    len(hits), ", ".join(Path(p).name for p in hits)))
            else:
                status = "OK"
                if len(raw_hits) > 1:
                    warnings.append("原始命中 %d 张，按『普通版优先』已选 %s" % (
                        len(raw_hits), Path(hits[0]).name))
            chosen = hits[0] if len(hits) == 1 else None
            item = {
                "seq": fields.get("seq"),
                "sheet": ws.title,
                "activity_type": ws.title,
                "row": r,
                "product_name_in_table": pname,
                "display_name": display,
                "fields": fields,
                "backend_values": {},
                "image_candidates": raw_hits,
                "image": chosen,
                "status": status,
                "warnings": warnings,
                "needs_user_input": asks,
                "unconfirmed_backend_fields": unconfirmed_fields,
            }
            sheet_items.append(item)
            items.append(item)
        if sheet_items:
            groups.append({"activity_type": ws.title, "count": len(sheet_items)})
        else:
            print("SKIP sheet %s（空表，无数据行）" % ws.title)

    compute_sort_ranks(items, cfg)
    for it in items:
        bv, asks = derive_backend_values(
            it["fields"], it["image"], backend, settings, cfg,
            {"display_name": it["display_name"], "sort": it.get("sort")})
        it["backend_values"] = bv
        it["needs_user_input"].extend(asks)
        it["warnings"].extend([])
        if it["needs_user_input"]:
            it["status"] = "NEEDS_INPUT" if it["status"] == "OK" else it["status"]

    report = {
        "xlsx": args.xlsx,
        "images_dir": args.images,
        "images_found": len(images),
        "sheet_filter": args.sheet or "(all non-ignored)",
        "ignored_sheets": skip_sheets,
        "groups": groups,
        "field_map": str(args.map),
        "unconfirmed_backend_fields": unconfirmed_fields,
        "sort_rule": cfg.get("sort_rule", {}),
        "policy": {
            "dry_run_default": True,
            "stop_on": ["NO_IMAGE", "AMBIGUOUS", "NEEDS_INPUT", "UNCONFIRMED"],
            "note": "表头/值匹配模糊、缺值一律停下问用户；脚本不猜",
        },
        "summary": {
            "total": len(items),
            "ok": sum(1 for i in items if i["status"] == "OK"),
            "blocked": sum(1 for i in items if i["status"] != "OK"),
            "ready_to_fill": 0,
        },
        "items": items,
    }
    report["summary"]["ready_to_fill"] = 0 if unconfirmed_fields else report["summary"]["ok"]

    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
        print("WROTE %s" % out.resolve())
    print("SUMMARY total=%d ok=%d blocked=%d images=%d unconfirmed=%d groups=%d" % (
        report["summary"]["total"], report["summary"]["ok"],
        report["summary"]["blocked"], len(images), len(unconfirmed_fields), len(groups)))
    for i in items:
        print("  [%s] %s -> %s | 排序=%s 优惠力度=%s | %s" % (
            i["status"], i["product_name_in_table"], i["display_name"],
            i.get("sort"), i.get("discount_metric"),
            "; ".join(i["needs_user_input"]) or "; ".join(i["warnings"]) or "-"))
    if not args.out:
        print("\n(未指定 --out，以上为预览；加 --out job.json 落盘)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
