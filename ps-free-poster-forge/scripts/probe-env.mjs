#!/usr/bin/env node
/**
 * probe-env.mjs — 开工前自检：中文字体 / Photoshop(可选) / 浏览器 / 即梦 CLI
 *
 * 用法:
 *   node probe-env.mjs
 *   node probe-env.mjs --json     只输出 JSON，便于程序处理
 *
 * 退出码: 0 = 有可用的中文字体，能出 PSD / 1 = 没有中文字体
 * 注意: Photoshop 不是必需项，纯 JS 路线不需要它
 */
import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import { spawnSync } from 'node:child_process';

const JSON_ONLY = process.argv.includes('--json');
const win = process.platform === 'win32';

/* ---------- Photoshop ---------- */

function findPhotoshop() {
  const env = process.env.PS_EXE;
  if (env && fs.existsSync(env)) return env;
  const out = [];
  if (win) {
    const parents = ['', 'Program Files', 'Program Files (x86)', 'Adobe', 'Program Files\\Adobe', 'Program Files (x86)\\Adobe'];
    for (let c = 65; c <= 90; c++) {
      const drive = String.fromCharCode(c) + ':\\';
      try {
        if (!fs.existsSync(drive)) continue;
      } catch {
        continue;
      }
      for (const p of parents) {
        const dir = p ? path.join(drive, p) : drive;
        let names;
        try {
          if (!fs.existsSync(dir)) continue;
          names = fs.readdirSync(dir);
        } catch {
          continue;
        }
        for (const n of names) {
          if (!/^Adobe Photoshop/i.test(n)) continue;
          const exe = path.join(dir, n, 'Photoshop.exe');
          if (fs.existsSync(exe)) out.push(exe);
        }
      }
    }
  } else if (process.platform === 'darwin') {
    try {
      for (const n of fs.readdirSync('/Applications')) {
        if (!/^Adobe Photoshop/i.test(n)) continue;
        const exe = path.join('/Applications', n, n + '.app', 'Contents', 'MacOS', n);
        if (fs.existsSync(exe)) out.push(exe);
      }
    } catch {
      /* ignore */
    }
  }
  out.sort((a, b) => {
    const va = (a.match(/Photoshop[^\d]*(\d{4})/) || [, 0])[1];
    const vb = (b.match(/Photoshop[^\d]*(\d{4})/) || [, 0])[1];
    return Number(vb) - Number(va);
  });
  return out[0] || null;
}

/* ---------- 浏览器（HTML 预览渲染用） ---------- */

function findBrowsers() {
  const cands = [];
  if (win) {
    const bases = [process.env.PROGRAMFILES, process.env['PROGRAMFILES(X86)'], process.env.LOCALAPPDATA && path.join(process.env.LOCALAPPDATA, 'Programs')];
    const rel = [
      ['Chrome', 'Google\\Chrome\\Application\\chrome.exe'],
      ['Edge', 'Microsoft\\Edge\\Application\\msedge.exe'],
      ['Chromium', 'Chromium\\Application\\chrome.exe'],
      ['Brave', 'BraveSoftware\\Brave-Browser\\Application\\brave.exe'],
    ];
    for (const b of bases.filter(Boolean)) {
      for (const [name, r] of rel) {
        const p = path.join(b, r);
        if (fs.existsSync(p)) cands.push({ name, path: p });
      }
    }
  } else if (process.platform === 'darwin') {
    for (const [name, r] of [
      ['Chrome', '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'],
      ['Edge', '/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge'],
      ['Chromium', '/Applications/Chromium.app/Contents/MacOS/Chromium'],
    ]) {
      if (fs.existsSync(r)) cands.push({ name, path: r });
    }
  } else {
    for (const bin of ['google-chrome', 'chromium', 'chromium-browser', 'microsoft-edge']) {
      const w = spawnSync('which', [bin], { encoding: 'utf8' });
      const p = (w.stdout || '').trim();
      if (p) cands.push({ name: bin, path: p });
    }
  }
  return cands;
}

/* ---------- 即梦 CLI ---------- */

function findDreamina() {
  const cands = [process.env.DREAMINA_BIN];
  const home = os.homedir();
  cands.push(path.join(home, '.workbuddy', 'bin', win ? 'dreamina.exe' : 'dreamina'));
  const whichCmd = win ? 'where' : 'which';
  const w = spawnSync(whichCmd, ['dreamina'], { encoding: 'utf8', timeout: 15000 });
  if (w.stdout) cands.push(w.stdout.split(/\r?\n/)[0].trim());

  for (const c of cands.filter(Boolean)) {
    if (!fs.existsSync(c)) continue;
    const v = spawnSync(c, ['--version'], { encoding: 'utf8', timeout: 20000 });
    let version = '';
    try {
      version = (JSON.parse(v.stdout || '{}').version || '').trim();
    } catch {
      version = (v.stdout || '').trim().slice(0, 40);
    }
    // 积分 > 0 才说明 CLI 已完成 OAuth 登录（CLI 登录态与浏览器登录互相独立）
    let credit = null;
    const cr = spawnSync(c, ['user_credit'], { encoding: 'utf8', timeout: 25000 });
    try {
      credit = Number(JSON.parse(cr.stdout || '{}').total_credit);
    } catch {
      credit = null;
    }
    return { bin: c, version, credit, loggedIn: !!credit && credit > 0 };
  }
  return null;
}

/* ---------- 中文字体 ---------- */

// 按「字体族」判断，而不是按字重文件名：
// Noto 等字体常以可变字体（NotoSerifSC-VF.ttf）安装，一个文件提供全部字重，
// 逐字重匹配文件名会全部误报为缺失。
const FONT_FAMILIES = [
  {
    label: '思源宋体 / Noto Serif SC',
    patterns: ['notoserifsc', 'notoserifcjk', 'sourcehanserif'],
    ps: ['SourceHanSerifSC-Bold', 'SourceHanSerifSC-SemiBold', 'SourceHanSerifSC-Medium', 'SourceHanSerifSC-Regular', 'SourceHanSerifSC-Light'],
  },
  {
    label: '思源黑体 / Noto Sans SC',
    patterns: ['notosanssc', 'notosanscjk', 'sourcehansanscn', 'sourcehansanssc'],
    ps: ['SourceHanSansCN-Bold', 'SourceHanSansCN-Regular', 'SourceHanSansCN-Medium', 'SourceHanSansCN-Light', 'NotoSansSC-Regular'],
  },
  {
    label: '小米 MiSans',
    patterns: ['misans'],
    ps: ['MiSans-Bold', 'MiSans-Semibold', 'MiSans-Medium', 'MiSans-Regular', 'MiSans-Light'],
  },
  {
    label: '鸿蒙 HarmonyOS Sans SC',
    patterns: ['harmonyos_sans_sc', 'harmonyossanssc'],
    ps: ['HarmonyOS_Sans_SC_Bold', 'HarmonyOS_Sans_SC_Medium', 'HarmonyOS_Sans_SC_Regular', 'HarmonyOS_Sans_SC_Light'],
  },
];

function checkFonts() {
  const dirs = win
    ? [path.join(process.env.WINDIR || 'C:\\Windows', 'Fonts'), path.join(os.homedir(), 'AppData', 'Local', 'Microsoft', 'Windows', 'Fonts')]
    : ['/Library/Fonts', '/System/Library/Fonts', path.join(os.homedir(), 'Library', 'Fonts')];
  const files = [];
  for (const d of dirs) {
    try {
      if (!fs.existsSync(d)) continue;
      for (const f of fs.readdirSync(d)) files.push(f.toLowerCase());
    } catch {
      /* ignore */
    }
  }
  const found = [];
  const missing = [];
  for (const fam of FONT_FAMILIES) {
    const hit = files.some((f) => fam.patterns.some((p) => f.includes(p)));
    (hit ? found : missing).push({ label: fam.label, ps: fam.ps });
  }
  return { found, missing };
}

/* ---------- 输出 ---------- */

const info = {
  platform: process.platform,
  node: process.version,
  photoshop: findPhotoshop(),
  browsers: findBrowsers(),
  jimeng: findDreamina(),
  fonts: checkFonts(),
};

if (JSON_ONLY) {
  console.log(JSON.stringify(info, null, 2));
} else {
  console.log('平台      : ' + info.platform + ' / Node ' + info.node);
  console.log('Photoshop : ' + (info.photoshop ? info.photoshop + '（可选，仅智能对象路线需要）' : '✗ 未装（不需要，纯 JS 路线照常出 PSD）'));
  console.log('浏览器    : ' + (info.browsers.length ? info.browsers.map((b) => b.name).join(', ') : '✗ 未找到（只影响 HTML 预览，不影响出 PSD）'));
  if (info.jimeng) {
    const j = info.jimeng;
    console.log('即梦 CLI   : ' + j.bin + ' (v' + (j.version || '?') + ')');
    console.log('            ' + (j.loggedIn ? '✓ 已登录，积分 ' + j.credit : '✗ 未登录或积分为 0 → 先跑 `dreamina login`，或改用内置生图工具'));
  } else {
    console.log('即梦 CLI   : ✗ 未安装（可用内置生图工具出图，不影响出 PSD）');
  }
  console.log('中文字体  : ' + (info.fonts.found.length ? info.fonts.found.map((f) => f.label).join(' / ') : '✗ 未发现常见中文字体'));
  for (const f of info.fonts.found) {
    console.log('            ' + f.label + ' → ' + f.ps.slice(0, 3).join(', ') + ' …');
  }
  if (info.fonts.missing.length) {
    console.log('            未装: ' + info.fonts.missing.map((f) => f.label).join(', ') + '（替代方案见 references/font-map.md）');
  }
  console.log('');
  console.log(info.fonts.found.length
    ? '结论: 可以出 PSD ✓（纯 JS 路线，不需要 Photoshop）'
    : '结论: 缺少中文字体，文字会渲染成方框 ✗（先装一款中文字体）');
}

process.exit(info.fonts.found.length ? 0 : 1);
