#!/usr/bin/env node
/**
 * image-to-psd.mjs —— 把已有的 JPG / PNG 海报拆成分层可编辑 PSD
 *
 * 与「按风格重新设计一张海报」不同，这条路线不重画任何东西：
 * 用二值蒙版把原图像素按语义切开，数学上保证默认视图与原图逐像素一致。
 *
 *   元素层 E_i : RGB 严格取自原图 I，alpha = 二值蒙版 M_i × 255
 *   背景层 B   : M=0 处严格等于 I，只有 M=1 处才补绘
 *   合成 C     = Σ E_i·M_i + B·(1−ΣM_i)
 *   → M_i=1 时 C=I；M=0 时 C=B=I。蒙版抠得粗一点细一点都不影响还原度。
 *
 * 用法：
 *   node image-to-psd.mjs spec.json
 *   node image-to-psd.mjs spec.json --out ./out --mask-preview
 *   node image-to-psd.mjs spec.json --no-verify      # 跳过逐像素复验（不推荐）
 *
 * spec 见 assets/image-spec-example.json 与 references/image-to-psd.md。
 * 复用 core.mjs 的依赖自举（ag-psd + @napi-rs/canvas），不引入新依赖。
 */

import fs from 'node:fs';
import path from 'node:path';
import { createEngine } from './core.mjs';

/* ══════════════════════════════════════════════════════════
   命令行
   ══════════════════════════════════════════════════════════ */

const argv = process.argv.slice(2);
const specPath = argv.find((a) => !a.startsWith('--'));
const has = (f) => argv.includes(f);
const val = (f) => (argv.includes(f) ? argv[argv.indexOf(f) + 1] : null);

function die(msg) {
  console.error('✗ ' + msg);
  process.exit(2);
}

if (!specPath) {
  console.error('用法: node image-to-psd.mjs <spec.json> [--out 目录] [--mask-preview] [--no-verify] [--deps 目录]');
  process.exit(2);
}
const SPEC_FILE = path.resolve(specPath);
if (!fs.existsSync(SPEC_FILE)) die('找不到 spec 文件: ' + SPEC_FILE);

let spec;
try {
  spec = JSON.parse(fs.readFileSync(SPEC_FILE, 'utf8').replace(/^\uFEFF/, ''));
} catch (e) {
  die('spec.json 解析失败: ' + e.message);
}
const ROOT = path.dirname(SPEC_FILE);
const rel = (p) => (path.isAbsolute(p) ? p : path.join(ROOT, p));

if (!spec.image) die('spec 缺少 image（原图路径）');
const IMAGE = rel(spec.image);
if (!fs.existsSync(IMAGE)) die('找不到原图: ' + IMAGE);
if (!Array.isArray(spec.blocks) || !spec.blocks.length) die('spec 缺少 blocks（至少要一块）');

for (const [i, b] of spec.blocks.entries()) {
  if (!Array.isArray(b.roi) || b.roi.length !== 4) die(`blocks[${i}] 的 roi 必须是 [x0,y0,x1,y1]`);
  const [x0, y0, x1, y1] = b.roi;
  if (x1 <= x0 || y1 <= y0) die(`blocks[${i}] 的 roi 宽高必须为正`);
}

const NAME = spec.name || path.basename(IMAGE, path.extname(IMAGE));

/* ══════════════════════════════════════════════════════════
   读图
   ══════════════════════════════════════════════════════════ */

const engine = createEngine({ depsDir: val('--deps') || undefined });
const { agPsd, canvas } = engine;
const { createCanvas, loadImage, ImageData } = canvas;

const img = await loadImage(IMAGE);
const W = img.width;
const H = img.height;
const srcCanvas = createCanvas(W, H);
const srcCtx = srcCanvas.getContext('2d');
srcCtx.drawImage(img, 0, 0);
const I = srcCtx.getImageData(0, 0, W, H).data; // RGBA，原图基准

for (const [i, b] of spec.blocks.entries()) {
  const [x0, y0, x1, y1] = b.roi;
  if (x0 < 0 || y0 < 0 || x1 > W || y1 > H) die(`blocks[${i}] 的 roi 超出画布 ${W}×${H}`);
}

/* ══════════════════════════════════════════════════════════
   阈值与形态学（全部在 ROI 局部网格上做，最后贴回全画布）
   ══════════════════════════════════════════════════════════ */

/** 默认阈值配方。spec 里 mask 可以传对象覆盖。 */
const PRESETS = {
  slab: null,                                   // 整块矩形，最稳、绝不留残影
  white: { min: 175, maxSpread: 60 },           // 纯白 / 近白文字
  pale: { min: 138, maxSpread: 145, minR: 208 },// 渐变到浅粉的巨型标题、半透明浅字
  capsule: { min: 175, maxSpread: 60 },         // 白色圆角胶囊，后处理填洞
  line: null,                                   // 细线，按矩形切片
  dark: { max: 90, maxSpread: 90 },             // 深色文字
};

function pickPixel(rule, r, g, b) {
  const mx = Math.max(r, g, b);
  const mn = Math.min(r, g, b);
  if (rule.min != null && mn < rule.min) return false;
  if (rule.max != null && mx > rule.max) return false;
  if (rule.maxSpread != null && mx - mn > rule.maxSpread) return false;
  if (rule.minR != null && r < rule.minR) return false;
  if (rule.minG != null && g < rule.minG) return false;
  if (rule.minB != null && b < rule.minB) return false;
  // 主色 dominance：例如饱和红字 r - max(g,b) > 55
  if (rule.dominance != null) {
    const ch = rule.dominantChannel || 'r';
    const v = ch === 'r' ? r : ch === 'g' ? g : b;
    const other = ch === 'r' ? Math.max(g, b) : ch === 'g' ? Math.max(r, b) : Math.max(r, g);
    if (v - other < rule.dominance) return false;
  }
  return true;
}

/** 3×3 膨胀 / 腐蚀，n 轮 */
function morph(m, w, h, n, fillValue) {
  if (n <= 0) return m;
  let cur = m;
  for (let k = 0; k < n; k++) {
    const out = new Uint8Array(cur);
    for (let y = 0; y < h; y++) {
      for (let x = 0; x < w; x++) {
        let hit = false;
        for (let dy = -1; dy <= 1 && !hit; dy++) {
          const yy = y + dy;
          if (yy < 0 || yy >= h) continue;
          for (let dx = -1; dx <= 1; dx++) {
            const xx = x + dx;
            if (xx < 0 || xx >= w) continue;
            if ((cur[yy * w + xx] > 0) === (fillValue > 0)) { hit = true; break; }
          }
        }
        if (hit) out[y * w + x] = fillValue;
      }
    }
    cur = out;
  }
  return cur;
}

/** 去掉面积小于 minArea 的 4 邻域连通块 */
function dropSpecks(m, w, h, minArea) {
  if (!minArea || minArea <= 1) return m;
  const seen = new Uint8Array(w * h);
  const out = new Uint8Array(m);
  const queue = new Int32Array(w * h);
  for (let s = 0; s < w * h; s++) {
    if (!m[s] || seen[s]) continue;
    let head = 0, tail = 0;
    queue[tail++] = s;
    seen[s] = 1;
    const comp = [];
    while (head < tail) {
      const p = queue[head++];
      comp.push(p);
      const px = p % w, py = (p / w) | 0;
      const nb = [px > 0 ? p - 1 : -1, px < w - 1 ? p + 1 : -1, py > 0 ? p - w : -1, py < h - 1 ? p + w : -1];
      for (const q of nb) {
        if (q >= 0 && m[q] && !seen[q]) { seen[q] = 1; queue[tail++] = q; }
      }
    }
    if (comp.length < minArea) for (const p of comp) out[p] = 0;
  }
  return out;
}

/** 逐行填洞：把每行最左到最右白像素之间填满，再逐列做一次。用于圆角胶囊。 */
function fillCapsule(m, w, h) {
  const out = new Uint8Array(m);
  for (let y = 0; y < h; y++) {
    let lo = -1, hi = -1;
    for (let x = 0; x < w; x++) if (m[y * w + x]) { if (lo < 0) lo = x; hi = x; }
    if (lo >= 0) for (let x = lo; x <= hi; x++) out[y * w + x] = 1;
  }
  for (let x = 0; x < w; x++) {
    let lo = -1, hi = -1;
    for (let y = 0; y < h; y++) if (out[y * w + x]) { if (lo < 0) lo = y; hi = y; }
    if (lo >= 0) for (let y = lo; y <= hi; y++) out[y * w + x] = 1;
  }
  return out;
}

/** 生成单块在 ROI 局部的二值蒙版 */
function blockMask(b) {
  const [x0, y0, x1, y1] = b.roi;
  const w = x1 - x0, h = y1 - y0;
  const kind = typeof b.mask === 'string' ? b.mask : 'custom';
  const preset = PRESETS[kind];
  if (kind !== 'custom' && preset === undefined) die(`blocks ${b.id} 的 mask 类型 ${kind} 不认识`);
  const rule = typeof b.mask === 'object' ? { ...(PRESETS[b.mask.base] || {}), ...b.mask, base: undefined } : preset;
  const m = new Uint8Array(w * h);

  if (rule === null) {
    m.fill(1); // slab / line：整块矩形
  } else {
    for (let y = 0; y < h; y++) {
      for (let x = 0; x < w; x++) {
        const s = ((y + y0) * W + (x + x0)) * 4;
        if (pickPixel(rule, I[s], I[s + 1], I[s + 2])) m[y * w + x] = 1;
      }
    }
    // 胶囊要先去碎块再填洞：否则 ROI 边缘一颗杂散白点会把整行连成一片
    m.set(dropSpecks(m, w, h, b.minArea ?? (kind === 'pale' ? 2000 : kind === 'capsule' ? 250 : 6)));
    if (kind === 'capsule' || b.fillRows) m.set(fillCapsule(m, w, h));
    if (b.close) { m.set(morph(m, w, h, b.close, 1)); m.set(morph(m, w, h, b.close, 0)); }
    if (b.grow) m.set(morph(m, w, h, b.grow, 1));
  }
  return { w, h, m };
}

/* ══════════════════════════════════════════════════════════
   分配归属：每块蒙版互斥，先到先得，避免同一像素被两层叠加
   ══════════════════════════════════════════════════════════ */

const claimed = new Int32Array(W * H); // 0 = 背景，i+1 = 第 i 块
const locals = [];
for (const [i, b] of spec.blocks.entries()) {
  const L = blockMask(b);
  const [x0, y0] = b.roi;
  let kept = 0;
  for (let y = 0; y < L.h; y++) {
    for (let x = 0; x < L.w; x++) {
      const p = y * L.w + x;
      if (!L.m[p]) continue;
      const g = (y + y0) * W + (x + x0);
      if (claimed[g]) { L.m[p] = 0; continue; } // 让给先声明的块
      claimed[g] = i + 1;
      kept++;
    }
  }
  L.kept = kept;
  locals.push(L);
  if (!kept) console.warn(`  ! blocks ${b.id}「${b.name}」蒙版为空，已跳过`);
}
const total = new Uint8Array(W * H);
for (let p = 0; p < W * H; p++) total[p] = claimed[p] ? 1 : 0;

if (has('--mask-preview')) {
  const mc = createCanvas(W, H);
  const mctx = mc.getContext('2d');
  const md = mctx.createImageData(W, H);
  for (let p = 0; p < W * H; p++) {
    const v = total[p] ? 255 : 0;
    md.data[p * 4] = md.data[p * 4 + 1] = md.data[p * 4 + 2] = v;
    md.data[p * 4 + 3] = 255;
  }
  mctx.putImageData(md, 0, 0);
  const mp = path.join(ROOT, NAME + '-蒙版.png');
  fs.writeFileSync(mp, mc.toBuffer('image/png'));
  console.log('蒙版预览 ' + mp);
}

/* ══════════════════════════════════════════════════════════
   背景补绘：total=0 处严格等于原图，绝不改动
   ══════════════════════════════════════════════════════════ */

const bgCfg = spec.background || { mode: 'nearest' };
const mode = bgCfg.mode || 'nearest';

/** 每行颜色：取该行未被挖除、且符合 selector 的像素中位数 */
function rowColors(selector) {
  const rows = new Uint8Array(H * 3);
  for (let y = 0; y < H; y++) {
    const ch = [[], [], []];
    for (let x = 0; x < W; x++) {
      const p = y * W + x;
      if (total[p]) continue;
      const s = p * 4, r = I[s], g = I[s + 1], b = I[s + 2];
      let ok = true;
      if (selector === 'saturated-red') ok = r > g * 1.3 && r > b * 1.3 && r > 80;
      else if (selector === 'bright') ok = (r + g + b) / 3 > 140;
      else if (selector === 'dark') ok = (r + g + b) / 3 < 110;
      if (!ok) continue;
      ch[0].push(r); ch[1].push(g); ch[2].push(b);
    }
    for (let c = 0; c < 3; c++) {
      const a = ch[c];
      rows[y * 3 + c] = a.length ? a.sort((u, v) => u - v)[a.length >> 1] : I[(y * W + (W >> 1)) * 4 + c];
    }
  }
  return rows;
}

/** 逐列在未被挖除的行之间做线性插值 */
function columnInterp() {
  const F = new Uint8Array(I.length);
  for (let x = 0; x < W; x++) {
    const good = [];
    for (let y = 0; y < H; y++) if (!total[y * W + x]) good.push(y);
    if (good.length < 2) continue;
    let k = 0;
    for (let y = 0; y < H; y++) {
      const p = (y * W + x) * 4;
      while (k < good.length - 2 && good[k + 1] < y) k++;
      const y0 = good[k], y1 = good[Math.min(k + 1, good.length - 1)];
      const t = y1 === y0 ? 0 : (y - y0) / (y1 - y0);
      for (let c = 0; c < 3; c++) {
        const a = I[(y0 * W + x) * 4 + c], b = I[(y1 * W + x) * 4 + c];
        F[p + c] = Math.round(a + (b - a) * Math.max(0, Math.min(1, t)));
      }
      F[p + 3] = 255;
    }
  }
  return F;
}

/**
 * 多源 BFS，从所有真实像素同时向挖除区传播（近似「最近真实像素」）。
 * 每个像素只处理一次，O(N)；不用固定轮数——大块中心也能填到，不会留下文字形状的兜底残影。
 */
function nearestFill() {
  const N = W * H;
  const F = new Float32Array(N * 3);
  const seen = new Uint8Array(N);
  const queue = new Int32Array(N);
  let head = 0, tail = 0;
  for (let p = 0; p < N; p++) {
    const s = p * 4;
    F[p * 3] = I[s]; F[p * 3 + 1] = I[s + 1]; F[p * 3 + 2] = I[s + 2];
    if (!total[p]) { seen[p] = 1; queue[tail++] = p; }
  }
  const nbOf = (p) => {
    const x = p % W, y = (p / W) | 0;
    return [x > 0 ? p - 1 : -1, x < W - 1 ? p + 1 : -1, y > 0 ? p - W : -1, y < H - 1 ? p + W : -1];
  };
  while (head < tail) {
    const p = queue[head++];
    for (const q of nbOf(p)) {
      if (q < 0 || seen[q] || !total[q]) continue;
      let n = 0, r = 0, g = 0, b = 0;
      for (const t of nbOf(q)) {
        if (t < 0 || !seen[t]) continue;
        r += F[t * 3]; g += F[t * 3 + 1]; b += F[t * 3 + 2]; n++;
      }
      if (!n) continue;
      F[q * 3] = r / n; F[q * 3 + 1] = g / n; F[q * 3 + 2] = b / n;
      seen[q] = 1; queue[tail++] = q;
    }
  }
  const out = new Uint8Array(I.length);
  for (let p = 0; p < N; p++) {
    out[p * 4] = Math.round(F[p * 3]);
    out[p * 4 + 1] = Math.round(F[p * 3 + 1]);
    out[p * 4 + 2] = Math.round(F[p * 3 + 2]);
    out[p * 4 + 3] = 255;
  }
  return out;
}

/** 全局填充色场 */
let field;
if (mode === 'row-gradient') {
  const rc = rowColors(bgCfg.selector || 'saturated-red');
  field = new Uint8Array(I.length);
  for (let y = 0; y < H; y++) {
    for (let x = 0; x < W; x++) {
      const p = (y * W + x) * 4;
      field[p] = rc[y * 3]; field[p + 1] = rc[y * 3 + 1]; field[p + 2] = rc[y * 3 + 2]; field[p + 3] = 255;
    }
  }
} else if (mode === 'column-interp') {
  field = columnInterp();
} else if (mode === 'solid') {
  const c = bgCfg.color || [0, 0, 0];
  field = new Uint8Array(I.length);
  for (let p = 0; p < W * H; p++) {
    field[p * 4] = c[0]; field[p * 4 + 1] = c[1]; field[p * 4 + 2] = c[2]; field[p * 4 + 3] = 255;
  }
} else if (mode === 'nearest') {
  field = nearestFill();
} else {
  die('background.mode 只能是 row-gradient / column-interp / nearest / solid');
}

// 块级覆盖：小信息块往往更适合「就近取真实像素」，大块才适合整片渐变
const needNearest = spec.blocks.some((b) => b.fill === 'nearest') && mode !== 'nearest';
const nearest = needNearest ? nearestFill() : null;

const B = new Uint8ClampedArray(W * H * 4);
for (let p = 0; p < W * H; p++) {
  const s = p * 4;
  if (!total[p]) {
    // 硬约束：蒙版外一个像素都不许动
    B[s] = I[s]; B[s + 1] = I[s + 1]; B[s + 2] = I[s + 2]; B[s + 3] = 255;
    continue;
  }
  const owner = claimed[p] - 1;
  const f = (nearest && spec.blocks[owner]?.fill === 'nearest' ? nearest : field);
  B[s] = f[s]; B[s + 1] = f[s + 1]; B[s + 2] = f[s + 2]; B[s + 3] = 255;
}

// 可选平滑：只在修补区内做，仍然不碰 total=0
const smooth = bgCfg.smooth || 0;
if (smooth > 0) {
  let F = new Float32Array(W * H * 3);
  let next = new Float32Array(W * H * 3);
  for (let p = 0; p < W * H; p++) { F[p * 3] = B[p * 4]; F[p * 3 + 1] = B[p * 4 + 1]; F[p * 3 + 2] = B[p * 4 + 2]; }
  for (let k = 0; k < smooth; k++) {
    next.set(F); // 双缓冲复用，避免每轮分配十几 MB
    for (let y = 0; y < H; y++) {
      for (let x = 0; x < W; x++) {
        const p = y * W + x;
        if (!total[p]) continue;
        const nb = [x > 0 ? p - 1 : p, x < W - 1 ? p + 1 : p, y > 0 ? p - W : p, y < H - 1 ? p + W : p];
        for (let c = 0; c < 3; c++) next[p * 3 + c] = (F[nb[0] * 3 + c] + F[nb[1] * 3 + c] + F[nb[2] * 3 + c] + F[nb[3] * 3 + c]) / 4;
      }
    }
    const t = F; F = next; next = t;
  }
  for (let p = 0; p < W * H; p++) {
    if (!total[p]) continue;
    B[p * 4] = Math.round(F[p * 3]); B[p * 4 + 1] = Math.round(F[p * 3 + 1]); B[p * 4 + 2] = Math.round(F[p * 3 + 2]);
  }
}

/* ══════════════════════════════════════════════════════════
   元素层：按 tight bbox 裁剪，RGB 取自原图，alpha = 二值蒙版
   ══════════════════════════════════════════════════════════ */

function tightBox(L, x0, y0) {
  let bx0 = L.w, by0 = L.h, bx1 = -1, by1 = -1;
  for (let y = 0; y < L.h; y++) {
    for (let x = 0; x < L.w; x++) {
      if (!L.m[y * L.w + x]) continue;
      if (x < bx0) bx0 = x; if (x > bx1) bx1 = x;
      if (y < by0) by0 = y; if (y > by1) by1 = y;
    }
  }
  return bx1 < 0 ? null : { x: bx0 + x0, y: by0 + y0, w: bx1 - bx0 + 1, h: by1 - by0 + 1, lx: bx0, ly: by0 };
}

function layerPixels(L, box) {
  const data = new Uint8ClampedArray(box.w * box.h * 4);
  for (let y = 0; y < box.h; y++) {
    for (let x = 0; x < box.w; x++) {
      const lp = (y + box.ly) * L.w + (x + box.lx);
      const gx = x + box.x, gy = y + box.y;
      const s = (gy * W + gx) * 4, d = (y * box.w + x) * 4;
      data[d] = I[s]; data[d + 1] = I[s + 1]; data[d + 2] = I[s + 2];
      data[d + 3] = L.m[lp] ? 255 : 0;
    }
  }
  return data;
}

const boxes = [];
const elementLayers = [];
for (const [i, b] of spec.blocks.entries()) {
  const [x0, y0] = b.roi;
  const box = tightBox(locals[i], x0, y0);
  boxes.push(box);
  if (!box) continue;
  elementLayers.push({
    name: `${b.id || String(i + 1).padStart(2, '0')} ${b.name || '元素'} [保真像素·可移动隐藏]`,
    left: box.x, top: box.y,
    imageData: { width: box.w, height: box.h, data: layerPixels(locals[i], box) },
  });
}

/* ══════════════════════════════════════════════════════════
   可编辑文本层（默认隐藏）：字形为近似替身，不是原图字形
   ══════════════════════════════════════════════════════════ */

const warn = [];
const textLayers = [];
for (const [i, b] of spec.blocks.entries()) {
  if (!b.text || !boxes[i]) continue;
  const box = boxes[i];
  const size = b.fontSize || 24;
  const fontPS = b.font || 'MicrosoftYaHei-Bold';
  let alias = 'sans-serif';
  try { alias = engine.resolveFont(fontPS, warn).alias; } catch (e) { warn.push(`${b.id} 字体 ${fontPS} 解析失败：${e.message}`); }

  const tc = createCanvas(box.w, box.h);
  const ctx = tc.getContext('2d');
  ctx.font = `${size}px "${alias}"`;
  ctx.fillStyle = b.color || '#FFFFFF';
  ctx.textBaseline = 'alphabetic';
  const tx = (b.textAt ? b.textAt[0] : b.roi[0]) - box.x;
  const ty = (b.textAt ? b.textAt[1] : b.roi[1] + size) - box.y;
  ctx.fillText(String(b.text), tx, ty);

  const color = (() => {
    const h = (b.color || '#FFFFFF').replace('#', '');
    return { r: parseInt(h.slice(0, 2), 16), g: parseInt(h.slice(2, 4), 16), b: parseInt(h.slice(4, 6), 16) };
  })();

  textLayers.push({
    name: `${b.id || String(i + 1).padStart(2, '0')} ${b.name || '文字'} [可编辑文字·近似字体]`,
    left: box.x, top: box.y,
    text: {
      text: String(b.text).replace(/\r?\n/g, '\r') + '\r',
      transform: [1, 0, 0, 1, tx, ty],
      shapeType: 'point',
      pointBase: [0, 0],
      antiAlias: 'crisp',
      orientation: 'horizontal',
      style: {
        font: { name: fontPS, script: 3, type: 1, synthetic: 0 },
        fontSize: size, fauxBold: false, fauxItalic: false,
        autoLeading: true, leading: Math.round(size * 1.35),
        horizontalScale: 1, verticalScale: 1, tracking: 0,
        autoKerning: true, kerning: 0, baselineShift: 0,
        fontCaps: 0, fontBaseline: 0, underline: false, strikethrough: false,
        ligatures: true, dLigatures: false, baselineDirection: 2,
        tsume: 0, styleRunAlignment: 2, language: 0, noBreak: false,
        fillColor: color, strokeColor: { r: 0, g: 0, b: 0 },
        yUnderline: 1, hindiNumbers: false, kashida: 1,
      },
      paragraphStyle: {
        justification: b.align || 'left', firstLineIndent: 0, startIndent: 0, endIndent: 0,
        spaceBefore: 0, spaceAfter: 0, autoHyphenate: false,
        hyphenatedWordSize: 6, preHyphen: 2, postHyphen: 2, consecutiveHyphens: 8,
        zone: 36, wordSpacing: [0.8, 1, 1.33], letterSpacing: [0, 0, 0],
        glyphSpacing: [1, 1, 1], autoLeading: 1.75, leadingType: 1,
        hanging: false, burasagari: false, kinsokuOrder: 0, everyLineComposer: false,
      },
    },
    imageData: { width: box.w, height: box.h, data: tc.getContext('2d').getImageData(0, 0, box.w, box.h).data },
  });
}

/* ══════════════════════════════════════════════════════════
   组装 PSD：底 → 顶
   ══════════════════════════════════════════════════════════ */

const children = [
  { name: '① 背景 [补绘近似·关掉②可见]', left: 0, top: 0, imageData: { width: W, height: H, data: B } },
  { name: '② 元素·保真像素 [原图像素·默认显示]', opened: false, children: elementLayers },
];
if (textLayers.length) {
  children.push({ name: '③ 文字·可编辑替代 [近似字体·默认隐藏]', opened: false, hidden: true, children: textLayers });
}
if (spec.reference !== false) {
  children.push({ name: '⓪ 原图·像素基准 [对照用·默认隐藏]', hidden: true, left: 0, top: 0,
    imageData: { width: W, height: H, data: new Uint8ClampedArray(I) } });
}

const psdBuffer = agPsd.writePsdBuffer({
  width: W, height: H,
  imageData: { width: W, height: H, data: new Uint8ClampedArray(I) },
  children,
}, { generateThumbnail: false });

/* 内建回读：结构不对就不落盘（Codex 技能里最值得搬的一条工程纪律） */
const back = agPsd.readPsd(psdBuffer, { skipLayerImageData: true, skipCompositeImageData: true, skipThumbnail: true });
if (back.width !== W || back.height !== H) die(`回读尺寸不符：${back.width}×${back.height} ≠ ${W}×${H}`);
const flat = (ns) => ns.flatMap((n) => (n.children ? [n, ...flat(n.children)] : [n]));
const all = flat(back.children || []);
const nText = all.filter((n) => n.text).length;
if (nText !== textLayers.length) die(`回读文本层数不符：${nText} ≠ ${textLayers.length}`);
if (!all.some((n) => n.name.includes('背景'))) die('回读缺少背景层');

const outDir = val('--out') ? path.resolve(val('--out')) : ROOT;
fs.mkdirSync(outDir, { recursive: true });
const psdOut = spec.psdOut ? rel(spec.psdOut) : path.join(outDir, `${NAME}_分层可编辑.psd`);
fs.mkdirSync(path.dirname(psdOut), { recursive: true });
fs.writeFileSync(psdOut, psdBuffer);

console.log('');
console.log(`画布     ${W}×${H}`);
console.log(`图层     ${elementLayers.length} 块保真像素 + ${textLayers.length} 个可编辑文字 + 背景 + 原图基准`);
console.log(`回读校验 尺寸/图层树/文本层 全部通过`);
console.log(`PSD      ${psdOut}  (${(psdBuffer.length / 1024 / 1024).toFixed(2)} MB)`);
if (warn.length) for (const w of [...new Set(warn)]) console.log('  · ' + w);

/* ══════════════════════════════════════════════════════════
   端到端复验：从磁盘上的 PSD 读回图层、重新合成、与原图逐像素比
   ══════════════════════════════════════════════════════════ */

if (!has('--no-verify')) {
  agPsd.initializeCanvas(createCanvas, (w, h) => new ImageData(w, h));
  const disk = agPsd.readPsd(fs.readFileSync(psdOut), {
    skipLayerImageData: false, skipCompositeImageData: false, skipThumbnail: true, useImageData: true,
  });
  const acc = new Uint8ClampedArray(W * H * 4);

  function blend(L) {
    if (!L.imageData) return;
    const { width: w, height: h, data } = L.imageData;
    const lx = L.left || 0, ly = L.top || 0;
    for (let y = 0; y < h; y++) {
      const dy = y + ly;
      if (dy < 0 || dy >= H) continue;
      for (let x = 0; x < w; x++) {
        const dx = x + lx;
        if (dx < 0 || dx >= W) continue;
        const s = (y * w + x) * 4, d = (dy * W + dx) * 4;
        const a = data[s + 3] / 255;
        if (a <= 0) continue;
        const inv = 1 - a;
        acc[d] = data[s] * a + acc[d] * inv;
        acc[d + 1] = data[s + 1] * a + acc[d + 1] * inv;
        acc[d + 2] = data[s + 2] * a + acc[d + 2] * inv;
        acc[d + 3] = 255 * a + acc[d + 3] * inv;
      }
    }
  }
  function draw(ns, parentHidden = false) {
    for (const n of ns || []) {
      if (parentHidden || n.hidden) continue;
      if (n.children) draw(n.children, false);
      else blend(n);
    }
  }
  draw(disk.children);

  let opaque = 0, maxDiff = 0, sumDiff = 0, diffPx = 0;
  for (let p = 0; p < W * H; p++) {
    const d = p * 4;
    if (acc[d + 3] < 255) continue; // 没被任何层覆盖
    opaque++;
    let bad = false;
    for (let c = 0; c < 3; c++) {
      const v = Math.abs(acc[d + c] - I[d + c]);
      if (v > maxDiff) maxDiff = v;
      sumDiff += v;
      if (v > 0) bad = true;
    }
    if (bad) diffPx++;
  }
  const ok = opaque === W * H && maxDiff === 0 && diffPx === 0;
  console.log('');
  console.log(`逐像素复验  覆盖 ${opaque}/${W * H} · 最大通道差 ${maxDiff} · 不同像素 ${diffPx}`);
  console.log(`结论        ${ok ? '✅ 与原图逐像素 100% 一致' : '❌ 存在差异，请检查蒙版或背景模式'}`);
  if (!ok) process.exitCode = 2;
}
console.log('');
