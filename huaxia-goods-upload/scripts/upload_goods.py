#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
upload_goods.py —— 主 runner：job.json -> 真实浏览器填表 -> dry-run 截图 ->（可选）提交。

安全阀（硬编码，不可绕过）：
  * 默认 dry_run，永不点提交
  * 提交必须同时给 --commit 且 --confirm 提交
  * 存在 UNCONFIRMED 字段 / 缺值 / 图片歧义 -> 直接拒绝启动
  * 登录由用户手动完成，脚本只检测与等待，不代填凭据
  * 每条只做「新增」，不编辑、不删除、不覆盖已有商品

用法：
  python scripts/upload_goods.py job.json --values values.json --check-only
  python scripts/upload_goods.py job.json --values values.json --out-dir ./run1
  python scripts/upload_goods.py job.json --values values.json --out-dir ./run1 --commit --confirm 提交
"""
import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cdp_driver import Driver, DriverError, SKILL_DIR, load_settings  # noqa: E402

# 填表顺序 = 录屏弹窗从上到下
FILL_ORDER = [
    "城市", "展届", "商户名称", "商品名称", "商品描述", "商品型号",
    "营销文案", "价格标签", "市场价格", "销售价格", "购买方式",
    "库存", "已售卖初始值", "上下架时间", "使用时间", "排序",
    "服务保障说明", "小程序服务通知备注",
]
# 系统默认带出 / 自动带出 -> 只核对，不填
READ_ONLY = {"营销文案", "价格标签", "上下架时间", "使用时间",
             "小程序服务通知备注", "服务保障说明"}
# 需要下拉选择而非文本输入
SELECT_FIELDS = {"城市", "展届", "商户名称", "价格单位"}
# 单选
RADIO_FIELDS = {"购买方式"}
# 不在 FILL_ORDER 里、但必须有值的字段
EXTRA_REQUIRED = ["价格单位"]


def load_json(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def precheck(job, values):
    problems = []
    # 用户 11-13 要求：进商品管理后，城市/展届必须先问用户、确认了才上传
    confirmed = values.get("_confirmed", {}) if isinstance(values, dict) else {}
    for f in ("城市", "展届"):
        if not confirmed.get(f):
            problems.append("运行前必须由用户确认「%s」：请在 values.json 的 _confirmed 里写明本次选定值" % f)
    uc = job.get("unconfirmed_backend_fields", [])
    if uc:
        problems.append("字段映射未确认（%d 项）：%s" % (len(uc), "、".join(uc)))
    items = job.get("items", [])
    if not items:
        problems.append("job.json 里没有商品数据")
    for it in items:
        tag = "%s(第%d行/%s)" % (it.get("product_name_in_table", "?"), it.get("row", 0), it.get("activity_type", "?"))
        bv = resolve_values(it, values)
        needs = list(it.get("needs_user_input", []))
        # 用户在 values.json 里明确给了单位 -> 单位歧义视为已人工确认
        if bv.get("价格单位"):
            needs = [q for q in needs if "不像单位" not in q]
        status = it.get("status")
        if status == "NEEDS_INPUT" and not needs:
            status = "OK"
        if status != "OK":
            problems.append("%s 状态=%s -> %s" % (
                tag, status, "；".join(needs + it.get("warnings", []))))
        for q in needs:
            problems.append("%s 需人工确认：%s" % (tag, q))
        if not it.get("image"):
            problems.append("%s 缺少 image 路径" % tag)
        elif not Path(it["image"]).is_file():
            problems.append("%s 图片文件不存在：%s" % (tag, it["image"]))
        for f in list(FILL_ORDER) + EXTRA_REQUIRED:
            if f in READ_ONLY:
                continue
            if f not in bv or bv[f] in (None, ""):
                problems.append("%s 缺少字段值：%s" % (tag, f))
    return problems


def resolve_values(item, values):
    """优先级：表格/固定派生值 < 用户全局 defaults < 用户逐条 items[商品名]。
    用户显式给的值最高；null / 空字符串视为「没给」，不覆盖表格派生值。"""
    def merge(dst, src):
        for k, v in (src or {}).items():
            if v is not None and v != "":
                dst[k] = v

    out = dict(item.get("backend_values", {}))
    if not isinstance(values, dict):
        return out
    base = values.get("defaults")
    if base is None:
        base = {k: v for k, v in values.items() if k != "items"}
    merge(out, base)
    per = values.get("items") or {}
    key = item.get("product_name_in_table", "")
    if key in per:
        merge(out, per[key])
    return out


def wait_login(d, seconds):
    deadline = time.time() + seconds
    cfg = load_settings()
    candidate = cfg.get("backend", {}).get("goods_manage_url_candidate", "")
    tried_nav = False
    while time.time() < deadline:
        try:
            u = d.url() or ""
            t = d.text(1500) or ""
            logged_in = "ihuamo" in u and "/login" not in u.lower()
            if logged_in:
                if "商品管理" in t or "新增" in t:
                    return True
                if candidate and not tried_nav:
                    tried_nav = True
                    try:
                        d.c.navigate(candidate)
                        time.sleep(1.5)
                        if "商品管理" in (d.text(1500) or "") or "新增" in (d.text(1500) or ""):
                            return True
                    except Exception:
                        pass
                print("  已登录，但还没进商品管理页，请手动点开 营销中心 → 商品管理…（剩余 %d 秒）" % int(deadline - time.time()), flush=True)
            else:
                print("  等待手动登录…（剩余 %d 秒）" % int(deadline - time.time()), flush=True)
        except Exception:
            pass
        time.sleep(3)
    return False


def fill_one(d, item, bv, out_dir, idx, commit):
    name = item.get("product_name_in_table", "item")
    print("\n[%d] %s" % (idx, name))

    if "新增商品" not in (d.text(8000) or ""):
        d.click_text("创建", "button,a,span,div")
        if not d.wait("document.body.innerText.indexOf('新增商品')>=0", 10):
            raise DriverError("「新增商品」弹窗没有出现")
        time.sleep(1.5)  # 等弹窗动画结束，否则原生鼠标会点在遮罩上
    else:
        print("  弹窗已打开，跳过创建按钮")

    for field in ["城市", "展届", "商户名称"]:
        if field in bv and bv[field]:
            kw = bv.get(field + "_搜索词")
            if field == "商户名称" and not kw:
                kw = item.get("fields", {}).get("brand")
            d.select(field, str(bv[field]), search_text=str(kw) if kw else None)
            time.sleep(0.6)

    for field in FILL_ORDER:
        if field in SELECT_FIELDS or field in READ_ONLY:
            continue
        v = bv.get(field)
        if v in (None, ""):
            continue
        if field in RADIO_FIELDS:
            try:
                d.click_text(str(v), "label,span,div")
            except DriverError:
                print("  WARN 购买方式单选未点中 %r，留系统默认" % v)
            continue
        d.fill(field, v)
        time.sleep(0.2)

    if bv.get("服务保障说明_追加"):
        # 系统默认文案保留，表格里的发货/安装内容追加在后（分隔符用默认『； 』）
        sep = str(bv.get("服务保障说明_分隔符", "； "))
        try:
            d.append_by_label("服务保障说明", bv["服务保障说明_追加"], sep)
        except DriverError as e:
            print("  WARN 服务保障说明追加失败：%s" % e)

    unit = bv.get("价格单位")
    page_default = (d.selectors.get("system_defaults_verified") or {}).get("价格单位")
    if unit and page_default and str(unit) == str(page_default):
        print("  价格单位：页面默认已是 %s，保持不变" % page_default)
    elif unit and str(unit) != "保留系统默认":
        try:
            d.select("单位", str(unit))
        except DriverError as e:
            print("  WARN 价格单位下拉未选中：%s（需页面校准选择器）" % e)
    else:
        print("  价格单位：保留页面系统默认值（未覆盖）")
    if not bv.get("显示库存"):
        print("  显示库存：未填（录屏无此字段，规则待确认；如提交被拦再补）")

    img = item.get("image")
    if img:
        d.upload(img, nth=int(bv.get("橱窗图_file_input_index", 0)))
        ok = d.wait("document.body.innerText.indexOf('上传照片')>=0", 8)
        print("  图片已注入：%s（页面响应=%s）" % (Path(img).name, ok))

    checks = d.green_checks()
    preview = out_dir / "preview" / ("%02d_%s.png" % (idx, "".join(c for c in name if c not in '\\/:*?"<>|')[:40]))
    d.shot(str(preview))
    print("  dry-run 预览截图：%s（绿色对勾元素数≈%s）" % (preview, checks))

    rec = {"index": idx, "product": name, "image": img,
           "preview": str(preview), "green_checks": checks, "submitted": False}
    if commit:
        d.click_text("提交", "button,a,span")
        ok = d.wait("document.body.innerText.indexOf('新增商品')<0", 15)
        time.sleep(1.5)
        shot = out_dir / ("submitted_%02d.png" % idx)
        d.shot(str(shot))
        body = d.text(2500) or ""
        rec.update({"submitted": True, "dialog_closed": ok,
                    "result_screenshot": str(shot),
                    "list_first_rows": body[:600],
                    "found_in_list": name[:8] in body})
        print("  已提交；弹窗关闭=%s；列表中可见=%s" % (ok, rec["found_in_list"]))
    else:
        print("  dry-run：未点提交。确认无误后用 --commit --confirm 提交 重跑。")
        # 不点取消也不关弹窗，保留现场给人工核对
    return rec


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("job", help="parse_brand.py 产出的 job.json")
    ap.add_argument("--values", default="", help="字段值 JSON（确认映射后由用户提供）")
    ap.add_argument("--out-dir", default="", help="本次运行产物目录")
    ap.add_argument("--port", type=int, default=None)
    ap.add_argument("--commit", action="store_true")
    ap.add_argument("--confirm", default="", help="必须填『提交』才会写库")
    ap.add_argument("--check-only", action="store_true", help="只做前置校验，不连浏览器")
    args = ap.parse_args()

    cfg = load_settings()
    job = load_json(args.job)
    values = load_json(args.values) if args.values else {}

    if args.commit and args.confirm != "提交":
        print("ERROR 拒绝提交：--commit 必须同时带 --confirm 提交")
        return 4
    if args.commit and cfg["run_policy"]["dry_run"] and not args.confirm:
        print("ERROR 拒绝提交")
        return 4

    problems = precheck(job, values)
    if problems:
        print("=== 前置校验未通过，拒绝启动（不猜任何值）===")
        for p in problems:
            print("  - " + p)
        print("\n处理办法：先在 config/field_map.json 把 UNCONFIRMED 字段确认并改成 CONFIRMED，")
        print("再提供 --values values.json 给出每个字段的值；图片歧义需在 job.json 里指定 image。")
        return 3
    print("前置校验通过：%d 条商品，全部字段有值、图片唯一" % len(job["items"]))
    groups = job.get("groups", [])
    if groups:
        print("按活动类型分组：" + "、".join("%s(%d条)" % (g["activity_type"], g["count"]) for g in groups))
    if job.get("ignored_sheets"):
        print("已忽略 sheet：" + "、".join(job["ignored_sheets"]))

    if args.check_only:
        print("--check-only：未连接浏览器，未做任何页面操作。")
        return 0

    out_dir = Path(args.out_dir) if args.out_dir else Path(args.job).parent / ("run_" + time.strftime("%Y%m%d_%H%M%S"))
    out_dir.mkdir(parents=True, exist_ok=True)

    try:
        d = Driver(port=args.port)
    except Exception as e:
        print("ERROR 无法连接 CDP：%s" % e)
        print("请先运行：python \"%s\\scripts\\start_chrome.py\"" % cfg["cdp_skill_dir"])
        return 2

    if not wait_login(d, cfg["run_policy"]["login_wait_seconds"]):
        print("ERROR 未检测到已登录的商品管理页；请手动登录后重跑（脚本不保存任何凭据）。")
        return 3

    records = []
    try:
        for i, item in enumerate(job["items"], 1):
            bv = resolve_values(item, values)
            records.append(fill_one(d, item, bv, out_dir, i, args.commit))
            if not args.commit:
                break  # dry-run 只做第一条，保留现场供人工核对
            time.sleep(1.0)
    except DriverError as e:
        d.dump(out_dir / "error_dom_dump.json")
        print("ERROR 页面操作失败：%s" % e)
        print("已 dump 现场到 %s，请核对后重跑 calibrate.py" % (out_dir / "error_dom_dump.json"))
        d.close()
        return 5

    result = {"job": str(Path(args.job).resolve()), "commit": args.commit,
              "browser": cfg["browser"]["name"], "records": records,
              "note": "dry-run 不写库；提交结果以列表首行核对为准"}
    (out_dir / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\nWROTE %s" % (out_dir / "result.json"))
    d.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
