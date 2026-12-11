#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
calibrate.py —— 首次校准：在【已手动登录】的真实后台页面上，dump「新增商品」弹窗结构。

只读取 DOM，不填值、不上传、不提交、不修改源页面数据。
产出：
  config/_dom_dump.json   完整页面文本 + 所有表单控件清单
  config/selectors.json   按标签文字推断的字段定位表（供人工核对/修正）

前置：调试 Chrome 已启动（start_chrome.py），且用户已在其中手动登录后台。
用法：python scripts/calibrate.py [--port 9222] [--wait-login 300]
"""
import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cdp_driver import Driver, DriverError, SKILL_DIR, load_settings  # noqa: E402

# 录屏确认的后台字段顺序（用于把 dump 出来的控件对号入座）
EXPECTED_LABELS = [
    "城市", "展届", "商户名称", "商品名称", "商品描述", "商品型号",
    "橱窗图", "橱窗视频", "详情图", "详情视频", "营销文案", "价格标签",
    "市场价格", "销售价格", "购买方式", "库存", "已售卖初始值",
    "上下架时间", "使用时间", "排序", "服务保障说明", "小程序服务通知备注",
]


def wait_login(d, seconds):
    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            u = d.url() or ""
            t = d.text(1500) or ""
            if "ihuamo" in u and "/login" not in u.lower():
                return True
            if "login" in u.lower() or "登录" in t[:200]:
                pass
        except Exception:
            pass
        print("  等待手动登录…（%d 秒内）" % int(deadline - time.time()), flush=True)
        time.sleep(5)
    return False


def infer_selectors(fields):
    out = {}
    for label in EXPECTED_LABELS:
        cands = []
        for f in fields:
            blob = " ".join([f.get("label", ""), f.get("placeholder", ""), f.get("name", ""), f.get("id", "")])
            if label in blob:
                cands.append(f)
        out[label] = {
            "status": "FOUND" if cands else "NOT_FOUND",
            "candidates": [{
                "index": c["i"], "tag": c["tag"], "type": c["type"],
                "placeholder": c["placeholder"], "name": c["name"], "id": c["id"],
                "label": c["label"],
            } for c in cands],
            "selector": ("#%s" % cands[0]["id"]) if cands and cands[0]["id"] else None,
        }
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=None)
    ap.add_argument("--wait-login", type=int, default=300)
    ap.add_argument("--dont-open-dialog", action="store_true", help="只 dump 列表页，不点新增")
    args = ap.parse_args()

    cfg = load_settings()
    try:
        d = Driver(port=args.port)
    except Exception as e:
        print("ERROR 无法连接 CDP：%s" % e)
        print("请先运行：python \"%s\\scripts\\start_chrome.py\"" % cfg["cdp_skill_dir"])
        return 2

    print("当前页面：%s | %s" % (d.url(), d.title()))
    if not wait_login(d, args.wait_login):
        print("ERROR 未检测到已登录的商品管理页。请在调试 Chrome 里手动登录后重跑。")
        return 3
    print("登录态 OK")

    if not args.dont_open_dialog:
        try:
            d.click_text("新增", "button,a,span")
        except DriverError as e:
            print("WARN 点击新增失败：%s" % e)
        ok = d.wait("document.body.innerText.indexOf('新增商品')>=0", 8)
        if not ok:
            print("WARN 未检测到「新增商品」弹窗，仍会 dump 当前页面")
        else:
            print("「新增商品」弹窗已打开")

    dump = d.dump(SKILL_DIR / cfg["paths"]["dom_dump"])
    sel = infer_selectors(dump["fields"])
    out = SKILL_DIR / cfg["paths"]["selectors"]
    out.write_text(json.dumps({
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "page_url": dump["url"],
        "note": "由 calibrate.py 在真实页面生成；请人工核对每个字段的 selector 后再启用 upload_goods.py",
        "fields": sel,
        "file_inputs": "(运行时由 Driver.list_file_inputs() 动态枚举)",
    }, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n控件总数：%d" % len(dump["fields"]))
    print("字段定位结果：")
    for k, v in sel.items():
        print("  %-14s %s" % (k, v["status"]))
    print("\nWROTE %s" % out)
    print("WROTE %s" % (SKILL_DIR / cfg["paths"]["dom_dump"]))
    print("\n未提交、未填写、未上传任何内容。请把 _dom_dump.json 发回核对后再进行填表。")
    d.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
