# -*- coding: utf-8 -*-
"""产品图预处理：纯色背景抠图、按内容裁边、按图框降采样。

设计原则
--------
1. **可选依赖**：Pillow 没装时 available() 返回 False，调用方跳过全部处理，
   主流程一行都不受影响（这个 skill 的底线是「零第三方依赖也能跑」）。
2. **宁可不动，不可抠坏**：抠完做面积自检，保留面积不在合理区间就回退原图，
   并把原因写进报告，而不是交一张边缘烂掉的图。
3. **只处理纯色背景**：棚拍黑底/白底能抠干净；环境实拍、渐变、带投影一律跳过，
   只提示「建议人工抠图」。硬抠复杂背景的结果一定比不抠更难看。

用法
----
    from img_prep import available, prepare
    meta = prepare("原图.jpg", "out.png", bg="auto", trim=True, max_px=1600)
"""

import os
import shutil

try:
    from PIL import Image, ImageChops, ImageFilter, ImageOps
    _PIL = True
except Exception:  # pragma: no cover - 环境相关
    _PIL = False


# 纯色判定的两个阈值
SOLID_RATIO = 0.88      # 边缘像素里「接近中位色」的占比达到这个值才认为是纯色背景
SOLID_BAND_TOL = 20     # 「接近中位色」的容差（单通道）
DEFAULT_TOL = 14        # 抠图色差阈值（越小白边越少，但抠不干净）

# 抠图结果自检区间：保留面积占比
KEEP_MIN = 0.05
KEEP_MAX = 0.93

SCAN_SIZE = 320     # 连通性判定用的降采样边长，越小越快、越大越准


def available():
    return _PIL


def _edge_stats(im):
    """取四条边的条带，返回（中位背景色, 贴近占比）。"""
    w, h = im.size
    b = max(2, min(w, h) // 120)
    strips = [im.crop((0, 0, w, b)), im.crop((0, h - b, w, h)),
              im.crop((0, 0, b, h)), im.crop((w - b, 0, w, h))]
    px = []
    for s in strips:
        if s.width > 120 or s.height > 120:
            s = s.resize((min(120, s.width), min(120, s.height)), Image.BILINEAR)
        px.extend(list(s.getdata()))
    if not px:
        return (255, 255, 255), 0.0
    med = []
    for i in range(3):
        ch = sorted(p[i] for p in px)
        med.append(ch[len(ch) // 2])
    bg = tuple(med)
    near = 0
    for p in px:
        if max(abs(p[i] - bg[i]) for i in range(3)) <= SOLID_BAND_TOL:
            near += 1
    return bg, near / float(len(px))


def analyse(path):
    """不处理，只看：这图是什么背景，值不值得抠。"""
    if not _PIL:
        return {"ok": False, "why": "no-pillow"}
    try:
        with Image.open(path) as im0:
            im = ImageOps.exif_transpose(im0)
            has_a = im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info)
            if has_a:
                a = im.convert("RGBA").split()[-1]
                lo, hi = a.getextrema()
                if lo < 250:
                    return {"ok": True, "mode": "alpha", "bg": None,
                            "ratio": 1.0, "size": im.size}
            rgb = im.convert("RGB")
            bg, ratio = _edge_stats(rgb)
            mode = "solid" if ratio >= SOLID_RATIO else "complex"
            return {"ok": True, "mode": mode, "bg": bg,
                    "ratio": round(ratio, 3), "size": im.size}
    except Exception as e:
        return {"ok": False, "why": str(e)}


def _coarse_bg(rgb, bg):
    """从四条边向内做扫描线，判断哪些区域是「与画布外缘连通」的背景。

    纯色差抠图最大的翻车点：产品内部有和背景同色的区域（白底上的白家电、
    黑底上的黑色家具），会被一起抠穿，成品中间出现一个透出展台的洞。

    这里不做精确连通域（Pillow 里跑不动），而是降采样后逐行逐列从外向内扫：
    撞到第一个非背景像素就停。产品内部的同色块因为被产品包着，扫描到不了，
    自然被保留；代价是「产品贴边、整行都是产品」的位置抠不干净——宁可少抠，
    不可抠穿。
    """
    small = rgb.copy()
    small.thumbnail((SCAN_SIZE, SCAN_SIZE), Image.BILINEAR)
    w, h = small.size
    px = small.load()
    tol = SOLID_BAND_TOL

    def near(p):
        return max(abs(p[0] - bg[0]), abs(p[1] - bg[1]), abs(p[2] - bg[2])) <= tol

    keep = bytearray(w * h)               # 1 = 外部背景

    for y in range(h):
        base = y * w
        x = 0
        while x < w and near(px[x, y]):
            keep[base + x] = 1
            x += 1
        x = w - 1
        while x >= 0 and near(px[x, y]):
            keep[base + x] = 1
            x -= 1
    for x in range(w):
        y = 0
        while y < h and near(px[x, y]):
            keep[y * w + x] = 1
            y += 1
        y = h - 1
        while y >= 0 and near(px[x, y]):
            keep[y * w + x] = 1
            y -= 1

    m = Image.frombytes("L", (w, h), bytes(255 if v else 0 for v in keep))
    # 放大回原尺寸，并往外膨胀补偿降采样误差（多留一圈，之后由色差精修卡边）
    m = m.resize(rgb.size, Image.NEAREST)
    grow = max(3, min(rgb.size) // 90)
    m = m.filter(ImageFilter.MaxFilter(grow * 2 + 1))
    return m


def _cut_solid(rgb, bg, tol, guard=True):
    """色差抠图：生成 alpha，边缘内收 1px 去杂边。

    guard=True 时再与「与画布外缘连通的背景」取交，防止抠穿产品内部的同色区域。
    """
    base = Image.new("RGB", rgb.size, tuple(bg))
    diff = ImageChops.difference(rgb, base)
    r, g, b = diff.split()
    d = ImageChops.lighter(ImageChops.lighter(r, g), b)   # 三通道最大差
    lo = float(tol)
    hi = float(tol) * 2.2
    alpha = d.point(lambda v: 0 if v <= lo else (255 if v >= hi else int(255.0 * (v - lo) / (hi - lo))))
    if guard:
        # 「透明」这件事只允许发生在与画布外缘连通的那片区域里。
        # 注意方向：coarse 的 255 是背景，要做的是
        #   alpha_final = 255 - (255 - alpha) * coarse / 255
        # 直接 multiply(alpha, coarse) 会把产品本身抹成透明，是反的。
        alpha = ImageChops.invert(ImageChops.multiply(
            ImageChops.invert(alpha), _coarse_bg(rgb, bg)))
    # 内收：把接近边缘的半透明像素再往里收一圈，消掉背景色溢出的毛边
    alpha = alpha.filter(ImageFilter.MinFilter(3))
    out = rgb.copy()
    out.putalpha(alpha)
    return out


def _mean_alpha(im):
    a = im.split()[-1]
    hist = a.histogram()
    total = sum(hist) or 1
    return sum(i * c for i, c in enumerate(hist)) / 255.0 / total


def prepare(src, dst, bg="auto", trim=True, max_px=0, tol=None, quality=95):
    """把一张产品图处理成适合置入图框的文件。

    bg     : auto（检测到纯色才抠）/ off（不抠）/ force（强制按边缘色抠）
    trim   : 抠图或带透明通道后，按内容裁掉四周留白
    max_px : 长边像素上限，0 表示不缩
    tol    : 抠图色差阈值，None 用默认值

    返回 dict：ok / out / mode / note / size_before / size_after / trimmed
    """
    src = str(src)
    dst = str(dst)
    meta = {"ok": False, "out": src, "mode": "copy", "note": "",
            "size_before": None, "size_after": None, "trimmed": False}

    if not _PIL:
        shutil.copy2(src, dst)
        meta.update(ok=True, out=dst, note="未安装 Pillow，已跳过抠图与降采样")
        return meta

    tol = DEFAULT_TOL if tol is None else int(tol)

    try:
        with Image.open(src) as im0:
            im = ImageOps.exif_transpose(im0)
            meta["size_before"] = im.size
            mode = im.mode

            # CMYK / P / 16bit 统一转 RGB，否则置入偏色
            if mode == "CMYK":
                im = im.convert("RGB")
                meta["note"] = "CMYK 转 RGB"

            has_alpha = mode in ("RGBA", "LA") or (mode == "P" and "transparency" in im.info)
            alpha_used = False
            if has_alpha:
                rgba = im.convert("RGBA")
                if rgba.split()[-1].getextrema()[0] < 250:
                    alpha_used = True
                    work = rgba
                else:
                    work = rgba.convert("RGB")
            else:
                work = im.convert("RGB")

            if not alpha_used:
                edge_bg, ratio = _edge_stats(work)
                solid = ratio >= SOLID_RATIO
                do_cut = (bg == "force") or (bg == "auto" and solid)
                if do_cut:
                    cut = _cut_solid(work, edge_bg, tol)
                    keep = _mean_alpha(cut)
                    if keep < KEEP_MIN or keep > KEEP_MAX:
                        meta["note"] = ("抠图结果不可靠（保留面积 %.0f%%），已回退原图；"
                                        "建议人工抠图或把 imageBg 设为 off" % (keep * 100))
                        work = work.convert("RGB")
                    else:
                        work = cut
                        alpha_used = True
                        meta["mode"] = "cut"
                else:
                    meta["mode"] = "complex"
                    if bg != "off":
                        meta["note"] = ("背景非纯色（边缘贴合 %.0f%%），未抠图；"
                                        "需要干净边缘请人工抠图后放进表格" % (ratio * 100))

            # 按内容裁边：只对已经拿到干净透明边的图有效；
            # 复杂背景硬裁会切到产品或投影，宁可不动
            if trim and alpha_used:
                bb = work.split()[-1].getbbox()
                if bb and (bb[0] > 0 or bb[1] > 0 or bb[2] < work.width or bb[3] < work.height):
                    work = work.crop(bb)
                    meta["trimmed"] = True

            # 降采样：长边超限才缩，缩完产品像素密度刚好够用，PSD 体积小很多
            if max_px and max(work.size) > max_px:
                work.thumbnail((max_px, max_px), Image.LANCZOS)

            meta["size_after"] = work.size
            out_dir = os.path.dirname(dst)
            if out_dir and not os.path.isdir(out_dir):
                os.makedirs(out_dir, exist_ok=True)

            if alpha_used:
                if not dst.lower().endswith(".png"):
                    dst = os.path.splitext(dst)[0] + ".png"
                work.save(dst, "PNG", optimize=True)
            elif dst.lower().endswith(".png"):
                # 调用方要 PNG 但这次没抠图：别把 JPEG 数据写进 .png，
                # 扩展名和内容不一致时 PS 会读失败
                work.convert("RGB").save(dst, "PNG", optimize=True)
            else:
                work.convert("RGB").save(dst, "JPEG", quality=quality, subsampling=1)
            meta.update(ok=True, out=dst)
            return meta
    except Exception as e:
        try:
            shutil.copy2(src, dst)
        except Exception:
            pass
        meta.update(ok=True, out=dst, mode="copy", note="处理失败已用原图：%s" % e)
        return meta


if __name__ == "__main__":
    import argparse
    import json

    ap = argparse.ArgumentParser(description="看一张产品图的背景类型，或试处理一次")
    ap.add_argument("image")
    ap.add_argument("--prepare", default="", help="处理并输出到这个路径")
    ap.add_argument("--bg", default="auto", choices=["auto", "off", "force"])
    ap.add_argument("--max-px", type=int, default=0)
    ap.add_argument("--tol", type=int, default=0)
    a = ap.parse_args()

    print(json.dumps(analyse(a.image), ensure_ascii=False, indent=2))
    if a.prepare:
        m = prepare(a.image, a.prepare, bg=a.bg, max_px=a.max_px,
                    tol=(a.tol or None))
        print(json.dumps(m, ensure_ascii=False, indent=2))
