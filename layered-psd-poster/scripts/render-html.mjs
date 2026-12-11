#!/usr/bin/env node
/**
 * render-html.mjs — 把 HTML 版式快速渲染成 PNG（纯预览用，不进 PS）
 *
 * 用途: 在动 Photoshop 之前先确认版式、留白、文字位置是否正确，迭代成本最低。
 *       最终交付仍应走 build-psd.mjs 产出「图层可编辑」的 PSD。
 *
 * 用法:
 *   node render-html.mjs <in.html> <out.png> [--w 1080] [--h 1440] [--scale 3]
 *
 * 依赖: 本机任一 Chromium 系浏览器（Chrome / Edge / Chromium / Brave），无需 npm 安装。
 * 退出码: 0 成功 / 1 失败
 */
import fs from 'node:fs';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { pathToFileURL } from 'node:url';

const win = process.platform === 'win32';
const argv = process.argv.slice(2);

const opt = (name, def) => {
  const i = argv.indexOf('--' + name);
  return i >= 0 && argv[i + 1] ? argv[i + 1] : def;
};
const positional = argv.filter((a, i) => !a.startsWith('--') && !(i > 0 && argv[i - 1].startsWith('--')));
const [inHtml, outPng] = positional;

if (!inHtml || !outPng) {
  console.error('用法: node render-html.mjs <in.html> <out.png> [--w 1080] [--h 1440] [--scale 3]');
  process.exit(1);
}

const W = Number(opt('w', 1080));
const H = Number(opt('h', 1440));
const SCALE = Number(opt('scale', 3));

const htmlPath = path.resolve(process.cwd(), inHtml);
const pngPath = path.resolve(process.cwd(), outPng);
if (!fs.existsSync(htmlPath)) {
  console.error('找不到 HTML: ' + htmlPath);
  process.exit(1);
}
fs.mkdirSync(path.dirname(pngPath), { recursive: true });

function findBrowsers() {
  const out = [];
  if (win) {
    const bases = [
      process.env.PROGRAMFILES,
      process.env['PROGRAMFILES(X86)'],
      process.env.LOCALAPPDATA && path.join(process.env.LOCALAPPDATA, 'Programs'),
    ].filter(Boolean);
    const rel = [
      ['Chrome', 'Google\\Chrome\\Application\\chrome.exe'],
      ['Edge', 'Microsoft\\Edge\\Application\\msedge.exe'],
      ['Chromium', 'Chromium\\Application\\chrome.exe'],
    ];
    for (const b of bases) {
      for (const [name, r] of rel) {
        const p = path.join(b, r);
        if (fs.existsSync(p)) out.push({ name, path: p });
      }
    }
  } else if (process.platform === 'darwin') {
    for (const [name, r] of [
      ['Chrome', '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'],
      ['Edge', '/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge'],
      ['Chromium', '/Applications/Chromium.app/Contents/MacOS/Chromium'],
    ]) {
      if (fs.existsSync(r)) out.push({ name, path: r });
    }
  } else {
    for (const bin of ['google-chrome', 'chromium', 'chromium-browser', 'microsoft-edge']) {
      const w = spawnSync('which', [bin], { encoding: 'utf8' });
      const p = (w.stdout || '').trim();
      if (p) out.push({ name: bin, path: p });
    }
  }
  return out;
}

const browsers = findBrowsers();
if (!browsers.length) {
  console.error('未找到 Chromium 系浏览器，无法渲染 HTML。可直接跳到最后一步用 Photoshop 出图。');
  process.exit(1);
}

const url = pathToFileURL(htmlPath).href;

for (const b of browsers) {
  const args = [
    '--headless=new',
    '--disable-gpu',
    '--hide-scrollbars',
    '--no-sandbox',
    '--force-device-scale-factor=' + SCALE,
    '--window-size=' + W + ',' + H,
    '--virtual-time-budget=10000',
    '--screenshot=' + pngPath,
    url,
  ];
  console.log('渲染中: ' + b.name + ' ×' + SCALE + ' → ' + W * SCALE + '×' + H * SCALE);
  const r = spawnSync(b.path, args, { encoding: 'utf8', timeout: 120000 });
  // 浏览器常把无害警告写到 stderr，只以产物为准
  if (fs.existsSync(pngPath)) {
    const kb = (fs.statSync(pngPath).size / 1024).toFixed(0);
    console.log('产物: ' + pngPath + '  (' + kb + ' KB)');
    console.log('OK');
    process.exit(0);
  }
  console.error(b.name + ' 渲染失败，尝试下一个… ' + ((r.stderr || '').trim().split('\n').pop() || '').slice(0, 200));
}

console.error('所有浏览器均渲染失败。');
process.exit(1);
