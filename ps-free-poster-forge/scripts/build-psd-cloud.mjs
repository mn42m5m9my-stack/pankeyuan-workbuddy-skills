#!/usr/bin/env node
/**
 * build-psd-cloud.mjs —— 纯 Node 生成图层可编辑的 PSD（不依赖 Photoshop）
 *
 * 与 build-psd.mjs 的 spec.json 完全兼容，可直接互换：
 *   node build-psd.mjs        spec.json   # 旧版：调用本机 Photoshop
 *   node build-psd-cloud.mjs  spec.json   # 新版：纯 JS，无外部程序依赖
 *
 * 产出的每个文本层都是 PSD 原生文本对象（双击可改字、字体字号保留），
 * 同时带可用像素缓存，所以在 PS 里打开立刻就能看到画面。
 *
 * 用法：
 *   node build-psd-cloud.mjs <spec.json>
 *   node build-psd-cloud.mjs <spec.json> --no-png      # 只出 PSD
 *   node build-psd-cloud.mjs <spec.json> --out ./out   # 指定产物目录（文件名用 spec.name）
 *   node build-psd-cloud.mjs <spec.json> --deps <dir>  # 指定依赖缓存目录
 *
 * 一次要出多个尺寸，用 build-multisize.mjs。
 */

import fs from 'node:fs';
import path from 'node:path';
import { createEngine } from './core.mjs';

const args = process.argv.slice(2);
const flags = new Set(args.filter((a) => a.startsWith('--')));
const specPath = args.find((a) => !a.startsWith('--'));

if (!specPath) {
  console.error('用法: node build-psd-cloud.mjs <spec.json> [--no-png] [--out 目录] [--deps 目录]');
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
const depsDirArg = flags.has('--deps') ? args[args.indexOf('--deps') + 1] : null;
const engine = createEngine({ depsDir: depsDirArg || undefined });

const wantPng = !flags.has('--no-png') && spec.pngOut !== null;
const r = await engine.render(spec, ROOT, { png: wantPng });

const NAME = spec.name || 'poster';
const outDirArg = flags.has('--out') ? args[args.indexOf('--out') + 1] : null;

/**
 * 产物路径。默认按 spec 里的 psdOut / pngOut（相对 spec 目录）；
 * 给了 --out 就全部落到那个目录，文件名用 spec.name —— spec 放在 specs/ 子目录时用得上。
 */
const resolveOut = (declared, ext) => {
  if (outDirArg) return path.join(path.resolve(process.cwd(), outDirArg), `${NAME}.${ext}`);
  const p = declared || `${NAME}.${ext}`;
  return path.isAbsolute(p) ? p : path.join(ROOT, p);
};

const psdOut = resolveOut(typeof spec.psdOut === 'string' ? spec.psdOut : null, 'psd');
fs.mkdirSync(path.dirname(psdOut), { recursive: true });
fs.writeFileSync(psdOut, r.psdBuffer);

let pngOutPath = null;
if (r.pngBuffer) {
  pngOutPath = resolveOut(typeof spec.pngOut === 'string' ? spec.pngOut : null, 'png');
  fs.mkdirSync(path.dirname(pngOutPath), { recursive: true });
  fs.writeFileSync(pngOutPath, r.pngBuffer);
}

/* ══════════════════════════════════════════════════════════
   报告
   ══════════════════════════════════════════════════════════ */

const kb = (n) => (n / 1024).toFixed(0) + ' KB';
console.log('');
console.log('画布     ' + r.width + '×' + r.height + ' @ ' + r.dpi + 'dpi');
console.log('图层     ' + r.stats.layers + ' 层（其中可编辑文本 ' + r.stats.textLayers + ' 层）');
if (r.background) console.log('背景     ' + path.basename(r.background.file) + ' → 缩放 ' + r.background.scale.toFixed(2) + 'x');
console.log('PSD      ' + psdOut + '  (' + kb(r.psdBuffer.length) + ')');
if (pngOutPath) console.log('PNG      ' + pngOutPath);
if (r.warnings.length) {
  console.log('');
  console.log('提示：');
  for (const w of [...new Set(r.warnings)]) console.log('  · ' + w);
}
console.log('');
