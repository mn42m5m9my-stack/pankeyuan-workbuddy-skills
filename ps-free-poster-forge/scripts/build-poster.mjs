#!/usr/bin/env node
/**
 * build-poster.mjs —— 一张内容，任意风格，任意尺寸
 *
 * 和 build-multisize.mjs 的区别：
 *   那个是「已经排好的版，拉伸到别的尺寸」；
 *   这个是「只有内容，按风格和目标尺寸现场构图」，横版走分栏、方图走对称、超宽走信息带。
 *
 * 用法：
 *   node build-poster.mjs --list-styles
 *   node build-poster.mjs --content brief.json --style tech
 *   node build-poster.mjs --content brief.json --style 国潮 --sizes 3:4,1:1,9:16
 *   node build-poster.mjs --content brief.json --styles tech,minimal,editorial --sizes 3:4
 *   node build-poster.mjs --content brief.json --style swiss --sizes all --out ./输出
 *   node build-poster.mjs --style cyberpunk --prompt
 */

import fs from 'node:fs';
import path from 'node:path';
import { createEngine, SKILL_ROOT } from './core.mjs';
import { designPoster } from './design.mjs';
import { findStyle, allStyles, styleTable } from './styles.mjs';

/* ══════════════════════════════════════════════════════════
   参数
   ══════════════════════════════════════════════════════════ */

const args = process.argv.slice(2);
const has = (f) => args.includes(f);
const val = (f) => {
  const i = args.indexOf(f);
  return i >= 0 ? args[i + 1] : null;
};

/* ---- 尺寸 ---- */

const SIZE_PRESETS = {
  '1:1': [1080, 1080],
  '4:5': [1080, 1350],
  '3:4': [1080, 1440],
  '9:16': [1080, 1920],
  '16:9': [1920, 1080],
  '4:3': [1440, 1080],
  '2:1': [2400, 1200],
  'a4': [2480, 3508],
  'a3': [3508, 4961],
  // 平台尺寸
  'xhs': [1080, 1440],      // 小红书
  'douyin': [1080, 1920],   // 抖音 / 视频号竖屏
  'taobao': [800, 800],     // 淘宝主图
  'detail': [750, 1000],    // 电商详情页
  'cover': [900, 383],      // 公众号首图
  'banner': [2400, 1200],   // 展板 / 横幅
};

/** --sizes all 展开成这一套 */
const ALL_SIZES = ['3:4', '1:1', '4:5', '9:16', '16:9', '2:1', 'a4'];

function parseSize(tok) {
  const t = String(tok).trim().toLowerCase();
  if (!t) return null;
  if (SIZE_PRESETS[t]) return { name: t, width: SIZE_PRESETS[t][0], height: SIZE_PRESETS[t][1] };
  const m = /^(\d+)\s*[x*×]\s*(\d+)$/.exec(t);
  if (m) return { name: `${m[1]}x${m[2]}`, width: +m[1], height: +m[2] };
  return null;
}

function resolveSizes() {
  const raw = val('--sizes');
  if (!raw) return [parseSize('3:4')];
  const list = String(raw).trim().toLowerCase() === 'all' ? ALL_SIZES : raw.split(',');
  const out = [];
  for (const tok of list) {
    const s = parseSize(tok);
    if (!s) {
      console.error(`看不懂的尺寸：${tok}（写 1080x1440 或 3:4 / 9:16 / a4 / xhs / banner）`);
      process.exit(2);
    }
    if (!out.some((o) => o.name === s.name)) out.push(s);
  }
  return out;
}

/* ══════════════════════════════════════════════════════════
   --check-fonts：体检本机字体
   ══════════════════════════════════════════════════════════ */

if (has('--check-fonts')) {
  const engine = createEngine({ depsDir: val('--deps') || undefined });
  const builtinDir = path.resolve(SKILL_ROOT, 'fonts');
  const isBuiltin = (f) => {
    try {
      return path.resolve(f).startsWith(builtinDir);
    } catch {
      return false;
    }
  };

  // 字体名 → 哪些风格在用它
  const usage = new Map();
  for (const s of allStyles()) {
    for (const f of Object.values(s.fonts || {})) {
      if (!f) continue;
      if (!usage.has(f)) usage.set(f, new Set());
      usage.get(f).add(s.name);
    }
  }

  const rows = [];
  for (const [font, styles] of [...usage.entries()].sort((a, b) => a[0].localeCompare(b[0], 'zh'))) {
    const w = [];
    const rec = engine.resolveFont(font, w);
    rows.push({
      font,
      ok: !rec.fallback,
      actual: rec.fallback ? path.basename(rec.file) : rec.psdName || font,
      builtin: isBuiltin(rec.file),
      styles: [...styles],
    });
  }

  const missing = rows.filter((r) => !r.ok);
  const cjk = (s) => [...s].reduce((n, ch) => n + (/[\u3000-\u9fff\uff00-\uff60]/.test(ch) ? 2 : 1), 0);
  const pad = (s, w) => s + ' '.repeat(Math.max(0, w - cjk(s)));
  const colW = Math.max(20, ...rows.map((r) => cjk(r.font))) + 2;

  console.log('');
  console.log(`风格用字 ${rows.length} 款：系统已装 ${rows.length - missing.length} 款，需兜底 ${missing.length} 款`);
  console.log('');
  for (const r of rows) {
    if (r.ok) {
      console.log(`  ✓ ${pad(r.font, colW)}${r.actual === r.font ? '' : '→ ' + r.actual}`);
    } else {
      const tag = r.builtin ? '内置子集' : '系统近似';
      console.log(`  ↓ ${pad(r.font, colW)}→ ${r.actual}（${tag}）`);
    }
  }
  if (missing.length) {
    console.log('');
    console.log('  标 ↓ 的字体本机没有，会改用右边的字体渲染像素。');
    console.log('  PSD 里仍然记原字体名，装好该字体后打开就是原样。');
    console.log('  想完全还原：把字体装进系统字体目录，或用 LPP_FONTS 指定字体文件夹。');
  }
  console.log('');
  process.exit(0);
}

/* ══════════════════════════════════════════════════════════
   --list-styles：风格速查
   ══════════════════════════════════════════════════════════ */

if (has('--list-styles')) {
  const rows = styleTable();
  console.log('');
  console.log(`共 ${rows.length} 种风格\n`);
  for (const r of rows) {
    console.log(`  ${r.id.padEnd(12)} ${r.name.padEnd(8, '　')} ${r.needsImage ? '[需主视觉]' : '          '}  ${r.desc}`);
    if (r.tags.length) console.log(`  ${''.padEnd(12)} ${r.tags.join(' / ')}`);
  }
  console.log('');
  console.log('用法：--style <id 或中文名>，例如 --style tech / --style 国潮 / --style 赛博');
  console.log('提示词：--style <id> --prompt');
  console.log('');
  process.exit(0);
}

/* ══════════════════════════════════════════════════════════
   --prompt：输出 AI 生图提示词
   ══════════════════════════════════════════════════════════ */

if (has('--prompt')) {
  const q = val('--style') || val('--styles') || 'tech';
  const s = findStyle(q);
  if (!s) {
    console.error(`没有这个风格：${q}。用 --list-styles 看全部。`);
    process.exit(2);
  }
  console.log(s.prompt || `（${s.name} 没有附提示词，用内置生图或自定义主视觉即可）`);
  process.exit(0);
}

/* ══════════════════════════════════════════════════════════
   内容
   ══════════════════════════════════════════════════════════ */

const contentPath = val('--content');
let content = {};

if (contentPath) {
  const p = path.resolve(contentPath);
  if (!fs.existsSync(p)) {
    console.error('找不到内容文件：' + p);
    process.exit(2);
  }
  try {
    content = JSON.parse(fs.readFileSync(p, 'utf8').replace(/^\uFEFF/, ''));
  } catch (e) {
    console.error('内容 JSON 解析失败：' + e.message);
    process.exit(2);
  }
}

// 命令行覆盖
if (val('--title')) content.title = val('--title');
if (val('--sub')) content.subtitle = val('--sub');
if (val('--kicker')) content.kicker = val('--kicker');
if (val('--date')) content.date = val('--date');
if (val('--place')) content.place = val('--place');
if (val('--brand')) content.brand = val('--brand');
if (val('--badge')) content.badge = val('--badge');
if (val('--bg')) content.bg = val('--bg');
if (val('--name')) content.name = val('--name');

if (!content.title) {
  console.error('缺内容。用 --content brief.json，或至少 --title "主标题"。');
  console.error('内容字段：kicker / title / subtitle / items / date / place / brand / cta / badge / bg');
  process.exit(2);
}

if (!content.name) content.name = String(content.title).replace(/\n/g, '').slice(0, 16) || 'poster';

/* ══════════════════════════════════════════════════════════
   风格
   ══════════════════════════════════════════════════════════ */

const styleArg = val('--styles') || val('--style');
if (!styleArg) {
  console.error('缺风格。用 --style tech，或 --list-styles 看全部。');
  process.exit(2);
}

const styles = [];
for (const q of String(styleArg).split(',').map((s) => s.trim()).filter(Boolean)) {
  const s = findStyle(q);
  if (!s) {
    console.error(`没有这个风格：${q}`);
    console.error('全部风格：' + allStyles().map((x) => `${x.id}(${x.name})`).join('  '));
    process.exit(2);
  }
  if (!styles.some((x) => x.id === s.id)) styles.push(s);
}

const sizes = resolveSizes();

/* ══════════════════════════════════════════════════════════
   输出目录
   ══════════════════════════════════════════════════════════ */

const ROOT = contentPath ? path.dirname(path.resolve(contentPath)) : process.cwd();
const OUT_DIR = val('--out')
  ? path.resolve(process.cwd(), val('--out'))
  : path.join(ROOT, 'output', String(content.name).replace(/[\\/:*?"<>|\s]/g, '_'));
fs.mkdirSync(OUT_DIR, { recursive: true });

const wantPng = !has('--no-png');
const wantSheet = !has('--no-sheet');
const dryRun = has('--dry-run');

const safeFile = (s) => String(s).replace(/[\\/:*?"<>|]/g, '-').replace(/\s+/g, '_');

/* ══════════════════════════════════════════════════════════
   越界自愈
   ══════════════════════════════════════════════════════════ */

function fitRatio(r, safe) {
  let worst = 1;
  for (const t of r.texts) {
    const ink = t.ink;
    if (!ink) continue;
    const w = ink.right - ink.left;
    if (ink.right > r.width - safe && w > 0) {
      const room = r.width - safe - ink.left;
      if (room > 0) worst = Math.max(worst, w / room);
    }
    if (ink.left < safe && w > 0) {
      const room = ink.right - safe;
      if (room > 0) worst = Math.max(worst, w / room);
    }
    const h = ink.bottom - ink.top;
    if (ink.bottom > r.height - Math.round(safe * 0.5) && h > 0) {
      const room = r.height - Math.round(safe * 0.5) - ink.top;
      if (room > 0) worst = Math.max(worst, h / room);
    }
  }
  return worst > 1 ? 1 / worst : 1;
}

/* ══════════════════════════════════════════════════════════
   主流程
   ══════════════════════════════════════════════════════════ */

const engine = dryRun ? null : createEngine({ depsDir: val('--deps') || undefined });

/* 采样主视觉平均亮度：风格是按纯色底设计的，换成深色照片后深色字会整片消失 */
let bgLuma = null;
if (engine && content.bg) {
  // 和 core 的 resolvePath 保持一致：spec 目录 → 工作目录 → 上一级
  const bp = String(content.bg);
  const cands = path.isAbsolute(bp)
    ? [bp]
    : [path.join(ROOT, bp), path.join(process.cwd(), bp), path.join(path.dirname(ROOT), bp)];
  const p = cands.find((c) => fs.existsSync(c));
  if (p) {
    try {
      const { createCanvas, loadImage } = engine.canvas;
      const img = await loadImage(p);
      const c = createCanvas(24, 24);
      const cc = c.getContext('2d');
      cc.drawImage(img, 0, 0, 24, 24);
      const d = cc.getImageData(0, 0, 24, 24).data;
      let sum = 0;
      for (let i = 0; i < d.length; i += 4) sum += (0.299 * d[i] + 0.587 * d[i + 1] + 0.114 * d[i + 2]) / 255;
      bgLuma = sum / (24 * 24);
    } catch {
      bgLuma = null;
    }
  }
}

const results = [];
const t0 = Date.now();

for (const style of styles) {
  const group = { style, items: [] };

  if (style.needsImage && !content.bg) {
    group.hint =
      `「${style.name}」最好配一张主视觉图。用 --bg 指定图片，或先按下面提示词出图：\n    ${style.prompt}`;
  }

  for (const size of sizes) {
    const tStart = Date.now();
    let adj = 1;
    let spec = designPoster({ content, style, width: size.width, height: size.height, bgLuma });
    let rounds = 1;

    let r = null;
    if (!dryRun) {
      r = await engine.render(spec, ROOT, { png: wantPng });
      const safe = Math.round(Math.min(size.width, size.height) * 0.022);
      for (let i = 0; i < 3; i++) {
        const need = fitRatio(r, safe);
        if (need > 0.99) break;
        adj *= need * 0.99;
        spec = designPoster({ content, style, width: size.width, height: size.height, scaleAdjust: adj, bgLuma });
        r = await engine.render(spec, ROOT, { png: wantPng });
        rounds++;
      }
    }

    const base = `${safeFile(content.name)}-${safeFile(style.id)}-${safeFile(size.name)}`;
    const psdOut = path.join(OUT_DIR, base + '.psd');
    let pngOut = null;

    if (!dryRun) {
      fs.writeFileSync(psdOut, r.psdBuffer);
      if (r.pngBuffer) {
        pngOut = path.join(OUT_DIR, base + '.png');
        fs.writeFileSync(pngOut, r.pngBuffer);
      }
    }

    group.items.push({
      size: size.name,
      width: size.width,
      height: size.height,
      psdOut,
      pngOut,
      pngBuffer: r?.pngBuffer || null,
      stats: r?.stats || null,
      warnings: r?.warnings || [],
      shape: spec._meta.shape,
      titleSize: spec._meta.titleSize,
      rounds,
      adj,
      ms: Date.now() - tStart,
    });
  }

  results.push(group);
}

/* ══════════════════════════════════════════════════════════
   联系表：每个风格一张多尺寸对比 + 多风格总览
   ══════════════════════════════════════════════════════════ */

async function makeSheet(items, file, opts = {}) {
  const usable = items.filter((i) => i.pngBuffer);
  if (usable.length < 1) return null;
  const { createCanvas, loadImage } = engine.canvas;
  const TH = opts.height || 520;
  const GAP = 34;
  const PAD = 46;
  const LABEL = 44;

  const tiles = [];
  for (const it of usable) {
    const img = await loadImage(Buffer.from(it.pngBuffer));
    const s = TH / img.height;
    tiles.push({ img, w: Math.round(img.width * s), h: TH, label: it.label || `${it.width} × ${it.height}` });
  }

  const totW = PAD * 2 + tiles.reduce((a, t) => a + t.w, 0) + GAP * (tiles.length - 1);
  const totH = PAD * 2 + TH + LABEL + (opts.title ? 46 : 0);

  const sheet = createCanvas(totW, totH);
  const sc = sheet.getContext('2d');
  sc.fillStyle = '#0d1117';
  sc.fillRect(0, 0, totW, totH);

  let top = PAD;
  if (opts.title) {
    sc.fillStyle = '#e6edf3';
    sc.font = `28px "${engine.sheetFont(700)}"`;
    sc.textAlign = 'left';
    sc.fillText(opts.title, PAD, PAD + 20);
    top = PAD + 46;
  }

  let x = PAD;
  for (const t of tiles) {
    sc.strokeStyle = 'rgba(255,255,255,0.14)';
    sc.lineWidth = 1;
    sc.strokeRect(x + 0.5, top + 0.5, t.w - 1, t.h - 1);
    sc.drawImage(t.img, x, top, t.w, t.h);
    sc.fillStyle = '#9aa5b1';
    sc.font = `21px "${engine.sheetFont(400)}"`;
    sc.textAlign = 'center';
    sc.fillText(t.label, x + t.w / 2, top + t.h + 32);
    x += t.w + GAP;
  }

  const out = path.join(OUT_DIR, file);
  fs.writeFileSync(out, await sheet.encode('png'));
  return out;
}

const sheets = [];
if (wantSheet && !dryRun) {
  for (const g of results) {
    if (g.items.filter((i) => i.pngBuffer).length < 2) continue;
    const p = await makeSheet(g.items, `${safeFile(content.name)}-${safeFile(g.style.id)}-多尺寸.png`, {
      title: `${g.style.name}  ${g.style.nameEn}`,
    });
    if (p) sheets.push(p);
  }

  if (results.length > 1) {
    // 多风格比稿总览：每个风格挑一张竖版
    const picks = [];
    for (const g of results) {
      const it = g.items.find((x) => x.pngBuffer && x.height >= x.width) || g.items.find((x) => x.pngBuffer);
      if (it) picks.push({ ...it, label: `${g.style.name}  ${it.width}×${it.height}` });
    }
    const p = await makeSheet(picks, `${safeFile(content.name)}-风格对比.png`, { height: 620, title: '风格比稿' });
    if (p) sheets.push(p);
  }
}

/* ══════════════════════════════════════════════════════════
   报告
   ══════════════════════════════════════════════════════════ */

if (dryRun) {
  console.log('');
  for (const g of results) {
    for (const it of g.items) {
      console.log(`  ${g.style.id} ${it.size}  ${it.width}×${it.height}  ${it.shape}  标题 ${it.titleSize}px`);
    }
  }
  console.log('');
  process.exit(0);
}

console.log('');
console.log(`内容  ${content.name}`);
console.log(`风格  ${styles.map((s) => `${s.name}(${s.id})`).join('  ')}`);
console.log(`尺寸  ${sizes.map((s) => `${s.name} ${s.width}×${s.height}`).join('  ')}`);
console.log(`输出  ${OUT_DIR}`);
console.log('');

for (const g of results) {
  if (g.hint) {
    console.log(`  ⚠ ${g.hint}`);
    console.log('');
  }
  console.log(`  ${g.style.name}  ${g.style.nameEn}`);
  for (const it of g.items) {
    const st = it.stats ? `图层 ${it.stats.layers}（文本 ${it.stats.textLayers}）` : '';
    console.log(
      `    ${it.size.padEnd(8)} ${String(it.width + '×' + it.height).padEnd(11)} ${it.shape.padEnd(10)}` +
        `标题 ${String(it.titleSize).padStart(4)}px  ${st}  ${(it.ms / 1000).toFixed(2)}s` +
        (it.rounds > 1 ? `  重排 ${it.rounds} 轮` : '')
    );
  }
  console.log('');
}

const allWarn = [...new Set(results.flatMap((g) => g.items.flatMap((i) => i.warnings)))];
if (allWarn.length) {
  console.log('提示：');
  for (const w of allWarn) console.log('  · ' + w);
  console.log('');
}

if (sheets.length) {
  console.log('联系表：');
  for (const s of sheets) console.log('  ' + s);
  console.log('');
}

console.log(`总耗时  ${((Date.now() - t0) / 1000).toFixed(1)}s`);
console.log('');
