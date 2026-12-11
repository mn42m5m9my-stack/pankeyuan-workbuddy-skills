#!/usr/bin/env node
/**
 * build-multisize.mjs —— 一份版式，一次出多个尺寸（每个都是图层可编辑 PSD）
 *
 * 核心不是「把图等比缩小」。等比缩整张图会让字号失衡：横版字太小、方图字太大。
 * 这里按面积重算字号，坐标按轴比例重排，渲染后还会检测文字有没有越界，
 * 越界就自动回收字号重排（最多 3 轮），保证任何尺寸都不破版。
 *
 * 用法：
 *   node build-multisize.mjs <spec.json>
 *   node build-multisize.mjs <spec.json> --sizes 1080x1440,1080x1080,1080x1920,1920x1080
 *   node build-multisize.mjs <spec.json> --out ./output/multi
 *   node build-multisize.mjs <spec.json> --only 1x1
 *   node build-multisize.mjs <spec.json> --no-png --no-sheet
 *
 * spec 里也可以写死尺寸清单（与命令行 --sizes 等价）：
 *   "variants": [
 *     { "name": "3x4",  "width": 1080, "height": 1440 },
 *     { "name": "1x1",  "width": 1080, "height": 1080 },
 *     { "name": "9x16", "width": 1080, "height": 1920, "bgFit": "cover" },
 *     { "name": "16x9", "width": 1920, "height": 1080 }
 *   ]
 *
 * 没写 variants 也没给 --sizes 时，用一套常用尺寸：原尺寸 + 1:1 + 9:16 + 16:9。
 */

import fs from 'node:fs';
import path from 'node:path';
import { createEngine } from './core.mjs';

/* ══════════════════════════════════════════════════════════
   0. 参数
   ══════════════════════════════════════════════════════════ */

const args = process.argv.slice(2);
const flags = new Set(args.filter((a) => a.startsWith('--')));
const specPath = args.find((a) => !a.startsWith('--'));
const optVal = (name) => {
  const i = args.indexOf(name);
  return i >= 0 ? args[i + 1] : null;
};

if (!specPath) {
  console.error('用法: node build-multisize.mjs <spec.json> [--sizes WxH,...] [--out 目录] [--only 名字] [--no-png] [--no-sheet]');
  process.exit(2);
}

const SPEC_FILE = path.resolve(specPath);
if (!fs.existsSync(SPEC_FILE)) {
  console.error('找不到 spec 文件: ' + SPEC_FILE);
  process.exit(2);
}

let spec;
try {
  spec = JSON.parse(fs.readFileSync(SPEC_FILE, 'utf8').replace(/^\uFEFF/, ''));
} catch (e) {
  console.error('spec.json 解析失败: ' + e.message);
  process.exit(2);
}

const ROOT = path.dirname(SPEC_FILE);
const BASE_W = Math.round(Number(spec.width) || 1080);
const BASE_H = Math.round(Number(spec.height) || 1440);
const NAME = spec.name || 'poster';

/* ══════════════════════════════════════════════════════════
   1. 尺寸清单
   ══════════════════════════════════════════════════════════ */

const ASPECT_PRESETS = {
  '1:1': [1080, 1080],
  '4:5': [1080, 1350],
  '3:4': [1080, 1440],
  '9:16': [1080, 1920],
  '16:9': [1920, 1080],
  '4:3': [1440, 1080],
  '2:1': [2400, 1200],
  'a4': [2480, 3508],
  'a3': [3508, 4961],
};

/** "1080x1440" / "3:4" / "1080*1440@2x" → {width, height, name} */
function parseSizeToken(tok) {
  const t = String(tok).trim().toLowerCase();
  if (!t) return null;
  if (ASPECT_PRESETS[t]) {
    const [w, h] = ASPECT_PRESETS[t];
    return { name: t, width: w, height: h };
  }
  const m = /^(\d+)\s*[x*×]\s*(\d+)(?:@([\d.]+)x)?$/.exec(t);
  if (!m) return null;
  const mul = m[3] ? Number(m[3]) : 1;
  return {
    name: `${m[1]}x${m[2]}${m[3] ? '@' + m[3] + 'x' : ''}`,
    width: Math.round(Number(m[1]) * mul),
    height: Math.round(Number(m[2]) * mul),
  };
}

let variants = [];

const sizesArg = optVal('--sizes');
if (sizesArg) {
  for (const tok of sizesArg.split(',')) {
    const v = parseSizeToken(tok);
    if (!v) {
      console.error('看不懂的尺寸写法：' + tok + '（要写成 1080x1440 或 3:4）');
      process.exit(2);
    }
    variants.push(v);
  }
} else if (Array.isArray(spec.variants) && spec.variants.length) {
  for (const v of spec.variants) {
    const w = Math.round(Number(v.width) || 0);
    const h = Math.round(Number(v.height) || 0);
    if (!w || !h) {
      console.error('variants 里有一项缺 width/height：' + JSON.stringify(v));
      process.exit(2);
    }
    variants.push({ ...v, width: w, height: h, name: v.name || `${w}x${h}` });
  }
} else {
  // 没声明 → 原尺寸 + 三个最常用比例
  variants = [
    { name: `${BASE_W}x${BASE_H}`, width: BASE_W, height: BASE_H },
    { name: '1x1', width: 1080, height: 1080 },
    { name: '9x16', width: 1080, height: 1920 },
    { name: '16x9', width: 1920, height: 1080 },
  ];
}

// 去重（同名同尺寸只留一份）
const seen = new Set();
variants = variants.filter((v) => {
  const k = v.name || `${v.width}x${v.height}`;
  if (seen.has(k)) return false;
  seen.add(k);
  return true;
});

const onlyArg = optVal('--only');
if (onlyArg) {
  const keys = onlyArg.split(',').map((s) => s.trim().toLowerCase());
  variants = variants.filter(
    (v) => keys.includes(String(v.name).toLowerCase()) || keys.includes(`${v.width}x${v.height}`)
  );
  if (!variants.length) {
    console.error('--only 没有匹配到任何尺寸：' + onlyArg);
    process.exit(2);
  }
}

/* ══════════════════════════════════════════════════════════
   2. 尺寸派生：坐标按轴缩放，字号按面积重算
   ══════════════════════════════════════════════════════════ */

const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));

/**
 * 字号系数 k（相对基准版式，基准恒为 1）。
 *  - 面积开方：保证画面「文字占比」在不同尺寸下观感一致（纯短边比例会让方图字过大）
 *  - 长宽比修正：越扁的画布纵向空间越紧，字号略收，避免上下挤成一坨
 * 这是估算值，不是圣旨。个别尺寸觉得字大/字小，在该 variant 里写 "sizeScale": 0.95 微调。
 */
function sizeScale(bw, bh, tw, th) {
  const norm = (a, b, c, d) => {
    const areaRatio = Math.sqrt((c * d) / (a * b));
    // 越扁的画布纵向越吃紧，字号要收；竖版拉长时也别跟着面积一起膨胀
    const aspectFix = clamp(Math.pow(c / d / (a / b), -0.15), 0.82, 1.08);
    return areaRatio * aspectFix;
  };
  return clamp(norm(bw, bh, tw, th) / norm(bw, bh, bw, bh), 0.35, 2.6);
}

function deriveVariant(base, variant, kAdj = 1) {
  const bw = Math.round(Number(base.width) || 1080);
  const bh = Math.round(Number(base.height) || 1440);
  const tw = variant.width;
  const th = variant.height;

  const sx = tw / bw;
  const sy = th / bh;
  const k = sizeScale(bw, bh, tw, th) * (variant.sizeScale != null ? Number(variant.sizeScale) || 1 : 1) * kAdj;

  // 安全内边距：字太靠近边缘在多尺寸里最容易翻车
  const safe = Math.round(Math.min(tw, th) * 0.025);

  const num = (v, d = 0) => (Number.isFinite(Number(v)) ? Number(v) : d);

  /**
   * 纵向定位：分段锚定，不是整体按高度拉伸。
   *
   * 海报的纵向结构永远是「顶部内容贴上、底部内容贴下」，中间是主体图。
   * 如果整体按 sy 拉伸，1920×1080 的横版会把底部日期硬拽到画面中间压住沙发。
   * 所以：靠上的层按字号系数从顶部往下排，靠下的层从底部往上排，中间 15% 平滑过渡。
   */
  const mapY = (y) => {
    const t = clamp((y / bh - 0.5) / 0.15, 0, 1);
    const fromTop = y * k;
    const fromBottom = th - (bh - y) * k;
    return Math.round(fromTop * (1 - t) + fromBottom * t);
  };

  const layers = (Array.isArray(base.layers) ? base.layers : []).map((L) => {
    const kind = L.type === 'rect' ? 'rect' : L.type === 'image' ? 'image' : 'text';
    const out = { ...L };

    if (kind === 'text') {
      const align = L.align || 'left';
      out.size = Math.max(6, Math.round(num(L.size, 40) * k));
      if (L.lineHeight != null) out.lineHeight = Math.round(num(L.lineHeight) * k);
      out.y = mapY(num(L.y));
      let x = num(L.x) * sx;
      // 把锚点拉回安全区，避免左/右贴边
      if (align === 'left') x = Math.max(safe, x);
      else if (align === 'right') x = Math.min(tw - safe, x);
      else x = clamp(x, safe, tw - safe);
      out.x = Math.round(x * 10) / 10;
      return out;
    }

    if (kind === 'rect') {
      out.x = Math.round(num(L.x) * sx);
      out.y = mapY(num(L.y));
      out.w = Math.max(1, Math.round(num(L.w, 1) * sx));
      // 线宽跟字号走，不跟画布走：1px 细线放大到 1.8px 会显得变粗糙
      out.h = Math.max(1, Math.round(num(L.h, 1) * k));
      return out;
    }

    out.x = Math.round(num(L.x) * sx);
    out.y = mapY(num(L.y));
    out.w = Math.max(1, Math.round(num(L.w, 1) * k));
    out.h = Math.max(1, Math.round(num(L.h, 1) * k));
    return out;
  });

  return {
    ...base,
    name: variant.name || `${tw}x${th}`,
    width: tw,
    height: th,
    // 多尺寸一律铺满居中裁切：留白比裁切难看得多
    bgFit: variant.bgFit || base.bgFit || 'cover',
    bgOffsetX: Math.round(num(base.bgOffsetX) * sx),
    bgOffsetY: Math.round(num(base.bgOffsetY) * sy),
    layers,
    _meta: { k, sx, sy, safe, kAdj },
  };
}

/**
 * 检查文字有没有冲出安全区，返回需要收缩的比例（1 = 刚好放得下）。
 * 插画型海报容忍轻微出血，所以安全区只留 2.5%。
 */
function fitRatio(r, safe) {
  let worst = 1;
  for (const t of r.texts) {
    const ink = t.ink;
    if (!ink) continue;
    const availRight = r.width - safe;
    const availLeft = safe;
    const availBottom = r.height - Math.round(safe * 0.6);

    const w = ink.right - ink.left;
    if (ink.right > availRight && w > 0) {
      const room = availRight - ink.left;
      if (room > 0) worst = Math.max(worst, w / room);
    }
    if (ink.left < availLeft && w > 0) {
      const room = ink.right - availLeft;
      if (room > 0) worst = Math.max(worst, w / room);
    }
    if (ink.bottom > availBottom) {
      const h = ink.bottom - ink.top;
      const room = availBottom - ink.top;
      if (room > 0 && h > 0) worst = Math.max(worst, h / room);
    }
  }
  return worst > 1 ? 1 / worst : 1;
}

/* ══════════════════════════════════════════════════════════
   3. 逐尺寸生成
   ══════════════════════════════════════════════════════════ */

const depsDirArg = optVal('--deps');
const engine = createEngine({ depsDir: depsDirArg || undefined });

const outDirArg = optVal('--out');
const OUT_DIR = outDirArg
  ? path.resolve(process.cwd(), outDirArg)
  : path.resolve(ROOT, spec.psdOut ? path.dirname(spec.psdOut) : 'output');
fs.mkdirSync(OUT_DIR, { recursive: true });

const wantPng = !flags.has('--no-png');
const safeFile = (s) => String(s).replace(/[\\/:*?"<>|]/g, '-').replace(/\s+/g, '_');

const results = [];
const t0 = Date.now();

for (const variant of variants) {
  const tStart = Date.now();
  let kAdj = 1;
  let derived = null;
  let r = null;
  let rounds = 0;

  for (let round = 0; round < 3; round++) {
    rounds = round + 1;
    derived = deriveVariant(spec, variant, kAdj);
    r = await engine.render(derived, ROOT, { png: wantPng });
    const need = fitRatio(r, derived._meta.safe);
    if (need > 0.985) break; // 放得下
    kAdj *= need * 0.985; // 稍微多收一点，避免贴着边缘
  }

  /* 背景裁切太狠（横版拿竖图硬裁）时，自动压一层渐变遮罩保可读性。
     裁掉一半画面的情况下，白字直接压在亮部会糊掉——这层遮罩是交付底线，不是美化。 */
  const bgCrop = r.background
    ? Math.max(0, 1 - r.width / r.background.dw, 1 - r.height / r.background.dh)
    : 0;
  let autoScrim = false;
  if (r.background && bgCrop > 0.3 && derived.scrim === undefined) {
    derived = {
      ...derived,
      scrim: bgCrop > 0.45 ? { overall: 0.14, top: 0.34, bottom: 0.62 } : { top: 0.28, bottom: 0.58 },
    };
    r = await engine.render(derived, ROOT, { png: wantPng });
    autoScrim = true;
  }

  const base = `${safeFile(NAME)}-${safeFile(derived.name)}`;
  const psdOut = path.join(OUT_DIR, base + '.psd');
  fs.writeFileSync(psdOut, r.psdBuffer);

  let pngOut = null;
  if (r.pngBuffer) {
    pngOut = path.join(OUT_DIR, base + '.png');
    fs.writeFileSync(pngOut, r.pngBuffer);
  }

  results.push({
    name: derived.name,
    width: r.width,
    height: r.height,
    k: derived._meta.k,
    kAdj,
    rounds,
    bgCrop,
    autoScrim,
    psdOut,
    pngOut,
    psdBytes: r.psdBuffer.length,
    stats: r.stats,
    warnings: r.warnings,
    ms: Date.now() - tStart,
    pngBuffer: r.pngBuffer,
  });

  console.log(
    `  ${String(derived.name).padEnd(10)} ${String(r.width + '×' + r.height).padEnd(11)}` +
      `字号×${derived._meta.k.toFixed(2)}  图层 ${r.stats.layers}（文本 ${r.stats.textLayers}）` +
      `  ${(r.psdBuffer.length / 1024 / 1024).toFixed(1)}MB  ${Date.now() - tStart}ms` +
      (rounds > 1 ? `  重排 ${rounds} 轮` : '') +
      (autoScrim ? `  背景裁切 ${(bgCrop * 100).toFixed(0)}% → 自动加遮罩` : '')
  );
}

/* ══════════════════════════════════════════════════════════
   4. 尺寸对比联系表
   ══════════════════════════════════════════════════════════ */

let sheetPath = null;
const sheetable = results.filter((r) => r.pngBuffer);
if (!flags.has('--no-sheet') && sheetable.length > 1) {
  const { createCanvas, loadImage } = engine.canvas;
  const TH = 560; // 每个缩略图的统一高度
  const GAP = 36;
  const PAD = 48;
  const LABEL = 46;

  const tiles = [];
  for (const r of sheetable) {
    const img = await loadImage(Buffer.from(r.pngBuffer));
    const s = TH / img.height;
    tiles.push({ img, w: Math.round(img.width * s), h: TH, label: `${r.width} × ${r.height}`, name: r.name });
  }

  const totW = PAD * 2 + tiles.reduce((a, t) => a + t.w, 0) + GAP * (tiles.length - 1);
  const totH = PAD * 2 + TH + LABEL;

  const sheet = createCanvas(totW, totH);
  const sc = sheet.getContext('2d');
  sc.fillStyle = '#0d1117';
  sc.fillRect(0, 0, totW, totH);

  let x = PAD;
  for (const t of tiles) {
    // 细边框，让白底海报在深色底上也能看出边界
    sc.strokeStyle = 'rgba(255,255,255,0.14)';
    sc.lineWidth = 1;
    sc.strokeRect(x + 0.5, PAD + 0.5, t.w - 1, t.h - 1);
    sc.drawImage(t.img, x, PAD, t.w, t.h);

    sc.fillStyle = '#9aa5b1';
    sc.font = `22px "${engine.sheetFont(400)}"`;
    sc.textAlign = 'center';
    sc.fillText(t.label, x + t.w / 2, PAD + t.h + 32);
    x += t.w + GAP;
  }

  sheetPath = path.join(OUT_DIR, safeFile(NAME) + '-尺寸对比.png');
  fs.writeFileSync(sheetPath, await sheet.encode('png'));
}

/* ══════════════════════════════════════════════════════════
   5. 报告
   ══════════════════════════════════════════════════════════ */

const allWarnings = [...new Set(results.flatMap((r) => r.warnings))];

console.log('');
console.log(`基准版式  ${BASE_W}×${BASE_H}`);
console.log(`输出尺寸  ${results.length} 个 → ${OUT_DIR}`);
console.log('');
for (const r of results) {
  console.log(`  ${r.psdOut}`);
  if (r.pngOut) console.log(`  ${r.pngOut}`);
}
if (sheetPath) {
  console.log('');
  console.log(`  ${sheetPath}`);
}
console.log('');
console.log(`总耗时    ${((Date.now() - t0) / 1000).toFixed(1)}s`);
if (allWarnings.length) {
  console.log('');
  console.log('提示：');
  for (const w of allWarnings) console.log('  · ' + w);
}
console.log('');
