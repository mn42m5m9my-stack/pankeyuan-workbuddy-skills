#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
生成一张模拟「AI 画的小程序示意图」，用于首次试跑与回归测试。

    python test/make_test_image.py --out test/demo/01-home.png

刻意画得和真实 AI 示意图接近：圆角、渐变、柔和投影、圆润图标。
所有元素坐标都是确定的整数，方便核对还原精度。
"""
import argparse
import os
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H = 750, 1624
FONT = "C:/Windows/Fonts/msyh.ttc"
FONT_B = "C:/Windows/Fonts/msyhbd.ttc"


def font(size, bold=False):
    for p in ([FONT_B] if bold else []) + [FONT]:
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    return ImageFont.load_default()


def grad(w, h, c1, c2, angle=135):
    import math
    base = Image.new("RGB", (2, 256))
    for y in range(256):
        t = y / 255
        base.putpixel((0, y), tuple(int(c1[i] + (c2[i] - c1[i]) * t) for i in range(3)))
        base.putpixel((1, y), tuple(int(c1[i] + (c2[i] - c1[i]) * t) for i in range(3)))
    img = base.resize((max(w, h) * 2, max(w, h) * 2), Image.LANCZOS)
    img = img.rotate(-(angle - 90), resample=Image.BICUBIC, expand=False)
    left = (img.width - w) // 2
    top = (img.height - h) // 2
    return img.crop((left, top, left + w, top + h))


def shadow(canvas, box, radius, color=(0, 0, 0, 26), blur=16, dy=6):
    layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    x, y, w, h = box
    d.rounded_rectangle([x, y + dy, x + w, y + dy + h], radius=radius, fill=color)
    layer = layer.filter(ImageFilter.GaussianBlur(blur / 2))
    canvas.alpha_composite(layer)


def paste_rgba(canvas, box, radius, rgba, shape="rect"):
    """半透明形状必须画到独立图层再合成，直接 draw 会变成实色"""
    x, y, w, h = [int(v) for v in box]
    layer = Image.new("RGBA", (max(1, w), max(1, h)), (0, 0, 0, 0))
    d2 = ImageDraw.Draw(layer)
    if shape == "ellipse":
        d2.ellipse([0, 0, w - 1, h - 1], fill=rgba)
    else:
        d2.rounded_rectangle([0, 0, w - 1, h - 1], radius=radius, fill=rgba)
    canvas.alpha_composite(layer, (x, y))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="test/demo/01-home.png")
    args = ap.parse_args()

    img = Image.new("RGBA", (W, H), (255, 255, 255, 255))
    d = ImageDraw.Draw(img)

    # 顶部品牌渐变区
    top = grad(W, 420, (255, 107, 53), (255, 45, 85), 135)
    img.paste(top, (0, 0))

    # 状态栏
    d.text((40, 24), "9:41", font=font(28, True), fill=(255, 255, 255))
    for i in range(3):
        paste_rgba(img, (560 + i * 34, 30, 20, 20), 3, (255, 255, 255, 230 - i * 40))
    paste_rgba(img, (672, 30, 42, 20), 6, (255, 255, 255, 210))

    # 标题
    d.text((40, 96), "今日推荐", font=font(48, True), fill=(255, 255, 255))
    d.text((40, 164), "上海国际会展中心 · 周末场", font=font(26), fill=(255, 255, 255, 210))

    # 搜索框
    shadow(img, (40, 228, 670, 88), 44)
    d.rounded_rectangle([40, 228, 710, 316], radius=44, fill=(255, 255, 255))
    d.ellipse([76, 254, 108, 286], outline=(150, 156, 170), width=4)
    d.line([104, 282, 116, 294], fill=(150, 156, 170), width=4)
    d.text((132, 254), "搜索展会、品牌、活动", font=font(28), fill=(190, 195, 205))

    # 轮播 banner
    shadow(img, (40, 352, 670, 300), 28, blur=22, dy=8)
    banner = grad(670, 300, (43, 92, 255), (110, 70, 255), 120)
    mask = Image.new("L", (670, 300), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, 669, 299], radius=28, fill=255)
    img.paste(banner, (40, 352), mask)
    d.text((88, 410), "2026 春季家博会", font=font(44, True), fill=(255, 255, 255))
    d.text((88, 476), "3.18 - 3.22   国家会展中心", font=font(26), fill=(230, 235, 255))
    d.rounded_rectangle([88, 536, 268, 592], radius=28, fill=(255, 255, 255))
    d.text((120, 550), "立即预登记", font=font(26, True), fill=(43, 92, 255))
    for i in range(3):
        x = 340 + i * 18
        d.ellipse([x, 616, x + 10, 626], fill=(255, 255, 255) if i == 0 else (255, 255, 255, 120))

    # 金刚区
    icons = [("门票", (255, 125, 0)), ("展商", (43, 92, 255)), ("活动", (0, 180, 42)), ("服务", (114, 46, 209))]
    for i, (label, color) in enumerate(icons):
        cx = 40 + 88 + i * 168
        paste_rgba(img, (cx - 44, 700, 88, 88), 0, tuple(list(color) + [30]), shape="ellipse")
        d.ellipse([cx - 26, 718, cx + 26, 770], fill=color)
        tw = d.textlength(label, font=font(26))
        d.text((cx - tw / 2, 804), label, font=font(26), fill=(60, 66, 78))

    # 区块标题
    d.text((40, 892), "热门活动", font=font(36, True), fill=(29, 33, 41))
    d.text((640, 900), "查看全部 >", font=font(24), fill=(134, 144, 156))

    # 卡片 1
    shadow(img, (40, 960, 670, 240), 24, blur=18, dy=6)
    d.rounded_rectangle([40, 960, 710, 1200], radius=24, fill=(255, 255, 255))
    thumb = grad(200, 200, (255, 214, 165), (255, 150, 128), 135)
    tm = Image.new("L", (200, 200), 0)
    ImageDraw.Draw(tm).rounded_rectangle([0, 0, 199, 199], radius=20, fill=255)
    img.paste(thumb, (60, 980), tm)
    d.text((288, 990), "智能家居专场", font=font(30, True), fill=(29, 33, 41))
    d.text((288, 1040), "全场满 3000 减 500", font=font(24), fill=(134, 144, 156))
    paste_rgba(img, (288, 1092, 160, 44), 22, (255, 45, 85, 26))
    d.text((304, 1102), "限时 3 天", font=font(22, True), fill=(255, 45, 85))
    d.text((560, 1000), "¥1999", font=font(34, True), fill=(255, 45, 85))

    # 卡片 2
    shadow(img, (40, 1224, 670, 240), 24, blur=18, dy=6)
    d.rounded_rectangle([40, 1224, 710, 1464], radius=24, fill=(255, 255, 255))
    thumb2 = grad(200, 200, (168, 224, 255), (100, 160, 255), 135)
    img.paste(thumb2, (60, 1244), tm)
    d.text((288, 1254), "全屋定制特惠", font=font(30, True), fill=(29, 33, 41))
    d.text((288, 1304), "免费上门测量设计", font=font(24), fill=(134, 144, 156))
    d.text((556, 1264), "¥0", font=font(34, True), fill=(255, 45, 85))

    # TabBar
    d.rectangle([0, 1496, W, H], fill=(255, 255, 255))
    d.line([0, 1496, W, 1496], fill=(240, 241, 244), width=2)
    tabs = [("首页", True), ("展会", False), ("消息", False), ("我的", False)]
    for i, (label, active) in enumerate(tabs):
        cx = 94 + i * 188
        color = (255, 45, 85) if active else (134, 144, 156)
        d.ellipse([cx - 16, 1526, cx + 16, 1558], fill=color)
        tw = d.textlength(label, font=font(22))
        d.text((cx - tw / 2, 1570), label, font=font(22), fill=color)

    os.makedirs(os.path.dirname(os.path.abspath(args.out)) or ".", exist_ok=True)
    img.convert("RGB").save(args.out)
    print("已生成模拟示意图: %s (%dx%d)" % (args.out, W, H))


if __name__ == "__main__":
    main()
