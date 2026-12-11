/**
 * core.mjs —— 海报渲染引擎（纯 JS，不依赖 Photoshop）
 *
 * 被两个 CLI 共用：
 *   scripts/build-psd-cloud.mjs   单尺寸
 *   scripts/build-multisize.mjs   一稿多尺寸
 *
 * 引擎本身无状态：每次 render(spec, dir) 返回独立的 PSD buffer / PNG buffer，
 * 可以安全地连续调用多次（多尺寸就是连跑 N 次）。
 */

import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

/**
 * 定位技能根目录。向上找含 SKILL.md 的那一层，最多上溯 4 级。
 *
 * 为什么不写死相对层级：技能要能发到平台，平台只允许「根目录/二级目录/文件」，
 * 历史上有过 scripts/lib/ 这种三级结构，被平台判为「目录层级超限」。
 * 靠找 SKILL.md 定位，目录怎么挪都不会挂。
 */
function findSkillRoot(from) {
  let d = from;
  for (let i = 0; i < 4; i++) {
    if (fs.existsSync(path.join(d, 'SKILL.md'))) return d;
    const up = path.dirname(d);
    if (up === d) break;
    d = up;
  }
  return path.dirname(from); // 兜底：scripts/ 的上一级
}

export const SKILL_ROOT = findSkillRoot(path.dirname(fileURLToPath(import.meta.url)));

/* ══════════════════════════════════════════════════════════
   依赖自举：ag-psd + @napi-rs/canvas
   ══════════════════════════════════════════════════════════ */

const DEPS = [
  { pkg: 'ag-psd', ver: '^33.0.0' },
  { pkg: '@napi-rs/canvas', ver: '^1.0.0' },
];

export function defaultDepsDir() {
  if (process.env.LPP_DEPS) return process.env.LPP_DEPS;
  const base =
    process.platform === 'win32'
      ? process.env.LOCALAPPDATA || path.join(os.homedir(), 'AppData', 'Local')
      : process.platform === 'darwin'
        ? path.join(os.homedir(), 'Library', 'Caches')
        : process.env.XDG_CACHE_HOME || path.join(os.homedir(), '.cache');
  return path.join(base, 'layered-psd-poster', 'deps');
}

function depVersion(dir, pkg) {
  try {
    return JSON.parse(fs.readFileSync(path.join(dir, 'node_modules', pkg, 'package.json'), 'utf8')).version;
  } catch {
    return null;
  }
}

/** 已装依赖是否可用：ag-psd 在位 + @napi-rs/canvas 主版本 ≥1（0.x 的原生绑定在部分平台会崩） */
function validInstall(dir) {
  const a = depVersion(dir, 'ag-psd');
  const c = depVersion(dir, '@napi-rs/canvas');
  if (!a || !c) return false;
  return parseInt(c.split('.')[0], 10) >= 1;
}

function wipe(dir) {
  const nm = path.join(dir, 'node_modules');
  try {
    fs.rmSync(nm, { recursive: true, force: true });
    return true;
  } catch {
    // Windows 上可能被占用：改名后重装
    try {
      fs.renameSync(nm, nm + '.bak-' + Date.now());
      return true;
    } catch {
      return false;
    }
  }
}

function depsHint(dir) {
  console.error('');
  console.error('  手动安装（任选一种）：');
  console.error('    1) cd "' + dir + '" && npm install ' + DEPS.map((d) => d.pkg + '@' + d.ver).join(' '));
  console.error('    2) 在任意一台已装好的机器上，把 node_modules 整个拷进上面这个目录');
  console.error('');
  console.error('  装好后用环境变量指向它，就能跳过自动安装：');
  console.error('    LPP_DEPS="' + dir + '" node scripts/build-poster.mjs ...');
  console.error('');
}

function failDeps(dir, why) {
  console.error('[deps] 依赖不可用：' + why);
  // 原因已经写清楚了就别再列一堆通用猜测，反而干扰判断
  const selfExplained = /npm|只读|写不进去|建不出来/.test(why);
  if (!selfExplained) {
    console.error('  常见原因：没有联网、代理拦截、磁盘空间不足。');
  }
  depsHint(dir);
  process.exit(3);
}

function ensureDeps(dir) {
  if (validInstall(dir)) return;
  console.log('[deps] 首次运行，安装依赖 ag-psd + @napi-rs/canvas');
  console.log('[deps] 位置 ' + dir + '（约 60MB，需联网，通常半分钟到一分半）');
  try {
    fs.mkdirSync(dir, { recursive: true });
  } catch (e) {
    failDeps(dir, '缓存目录建不出来（' + e.message + '）');
  }
  wipe(dir);
  try {
    fs.writeFileSync(
      path.join(dir, 'package.json'),
      JSON.stringify({ name: 'lpp-deps', private: true, dependencies: Object.fromEntries(DEPS.map((d) => [d.pkg, d.ver])) }, null, 2)
    );
  } catch (e) {
    failDeps(dir, '缓存目录写不进去（' + e.message + '），可以设 LPP_DEPS 换个位置');
  }
  const npm = process.platform === 'win32' ? 'npm.cmd' : 'npm';

  // 先探一下 npm 在不在。直接跑 install 的话，Windows 下 shell 找不到命令时
  // 只会返回退出码 1 和一句乱码，看不出是「没装 Node」还是「装失败了」。
  const probe = spawnSync(npm, ['--version'], {
    shell: process.platform === 'win32',
    timeout: 20000,
    encoding: 'utf8',
  });
  if (probe.error || probe.status !== 0) {
    failDeps(dir, '找不到 npm（这台机器可能没装 Node.js，或 PATH 里没有）');
  }

  const r = spawnSync(npm, ['install', '--no-audit', '--no-fund', '--loglevel=error', ...DEPS.map((d) => d.pkg + '@' + d.ver)], {
    cwd: dir,
    stdio: 'inherit',
    shell: process.platform === 'win32',
    timeout: 300000,
  });
  if (r.error) failDeps(dir, r.error.message);
  if (r.status !== 0) failDeps(dir, 'npm 退出码 ' + r.status);
  if (!validInstall(dir)) failDeps(dir, '装完了但校验不过，可能是原生模块与本机架构不匹配');
}

function loadDeps(dir) {
  const r = createRequire(path.join(dir, 'package.json'));
  const psd = r('ag-psd');
  const cv = r('@napi-rs/canvas');
  // 触发原生绑定，坏安装会在这里炸
  const probe = cv.createCanvas(4, 4);
  probe.getContext('2d').fillRect(0, 0, 1, 1);
  return { psd, cv };
}

/* ══════════════════════════════════════════════════════════
   纯函数工具
   ══════════════════════════════════════════════════════════ */

const hex = (s, fallback = { r: 255, g: 255, b: 255 }) => {
  if (typeof s !== 'string') return fallback;
  const m = /^#?([0-9a-f]{6})([0-9a-f]{2})?$/i.exec(s.trim());
  if (!m) return fallback;
  return {
    r: parseInt(m[1].slice(0, 2), 16),
    g: parseInt(m[1].slice(2, 4), 16),
    b: parseInt(m[1].slice(4, 6), 16),
  };
};
const css = (c) => `rgb(${c.r},${c.g},${c.b})`;

const WEIGHT_RANK = {
  thin: 100, th: 100, extralight: 200, ultralight: 200, ultlt: 150, light: 300, lt: 300,
  normal: 350, book: 350, regular: 400, roman: 400, plain: 400, medium: 500, md: 500,
  demibold: 600, semibold: 600, bold: 700, bd: 700, extrabold: 800, heavy: 800, hv: 800,
  black: 900, blk: 900, ultrablack: 950, extrablack: 950,
};

/** 可变字体族 → 静态等价族（PS 打开可变字体会把字重降级，必须换静态版） */
const VF_ALIAS = {
  notoserifsc: 'sourcehanserifsc',
  notosanssc: 'sourcehansanscn',
  notoserifcjk: 'sourcehanserifsc',
  notosanscjk: 'sourcehansanscn',
};

/**
 * Windows 字体文件名把字重粘在族名后面（msyhbd / msyhl / arialbd / Dengb），
 * 没有 `[-_ ]` 分隔符，splitWeight 切不开，会把它们登记成互不相关的字体族。
 * 结果：spec 里写 PostScript 名 `MicrosoftYaHei-Bold` 查不到，被误判「字体缺失」
 * 而用可变 Noto 兜底，像素形状跟 PSD 里记录的字体名对不上。
 * 这里按文件名把字重归并回同一族，让 resolveFont 的选字重逻辑真正生效。
 */
const FILE_WEIGHT = {
  msyhbd: ['msyh', 'Bold'], msyhl: ['msyh', 'Light'],
  arialbd: ['arial', 'Bold'], ariali: ['arial', 'Italic'], arialbi: ['arial', 'BoldItalic'],
  dengb: ['deng', 'Bold'], dengl: ['deng', 'Light'],
  simsunb: ['simsun', 'Bold'],
};

/** PostScript 族名 → 磁盘文件名族名（与 FILE_WEIGHT 归并后的键一致） */
const PS_ALIAS = {
  microsoftyahei: 'msyh',
  dengxian: 'deng',
  microsoftjhenghei: 'msjh',
};

const norm = (s) => String(s).replace(/[-_ ]/g, '').toLowerCase();

/** 中文字体名里的字重词。长词必须排在短词前面 */
const ZH_WEIGHT = [
  ['超粗', 900], ['特粗', 900], ['极粗', 900], ['超黑', 900], ['极黑', 900],
  ['粗黑', 800], ['大黑', 800], ['加粗', 700], ['粗体', 700],
  ['中黑', 500], ['中等', 500], ['准黑', 500],
  ['细黑', 300], ['细体', 300], ['轻', 300],
  ['超细', 200], ['极细', 200], ['纤', 200],
  ['粗', 700], ['细', 300],
];

const splitWeight = (psName) => {
  const m = /^(.+?)[-_ ]([A-Za-z]+)$/.exec(psName);
  if (m) return { fam: m[1], w: m[2] };
  return { fam: psName, w: '' };
};

/**
 * 字重名 → 500 制分值。
 * 精确表命中不了时按包含关系猜：Helvetica 系的 BdCn / BlkExO / ThCnO 这类复合名
 * 光靠精确匹配一律落 400，会把 Lt/Th 全渲染成 Bold。
 */
const weightRankOf = (w) => {
  const s = norm(w || '');
  if (!s) return 400;
  if (WEIGHT_RANK[s] != null) return WEIGHT_RANK[s];
  const long = [
    'ultrablack', 'extrablack', 'extralight', 'ultralight', 'extrabold',
    'semibold', 'demibold', 'regular', 'normal', 'roman', 'black',
    'blk', 'heavy', 'bold', 'light', 'book', 'medium', 'thin', 'ultlt',
  ];
  for (const k of long) if (s.includes(k)) return WEIGHT_RANK[k] ?? 400;
  for (const k of ['hv', 'bd', 'md', 'lt', 'th']) if (s.includes(k)) return WEIGHT_RANK[k] ?? 400;

  // 中文族名常把字重写进名字本身（方正超粗黑简体、造字工房力黑、思源黑体细体）。
  // 顺序有讲究：先长词后短词，否则「粗黑」会先被「粗」吃掉。
  for (const [k, v] of ZH_WEIGHT) if (s.includes(k)) return v;

  return 400;
};

/**
 * 字重缺口 → 描边加粗比例（相对字号）。
 *
 * 缺口 150 以内不值得动（700 和 800 肉眼差别本来就小），
 * 缺口越大补得越狠，但封在 3.4% 以内——再往上笔画就开始粘连，
 * 「重构」的横竖会糊成一块，比不加粗更糟。
 */
const emboldenOf = (gap) =>
  gap >= 150 ? Math.min(0.034, 0.014 + ((gap - 150) / 750) * 0.02) : 0;

/** 单行文本排版：返回每字 x 偏移与总宽（tracking 单位 1/1000 em，与 PS 一致） */
function layoutLine(ctx, text, size, tracking) {
  const chars = [...text];
  const em = (Number(tracking) || 0) / 1000;
  if (!em) {
    const w = ctx.measureText(text).width;
    return { chars, offsets: null, width: w, gap: 0 };
  }
  const gap = em * size;
  const offsets = [];
  let x = 0;
  for (const ch of chars) {
    offsets.push(x);
    x += ctx.measureText(ch).width + gap;
  }
  return { chars, offsets, width: Math.max(0, x - gap), gap };
}

/** 绘制一个文本层到 ctx，返回墨迹信息
 *
 *  embolden 是「字重不足时的描边加粗量」，单位是字号的比例（0.02 = 字号 2% 的线宽）。
 *  内置字体为控制包体积只带了少数几个字重（3MB 上传上限卡着），
 *  请求 900 而手上只有 700 时，靠这个补足视觉重量，而不是让标题塌成细体。
 */
function drawText(ctx, layer, fontAlias, embolden = 0) {
  const size = Number(layer.size) || 40;
  const color = hex(layer.color, { r: 255, g: 255, b: 255 });
  const lineHeight = Number(layer.lineHeight) || Math.round(size * 1.35);
  const align = layer.align || 'left';
  const lines = String(layer.text ?? '').split(/\r?\n/);

  ctx.save();
  ctx.font = `${size}px "${fontAlias}"`;
  ctx.textAlign = 'left';
  ctx.textBaseline = 'alphabetic';
  ctx.fillStyle = css(color);
  if (layer.opacity != null) ctx.globalAlpha = Math.max(0, Math.min(1, Number(layer.opacity) / 100));

  // 描边加粗：只在内置字体字重不够时启用（见 resolveFont 的 embolden 计算）。
  // 自己画描边而不用 Skia 的伪粗体，是因为伪粗体的加粗量不可控，
  // 而且 Windows / Linux 下的实现不一致——同一份 spec 在不同机器上会长得不一样。
  const bold = embolden > 0 && size * embolden >= 0.6;
  if (bold) {
    ctx.lineWidth = size * embolden;
    ctx.strokeStyle = css(color);
    ctx.lineJoin = 'round';
    ctx.miterLimit = 2;
  }
  const paint = (t, x, y) => {
    if (bold) ctx.strokeText(t, x, y);
    ctx.fillText(t, x, y);
  };

  // 文字辉光：霓虹、科技类风格的魂。像素里带光，PSD 里文本层仍可编辑
  if (layer.glow) {
    const g = layer.glow;
    const gb = Number(g.blur);
    ctx.shadowColor = g.color ? toFill(ctx, g.color) : css(color);
    ctx.shadowBlur = gb > 0 && gb < 3 ? size * gb : gb > 0 ? gb : size * 0.35;
    ctx.shadowOffsetX = 0;
    ctx.shadowOffsetY = 0;
  }

  // 逐行排版：每行独立按 align 对齐（与 PS 的段落对齐语义一致）
  const laid = lines.map((t) => layoutLine(ctx, t, size, layer.tracking));
  const anchorX = Number(layer.x) || 0;
  const baseY = Number(layer.y) || 0;

  laid.forEach((L, i) => {
    const yy = baseY + i * lineHeight;
    const lx = align === 'right' ? anchorX - L.width : align === 'center' ? anchorX - L.width / 2 : anchorX;
    if (!L.offsets) {
      paint(lines[i], lx, yy);
    } else {
      L.chars.forEach((ch, k) => paint(ch, lx + L.offsets[k], yy));
    }
  });
  ctx.restore();

  const maxW = Math.max(0, ...laid.map((l) => l.width));
  return { width: maxW, baseline: baseY, lines: lines.length, lineHeight };
}

/**
 * 扫描 alpha 求墨迹 bbox。
 * region 用于把扫描范围限制在脏矩形内——整幅 getImageData 在 A3（3508×4961）上单次就要 70MB，
 * 装饰层多的时候会把内存打爆。坐标为绝对坐标。
 */
function inkBox(ctx, w, h, region = null) {
  const x0 = region ? Math.max(0, Math.floor(region.x)) : 0;
  const y0 = region ? Math.max(0, Math.floor(region.y)) : 0;
  const x1 = region ? Math.min(w, Math.ceil(region.x + region.w)) : w;
  const y1 = region ? Math.min(h, Math.ceil(region.y + region.h)) : h;
  const rw = x1 - x0;
  const rh = y1 - y0;
  if (rw <= 0 || rh <= 0) return null;
  const d = ctx.getImageData(x0, y0, rw, rh).data;
  let minX = 1e9, minY = 1e9, maxX = -1, maxY = -1;
  for (let y = 0; y < rh; y++) {
    const row = y * rw * 4;
    for (let x = 0; x < rw; x++) {
      if (d[row + x * 4 + 3] > 6) {
        if (x < minX) minX = x;
        if (x > maxX) maxX = x;
        if (y < minY) minY = y;
        if (y > maxY) maxY = y;
      }
    }
  }
  if (maxX < 0) return null;
  return { left: minX + x0, top: minY + y0, right: maxX + x0, bottom: maxY + y0 };
}

/* ══════════════════════════════════════════════════════════
   装饰绘制：JSON 指令 → canvas
   风格能「像」，靠的就是这一层。装饰独立成 PSD 图层，设计师可关可调。
   ══════════════════════════════════════════════════════════ */

/** #rrggbb / #rrggbbaa / rgb() / rgba() → {r,g,b,a} */
function parseColor(s, fallback = { r: 255, g: 255, b: 255, a: 1 }) {
  if (typeof s !== 'string') return fallback;
  const t = s.trim();
  if (/^rgba?\(/i.test(t)) {
    const m = t.match(/[\d.]+/g);
    if (!m || m.length < 3) return fallback;
    return { r: +m[0], g: +m[1], b: +m[2], a: m[3] != null ? +m[3] : 1 };
  }
  const m = /^#?([0-9a-f]{6})([0-9a-f]{2})?$/i.exec(t);
  if (!m) return fallback;
  return {
    r: parseInt(m[1].slice(0, 2), 16),
    g: parseInt(m[1].slice(2, 4), 16),
    b: parseInt(m[1].slice(4, 6), 16),
    a: m[2] ? parseInt(m[2], 16) / 255 : 1,
  };
}

/** 填充规格 → fillStyle。支持纯色、线性渐变、径向渐变 */
function toFill(ctx, spec) {
  if (spec == null) return 'rgba(0,0,0,0)';
  if (typeof spec === 'string') {
    const c = parseColor(spec);
    return `rgba(${c.r},${c.g},${c.b},${c.a})`;
  }
  const stops = Array.isArray(spec.stops) ? spec.stops : [];
  const paint = (g) => {
    for (const s of stops) {
      const off = Array.isArray(s) ? s[0] : s.offset;
      const col = Array.isArray(s) ? s[1] : s.color;
      g.addColorStop(Math.max(0, Math.min(1, Number(off) || 0)), toFill(ctx, col));
    }
    return g;
  };
  if (spec.type === 'radial') {
    const cx = Number(spec.cx) || 0;
    const cy = Number(spec.cy) || 0;
    return paint(ctx.createRadialGradient(cx, cy, Number(spec.r0) || 0, cx, cy, Number(spec.r) || 200));
  }
  const [x0, y0] = Array.isArray(spec.from) ? spec.from : [0, 0];
  const [x1, y1] = Array.isArray(spec.to) ? spec.to : [0, 100];
  return paint(ctx.createLinearGradient(x0, y0, x1, y1));
}

/** 估算指令集的脏矩形，供 inkBox 限定扫描范围 */
function opsBounds(ops, W, H) {
  let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
  const add = (x0, y0, x1, y1) => {
    if (![x0, y0, x1, y1].every(Number.isFinite)) return;
    if (x0 < minX) minX = x0;
    if (y0 < minY) minY = y0;
    if (x1 > maxX) maxX = x1;
    if (y1 > maxY) maxY = y1;
  };
  for (const o of ops) {
    if (!o || typeof o !== 'object') continue;
    const pad = (Number(o.width) || 1) + 2;
    switch (o.op) {
      case 'rect':
        add(Number(o.x) || 0, Number(o.y) || 0, (Number(o.x) || 0) + (Number(o.w) || 0), (Number(o.y) || 0) + (Number(o.h) || 0));
        break;
      case 'line':
        add(Math.min(Number(o.x1) || 0, Number(o.x2) || 0) - pad, Math.min(Number(o.y1) || 0, Number(o.y2) || 0) - pad,
            Math.max(Number(o.x1) || 0, Number(o.x2) || 0) + pad, Math.max(Number(o.y1) || 0, Number(o.y2) || 0) + pad);
        break;
      case 'ellipse':
        add((Number(o.cx) || 0) - (Number(o.rx) || 0) - pad, (Number(o.cy) || 0) - (Number(o.ry) || 0) - pad,
            (Number(o.cx) || 0) + (Number(o.rx) || 0) + pad, (Number(o.cy) || 0) + (Number(o.ry) || 0) + pad);
        break;
      case 'arc':
        add((Number(o.cx) || 0) - (Number(o.r) || 0) - pad, (Number(o.cy) || 0) - (Number(o.r) || 0) - pad,
            (Number(o.cx) || 0) + (Number(o.r) || 0) + pad, (Number(o.cy) || 0) + (Number(o.r) || 0) + pad);
        break;
      case 'poly': {
        const pts = Array.isArray(o.pts) ? o.pts : [];
        for (const p of pts) add(p[0] - pad, p[1] - pad, p[0] + pad, p[1] + pad);
        break;
      }
      case 'grid':
      case 'dots':
      case 'noise':
      case 'halftone':
      case 'stripe': {
        const x = Number(o.x) || 0, y = Number(o.y) || 0;
        add(x, y, x + (Number(o.w) || W - x), y + (Number(o.h) || H - y));
        break;
      }
      default:
        add(0, 0, W, H);
    }
  }
  if (!Number.isFinite(minX)) return { x: 0, y: 0, w: W, h: H };
  const x = Math.max(0, Math.floor(minX));
  const y = Math.max(0, Math.floor(minY));
  return {
    x, y,
    w: Math.min(W, Math.ceil(maxX) + 1) - x,
    h: Math.min(H, Math.ceil(maxY) + 1) - y,
  };
}

/**
 * 执行绘图指令。
 * 原子操作只有 8 个，复杂的（半调、斜纹、印章）在 decor.mjs 里展开成这些原子。
 */
function drawOps(ctx, ops, env) {
  const { W, H, createCanvas } = env;
  const num = (v, d = 0) => (Number.isFinite(Number(v)) ? Number(v) : d);

  for (const o of ops) {
    if (!o || typeof o !== 'object') continue;
    const alpha = o.opacity != null ? Math.max(0, Math.min(1, num(o.opacity, 1))) : 1;
    if (alpha <= 0) continue;
    ctx.save();
    ctx.globalAlpha *= alpha;

    switch (o.op) {
      case 'rect': {
        const x = num(o.x), y = num(o.y), w = num(o.w), h = num(o.h);
        if (w <= 0 || h <= 0) break;
        const r = Math.max(0, Math.min(num(o.radius), Math.min(w, h) / 2));
        ctx.beginPath();
        if (r > 0.5) {
          ctx.moveTo(x + r, y);
          ctx.lineTo(x + w - r, y);
          ctx.quadraticCurveTo(x + w, y, x + w, y + r);
          ctx.lineTo(x + w, y + h - r);
          ctx.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
          ctx.lineTo(x + r, y + h);
          ctx.quadraticCurveTo(x, y + h, x, y + h - r);
          ctx.lineTo(x, y + r);
          ctx.quadraticCurveTo(x, y, x + r, y);
          ctx.closePath();
        } else {
          ctx.rect(x, y, w, h);
        }
        if (o.fill) {
          ctx.fillStyle = toFill(ctx, o.fill);
          ctx.fill();
        }
        if (o.stroke) {
          ctx.strokeStyle = toFill(ctx, o.stroke);
          ctx.lineWidth = Math.max(0.5, num(o.width, 1));
          ctx.stroke();
        }
        break;
      }

      case 'line': {
        ctx.beginPath();
        ctx.moveTo(num(o.x1), num(o.y1));
        ctx.lineTo(num(o.x2), num(o.y2));
        ctx.strokeStyle = toFill(ctx, o.color || o.fill);
        ctx.lineWidth = Math.max(0.5, num(o.width, 1));
        ctx.lineCap = o.cap || 'butt';
        if (o.dash) ctx.setLineDash(Array.isArray(o.dash) ? o.dash.map(Number) : [num(o.dash)]);
        ctx.stroke();
        break;
      }

      case 'ellipse': {
        ctx.beginPath();
        ctx.ellipse(num(o.cx), num(o.cy), Math.max(0.5, num(o.rx)), Math.max(0.5, num(o.ry)), num(o.rotate), 0, Math.PI * 2);
        if (o.fill) {
          ctx.fillStyle = toFill(ctx, o.fill);
          ctx.fill();
        }
        if (o.stroke) {
          ctx.strokeStyle = toFill(ctx, o.stroke);
          ctx.lineWidth = Math.max(0.5, num(o.width, 1));
          ctx.stroke();
        }
        break;
      }

      case 'poly': {
        const pts = Array.isArray(o.pts) ? o.pts.filter((p) => Array.isArray(p) && p.length >= 2) : [];
        if (pts.length < 2) break;
        ctx.beginPath();
        pts.forEach((p, i) => (i ? ctx.lineTo(num(p[0]), num(p[1])) : ctx.moveTo(num(p[0]), num(p[1]))));
        if (o.closed !== false) ctx.closePath();
        if (o.fill) {
          ctx.fillStyle = toFill(ctx, o.fill);
          ctx.fill();
        }
        if (o.stroke) {
          ctx.strokeStyle = toFill(ctx, o.stroke);
          ctx.lineWidth = Math.max(0.5, num(o.width, 1));
          ctx.stroke();
        }
        break;
      }

      case 'arc': {
        ctx.beginPath();
        ctx.arc(num(o.cx), num(o.cy), Math.max(0.5, num(o.r)), num(o.a0), num(o.a1), !!o.ccw);
        ctx.strokeStyle = toFill(ctx, o.color || o.fill);
        ctx.lineWidth = Math.max(0.5, num(o.width, 1));
        if (o.cap) ctx.lineCap = o.cap;
        if (o.dash) ctx.setLineDash(Array.isArray(o.dash) ? o.dash.map(Number) : [num(o.dash)]);
        ctx.stroke();
        break;
      }

      case 'grid': {
        const x = num(o.x), y = num(o.y);
        const w = num(o.w, W - x), h = num(o.h, H - y);
        const step = Math.max(2, num(o.step, 48));
        ctx.beginPath();
        for (let i = 0; i * step <= w + 0.5; i++) {
          const gx = Math.round(x + i * step) + 0.5;
          ctx.moveTo(gx, y);
          ctx.lineTo(gx, y + h);
        }
        for (let i = 0; i * step <= h + 0.5; i++) {
          const gy = Math.round(y + i * step) + 0.5;
          ctx.moveTo(x, gy);
          ctx.lineTo(x + w, gy);
        }
        ctx.strokeStyle = toFill(ctx, o.color || '#ffffff');
        ctx.lineWidth = Math.max(0.5, num(o.width, 1));
        if (o.dash) ctx.setLineDash(Array.isArray(o.dash) ? o.dash.map(Number) : [num(o.dash)]);
        ctx.stroke();
        break;
      }

      case 'dots': {
        const x = num(o.x), y = num(o.y);
        const w = num(o.w, W - x), h = num(o.h, H - y);
        const step = Math.max(2, num(o.step, 24));
        const r = Math.max(0.4, num(o.r, 1.4));
        ctx.beginPath();
        for (let i = 0; i * step <= w + 0.5; i++) {
          for (let j = 0; j * step <= h + 0.5; j++) {
            const cx = x + i * step, cy = y + j * step;
            ctx.moveTo(cx + r, cy);
            ctx.arc(cx, cy, r, 0, Math.PI * 2);
          }
        }
        ctx.fillStyle = toFill(ctx, o.color || '#ffffff');
        ctx.fill();
        break;
      }

      case 'halftone': {
        const x = num(o.x), y = num(o.y);
        const w = num(o.w, W - x), h = num(o.h, H - y);
        const step = Math.max(3, num(o.step, 18));
        const r0 = Math.max(0, num(o.r0, 0.5));
        const r1 = Math.max(0, num(o.r1, step * 0.48));
        const dir = o.dir === 'y' ? 'y' : 'x';
        ctx.beginPath();
        for (let i = 0; i * step <= w + 0.5; i++) {
          for (let j = 0; j * step <= h + 0.5; j++) {
            const t = dir === 'x' ? (w ? (i * step) / w : 0) : (h ? (j * step) / h : 0);
            const r = r0 + (r1 - r0) * t;
            if (r < 0.35) continue;
            const cx = x + i * step;
            const cy = y + j * step;
            ctx.moveTo(cx + r, cy);
            ctx.arc(cx, cy, r, 0, Math.PI * 2);
          }
        }
        ctx.fillStyle = toFill(ctx, o.color || '#ffffff');
        ctx.fill();
        break;
      }

      case 'stripe': {
        const x = num(o.x), y = num(o.y);
        const w = num(o.w, W - x), h = num(o.h, H - y);
        if (w <= 0 || h <= 0) break;
        const gap = Math.max(3, num(o.gap, 24));
        const rad = (num(o.angle, 45) * Math.PI) / 180;
        const diag = Math.hypot(w, h);
        const cx = x + w / 2;
        const cy = y + h / 2;
        const dx = Math.cos(rad);
        const dy = Math.sin(rad);
        const n = Math.ceil(diag / gap / 2);
        ctx.beginPath();
        ctx.rect(x, y, w, h);
        ctx.clip();
        ctx.beginPath();
        for (let i = -n; i <= n; i++) {
          const ox = cx - dy * i * gap;
          const oy = cy + dx * i * gap;
          ctx.moveTo(ox - dx * diag, oy - dy * diag);
          ctx.lineTo(ox + dx * diag, oy + dy * diag);
        }
        ctx.strokeStyle = toFill(ctx, o.color || '#ffffff');
        ctx.lineWidth = Math.max(0.5, num(o.width, 1));
        ctx.stroke();
        break;
      }

      case 'noise': {
        const x = num(o.x), y = num(o.y);
        const w = num(o.w, W - x), h = num(o.h, H - y);
        if (w <= 0 || h <= 0) break;
        // 颗粒强度必须走 o.alpha：漏掉这一行会让噪点按全强度画，整张图像电视雪花
        const a = Math.max(0, Math.min(1, num(o.alpha, 0.08)));
        if (a <= 0) break;
        const px = Math.max(1, Math.round(num(o.px, 1)));
        const cw = Math.max(1, Math.round(w / px));
        const chh = Math.max(1, Math.round(h / px));
        const nc = createCanvas(cw, chh);
        const nctx = nc.getContext('2d');
        const img = nctx.createImageData(cw, chh);
        const d = img.data;
        const c = parseColor(o.color || '#ffffff');
        let seed = (num(o.seed, 20261027) >>> 0) || 1;
        const rnd = () => ((seed = (seed * 1664525 + 1013904223) >>> 0) / 4294967296);
        const p = Math.max(0, Math.min(1, num(o.density, 0.35)));
        for (let i = 0; i < cw * chh; i++) {
          if (rnd() > p) continue;
          d[i * 4] = c.r;
          d[i * 4 + 1] = c.g;
          d[i * 4 + 2] = c.b;
          d[i * 4 + 3] = Math.round(255 * (0.25 + rnd() * 0.75));
        }
        nctx.putImageData(img, 0, 0);
        ctx.globalAlpha *= a;
        ctx.imageSmoothingEnabled = false;
        ctx.drawImage(nc, x, y, w, h);
        ctx.imageSmoothingEnabled = true;
        break;
      }

      default:
        break;
    }
    ctx.restore();
  }
}

/* ══════════════════════════════════════════════════════════
   引擎
   ══════════════════════════════════════════════════════════ */

/**
 * 创建引擎。依赖只装一次、字体只扫一次，之后可反复 render。
 * @param {{ depsDir?: string, hereDir?: string, quiet?: boolean }} opts
 */
export function createEngine(opts = {}) {
  const DEPS_DIR = opts.depsDir || defaultDepsDir();
  const HERE = opts.hereDir || SKILL_ROOT;

  ensureDeps(DEPS_DIR);
  let deps;
  try {
    deps = loadDeps(DEPS_DIR);
  } catch (e) {
    console.log('[deps] 依赖不可用（' + String(e.message).split('\n')[0] + '），强制重建…');
    wipe(DEPS_DIR);
    ensureDeps(DEPS_DIR);
    deps = loadDeps(DEPS_DIR);
  }

  const agPsd = deps.psd;
  const { createCanvas, GlobalFonts, loadImage } = deps.cv;

  /* ---- 字体索引（扫一次，全局复用） ---- */

  /**
   * 字体目录，按优先级从高到低：用户自定义 → 系统 → 内置。
   *
   * 内置那层是「换台机器也能用」的最后保障。平台多半跑在 Linux 容器里，
   * 基础镜像往往一个中文字体都没有，这时所有中文会渲染成豆腐块或空白，
   * 而且**不报错**——静默出废图比报错难查得多。
   * 内置的是 Noto Sans SC / Noto Serif SC 的 GB2312 子集（SIL OFL，可再分发）。
   * 系统字体齐全时根本不会用到它们。
   */
  const builtinDir = path.join(SKILL_ROOT, 'fonts');

  const envFontDirs = String(process.env.LPP_FONTS || '')
    .split(path.delimiter)
    .map((s) => s.trim())
    .filter(Boolean);

  const systemFontDirs =
    process.platform === 'win32'
      ? [
          path.join(process.env.WINDIR || 'C:\\Windows', 'Fonts'),
          path.join(process.env.LOCALAPPDATA || '', 'Microsoft', 'Windows', 'Fonts'),
        ]
      : process.platform === 'darwin'
        ? [
            '/System/Library/Fonts',
            '/System/Library/Fonts/Supplemental',
            '/Library/Fonts',
            path.join(os.homedir(), 'Library', 'Fonts'),
          ]
        : [
            '/usr/share/fonts',
            '/usr/local/share/fonts',
            path.join(os.homedir(), '.fonts'),
            path.join(os.homedir(), '.local', 'share', 'fonts'),
          ];

  // LPP_SYSFONTS=0 关掉系统字体，只用包内置字体。
  // 两个用途：验证「一台机器一个中文字体都没有」时的表现；以及让同一份文案
  // 在任何机器上渲染出逐像素相同的结果（客户机器字体不同会导致换行位置漂移）。
  const useSystemFonts = process.env.LPP_SYSFONTS !== '0';

  const FONT_DIRS = [
    ...(useSystemFonts ? envFontDirs.map((dir) => ({ dir, builtin: false })) : []),
    ...(useSystemFonts ? systemFontDirs.map((dir) => ({ dir, builtin: false })) : []),
    { dir: builtinDir, builtin: true },
  ];

  const scannedDirs = new Set();

  const FONT_EXT = /\.(otf|ttf|ttc|woff2?)$/i;

  const fontIndex = new Map(); // normFamily -> [{family, weightName, rank, variable, file, base, builtin}]

  function scanDir(dir, builtin, depth = 0) {
    const key = path.resolve(dir);
    if (scannedDirs.has(key)) return;
    scannedDirs.add(key);
    let entries = [];
    try {
      if (!fs.existsSync(dir)) return;
      entries = fs.readdirSync(dir, { withFileTypes: true });
    } catch {
      return;
    }
    for (const ent of entries) {
      const full = path.join(dir, ent.name);
      if (ent.isDirectory()) {
        // Linux 的字体都在 /usr/share/fonts/truetype/noto 这类子目录里，最多再往下两层
        if (depth < 2) scanDir(full, builtin, depth + 1);
        continue;
      }
      if (!FONT_EXT.test(ent.name)) continue;
      const base = ent.name.replace(FONT_EXT, '');
      const parsed = splitWeight(base);
      const fw = FILE_WEIGHT[norm(base)];
      const fam = fw ? fw[0] : parsed.fam;
      const w = fw ? fw[1] : parsed.w;
      const k = norm(fam);
      if (!fontIndex.has(k)) fontIndex.set(k, []);
      const isVF = /[-_]VF$/i.test(base) || /variation/i.test(base);
      fontIndex.get(k).push({
        family: fam,
        weightName: w || 'Regular',
        rank: isVF ? 400 : WEIGHT_RANK[norm(w)] ?? 400,
        variable: isVF,
        file: full,
        base,
        builtin,
      });
    }
  }

  for (const { dir, builtin } of FONT_DIRS) scanDir(dir, builtin);

  const registered = new Map(); // PS 名 → { alias, file, psdName, fallback? }
  const fallbackCache = new Map(); // 'regular' | 'bold' → { alias, file, builtin }

  /**
   * 缺字体时的中文兜底。两轮查找：先系统字体，再退回内置。
   *
   * 系统优先是因为它通常是完整字库（两三万字），生僻字、异体字都排得出来；
   * 内置那份只收了 GB2312 加对应繁体（约 9800 字），是「这台机器一个中文字体都没有」时的
   * 最后一层保险——宁可字少也不能整张图变成豆腐块。
   *
   * @param {number} wantRank 期望字重（100–900）。标题要粗、正文要细，
   *   不分字重的话整张海报会一个粗细，风格就垮了。
   * @param {boolean} wantsSerif 原本用的是衬线体吗。杂志、电影感、黑金这些风格
   *   靠宋体的横细竖粗撑气质，兜底成黑体会明显掉档次。
   */
  function fallbackFont(wantRank = 400, wantsSerif = false) {
    const bucket = (wantRank >= 600 ? 'bold' : 'regular') + (wantsSerif ? '-serif' : '');
    const hit = fallbackCache.get(bucket);
    if (hit) return hit;

    const sansKeys = [
      'notosanssc', 'notosanscjk', 'sourcehansanscn', 'sourcehansanssc',
      'microsoftyahei', 'msyh', 'simhei', 'pingfangsc', 'hiraginosansgb', 'dengxian',
    ];
    const serifKeys = [
      'notoserifsc', 'notoserifcjk', 'sourcehanserifsc', 'sourcehanserifcn',
      'songti', 'simsun', 'stsong', 'fangsong', 'kaiti', 'song',
    ];
    const prefer = wantsSerif ? [...serifKeys, ...sansKeys] : [...sansKeys, ...serifKeys];

    const pickNearest = (pool) => {
      let best = pool[0];
      let bestDiff = Infinity;
      for (const p of pool) {
        // 可变字体无法可靠指定字重，只在别无选择时用
        const d = Math.abs(p.rank - wantRank) + (p.variable ? 300 : 0);
        if (d < bestDiff) {
          best = p;
          bestDiff = d;
        }
      }
      return best;
    };

    for (const onlyBuiltin of [false, true]) {
      for (const key of prefer) {
        const all = fontIndex.get(key);
        if (!all || !all.length) continue;
        const pool = all.filter((p) => !!p.builtin === onlyBuiltin);
        if (!pool.length) continue;
        const best = pickNearest(pool);
        const alias = 'LPP_FB_' + bucket;
        try {
          GlobalFonts.registerFromPath(best.file, alias);
          const rec = { alias, file: best.file, builtin: !!best.builtin, rank: best.rank };
          fallbackCache.set(bucket, rec);
          return rec;
        } catch {
          continue;
        }
      }
    }

    const rec = { alias: 'sans-serif', file: '(系统默认字体)', rank: 400 };
    fallbackCache.set(bucket, rec);
    return rec;
  }

  function resolveFont(psName, warnings) {
    if (registered.has(psName)) return registered.get(psName);

    const { fam, w } = splitWeight(psName);
    // 没有独立字重后缀时，字重信息往往写在中文族名里（方正超粗黑简体）
    const wantRank = w ? weightRankOf(w) : weightRankOf(fam);

    // 候选族名：原名 → 可变字体别名
    const famKeys = [norm(fam)];
    const alias = VF_ALIAS[norm(fam)];
    if (alias) famKeys.push(alias);
    const psAlias = PS_ALIAS[norm(fam)];
    if (psAlias) famKeys.push(psAlias);
    // 思源黑体 CN/SC 互通
    for (const k of [...famKeys]) {
      if (k.endsWith('cn')) famKeys.push(k.slice(0, -2) + 'sc');
      if (k.endsWith('sc')) famKeys.push(k.slice(0, -2) + 'cn');
    }

    let pool = null;
    let vfFallback = null;
    for (const k of famKeys) {
      if (!fontIndex.has(k)) continue;
      const all = fontIndex.get(k);
      const statics = all.filter((p) => !p.variable);
      // 系统里的静态版优先。内置那份是子集（约 9800 字），生僻字可能没有，
      // 只有系统里找不到静态版时才轮到它——不能因为「有内置」就把生僻字吃掉。
      const sysStatics = statics.filter((p) => !p.builtin);
      if (sysStatics.length) {
        pool = sysStatics;
        break;
      }
      if (statics.length) {
        pool = statics;
        break;
      }
      if (!vfFallback) vfFallback = all;
    }
    if (!pool && vfFallback) {
      pool = vfFallback;
      warnings.push(`字体 ${psName} 只有可变字体文件，字重可能无法精确还原`);
    }
    if (!pool) {
      // 缺字体：用一款能排中文的兜底字体渲染像素，PSD 里仍记录用户写的字体名
      // 名字里带 Serif / 宋 / 明 / 楷 的，兜底也走宋体，否则杂志、电影感这类风格会掉气质
      const wantsSerif = /serif|song|sung|ming|kai|fangsong|宋|明朝|明體|楷|仿/i.test(psName);
      const fb = fallbackFont(wantRank, wantsSerif);
      const src = fb.builtin ? '内置子集字体' : '系统中文字体';
      const emb = emboldenOf(wantRank - (fb.rank ?? 400));
      warnings.push(
        `字体缺失：${psName} → 用${src} ${path.basename(fb.file)} 渲染像素` +
        (emb > 0 ? '（叠描边加粗）' : '') +
        '；PSD 里仍记原名，打开需自备该字体'
      );
      const rec = { alias: fb.alias, file: fb.file, psdName: psName, fallback: true, embolden: emb };
      registered.set(psName, rec);
      return rec;
    }

    // 选字重：同名变体优先。靠 rank 猜不可靠——一个族里 BdCn / BdEx / BdIt / BdOu 都是 700，
    // 猜出来的往往是压缩体或斜体。
    let best = pool[0];
    let bestDiff = 0;
    const exact = w ? pool.find((p) => norm(p.weightName) === norm(w)) : null;
    if (exact) {
      best = exact;
    } else {
      bestDiff = Infinity;
      for (const p of pool) {
        const d = Math.abs(p.rank - wantRank);
        if (d < bestDiff || (d === bestDiff && p.rank > best.rank && wantRank >= 600)) {
          best = p;
          bestDiff = d;
        }
      }
    }

    // PSD 里应写的字体名：与实选文件族不一致时改写（典型：可变字体族 → 静态等价族）
    let psdName = psName;
    // 通过 PS_ALIAS 命中的是「同一个字体的磁盘文件名」，不是换了一款字体，
    // 不能改写成 msyh-Bold 这种 PS 不认识的名字——原名才是合法的 PostScript 名。
    const viaFileAlias = psAlias && norm(psAlias) === norm(best.family);
    if (!viaFileAlias && norm(best.family) !== norm(fam)) {
      psdName = best.family + '-' + best.weightName;
      warnings.push(`字体名改写：${psName} → ${psdName}（PS 打开可变字体会降级字重，改用同设计静态版）`);
    }

    // 字重不足以满足请求时（典型：内置字体只有 Regular/Bold，而风格点的是 Heavy/超粗黑），
    // 用描边补足重量。自己画描边而不用 Skia 的伪粗体，是因为伪粗体的加粗量不可控，
    // Windows / Linux 下实现还不一致——同一份 spec 换台机器长得不一样，设计交付就没法用。
    const emb = emboldenOf(wantRank - (best.rank ?? 400));

    const aliasName = 'LPP_' + registered.size;
    try {
      GlobalFonts.registerFromPath(best.file, aliasName);
    } catch (e) {
      warnings.push(`字体注册失败 ${best.file}: ${e.message}`);
    }
    const rec = {
      alias: aliasName, file: best.file, psdName,
      weightName: best.weightName, rank: best.rank,
      embolden: emb,
    };
    if (bestDiff > 0) {
      warnings.push(
        emb > 0
          ? `字重不足：${psName} 只有 ${best.weightName}，按描边加粗 ${(emb * 100).toFixed(1)}% 补足`
          : `字重替代：${psName} → ${path.basename(best.file)}`
      );
    }
    registered.set(psName, rec);
    return rec;
  }

  /* ---- 单次渲染 ---- */

  /**
   * 渲染一张海报。
   * @param {object} spec  spec 对象
   * @param {string} rootDir  spec 所在目录（相对路径以此为基准）
   * @param {{ png?: boolean }} [renderOpts]
   * @returns {Promise<object>}
   */
  async function render(spec, rootDir, renderOpts = {}) {
    const W = Math.round(Number(spec.width) || 1080);
    const H = Math.round(Number(spec.height) || 1440);
    const DPI = Number(spec.dpi) || 300;
    const layers = Array.isArray(spec.layers) ? spec.layers : [];

    const warnings = [];
    if (!layers.length) warnings.push('layers 为空，只会输出背景');

    const resolvePath = (p) => {
      if (path.isAbsolute(p)) return p;
      // 依次试：spec 所在目录 → 当前工作目录 → spec 目录的上一级。
      // 项目常把 spec 放 specs/、素材放 assets/、成品放 output/，光按 spec 目录解析会找不到图。
      const cands = [
        path.join(rootDir, p),
        path.join(process.cwd(), p),
        path.join(path.dirname(rootDir), p),
      ];
      for (const c of cands) if (fs.existsSync(c)) return c;
      return cands[0];
    };

    // spec 自带的额外字体目录
    if (Array.isArray(spec.fontDirs)) {
      for (const d of spec.fontDirs) scanDir(resolvePath(d));
    }

    const preview = createCanvas(W, H);
    const pctx = preview.getContext('2d');

    /* 底色：纯色或渐变。海报的底不一定是图，纯色底也得是 PSD 里独立一层 */
    let baseLayerData = null;
    if (spec.bgColor) {
      pctx.fillStyle = toFill(pctx, spec.bgColor);
      pctx.fillRect(0, 0, W, H);
      const bd = pctx.getImageData(0, 0, W, H).data;
      baseLayerData = { width: W, height: H, data: new Uint8Array(bd) };
    }

    /* 背景 */
    let bg = null;
    if (spec.bg) {
      const p = resolvePath(spec.bg);
      if (!fs.existsSync(p)) {
        warnings.push('背景图不存在：' + p);
      } else {
        const img = await loadImage(p);
        const fit = spec.bgFit || 'width';
        let scale;
        if (fit === 'cover' || fit === 'contain') {
          scale = fit === 'cover' ? Math.max(W / img.width, H / img.height) : Math.min(W / img.width, H / img.height);
        } else {
          scale = W / img.width; // 默认：按宽度铺满（与 PS 版一致）
        }
        const dw = img.width * scale;
        const dh = img.height * scale;
        const ox = Number(spec.bgOffsetX) || 0;
        const oy = fit === 'width' ? Number(spec.bgOffsetY) || 0 : (H - dh) / 2 + (Number(spec.bgOffsetY) || 0);
        pctx.drawImage(img, ox, oy, dw, dh);
        bg = { img, dw, dh, ox, oy, scale, file: p };
      }
    }

    /* 文字底衬：渐变遮罩，保证文字在复杂背景上读得出来。
       单独成层（BG_遮罩），不烘进背景——设计师拿到 PSD 可以直接关掉或降透明度。 */
    let scrimLayerData = null;
    if (spec.scrim) {
      const s = typeof spec.scrim === 'object' ? spec.scrim : {};
      const c = hex(s.color, { r: 0, g: 0, b: 0 });
      const sc = createCanvas(W, H);
      const sctx = sc.getContext('2d');

      const overall = Math.max(0, Math.min(1, Number(s.overall) || 0));
      if (overall > 0) {
        sctx.fillStyle = `rgba(${c.r},${c.g},${c.b},${overall})`;
        sctx.fillRect(0, 0, W, H);
      }

      const band = (fromTop) => {
        const alpha = Number(fromTop ? s.top ?? 0.45 : s.bottom ?? 0.6) || 0;
        if (alpha <= 0) return;
        const ratio = Number(fromTop ? s.topH ?? 0.32 : s.bottomH ?? 0.5);
        const hh = Math.max(1, Math.round(H * Math.max(0.02, Math.min(1, ratio))));
        const g = sctx.createLinearGradient(0, fromTop ? 0 : H, 0, fromTop ? hh : H - hh);
        g.addColorStop(0, `rgba(${c.r},${c.g},${c.b},${Math.min(1, alpha)})`);
        g.addColorStop(1, `rgba(${c.r},${c.g},${c.b},0)`);
        sctx.fillStyle = g;
        sctx.fillRect(0, fromTop ? 0 : H - hh, W, hh);
      };
      band(true);
      band(false);

      pctx.drawImage(sc, 0, 0);
      const sd = sctx.getImageData(0, 0, W, H).data;
      scrimLayerData = { width: W, height: H, data: new Uint8Array(sd) };
    }

    /* 背景层快照：必须在画文字之前取，否则背景层会把文字一起烘焙进去，
       在 PS 里关掉文本层字还在——那样文本层就白留了 */
    let bgLayerData = null;
    if (bg) {
      const snap = pctx.getImageData(0, 0, W, H).data;
      bgLayerData = { width: W, height: H, data: new Uint8Array(snap) };
    }

    /* 逐层 */
    const psdLayers = []; // 底 → 顶
    const textLayers = [];
    let paintCount = 0;

    for (const layer of layers) {
      const kind =
        layer.type === 'rect' ? 'rect'
        : layer.type === 'image' ? 'image'
        : layer.type === 'paint' ? 'paint'
        : 'text';

      if (kind === 'rect') {
        const x = Math.round(Number(layer.x) || 0);
        const y = Math.round(Number(layer.y) || 0);
        const w = Math.max(1, Math.round(Number(layer.w) || 1));
        const h = Math.max(1, Math.round(Number(layer.h) || 1));
        // 纯色写十六进制，渐变写填充规格对象——两种都过 toFill，避免文档和实现对不上
        const paint = layer.color != null ? layer.color : 'C9A24B';
        const alpha = layer.opacity != null ? Math.max(0, Math.min(1, Number(layer.opacity) / 100)) : 1;

        pctx.save();
        pctx.globalAlpha = alpha;
        pctx.fillStyle = toFill(pctx, paint);
        pctx.fillRect(x, y, w, h);
        pctx.restore();

        const c = createCanvas(w, h);
        const cc = c.getContext('2d');
        // 平移回画布原点：渐变坐标是按整幅画布给的，直接在裁切画布上画会错位
        cc.setTransform(1, 0, 0, 1, -x, -y);
        cc.fillStyle = toFill(cc, paint);
        cc.fillRect(x, y, w, h);
        const cd = cc.getImageData(0, 0, w, h).data;

        psdLayers.push({
          name: layer.name || 'rect',
          left: x,
          top: y,
          imageData: { width: w, height: h, data: new Uint8Array(cd) },
          opacity: alpha,
          _group: layer.group || '排版层',
        });
        continue;
      }

      if (kind === 'image') {
        const p = resolvePath(layer.src || '');
        if (!fs.existsSync(p)) {
          warnings.push('图片层缺失：' + p);
          continue;
        }
        const img = await loadImage(p);
        const w = Math.round(Number(layer.w) || img.width);
        const h = Math.round(Number(layer.h) || img.height);
        const x = Math.round(Number(layer.x) || 0);
        const y = Math.round(Number(layer.y) || 0);
        const alpha = layer.opacity != null ? Math.max(0, Math.min(1, Number(layer.opacity) / 100)) : 1;

        pctx.save();
        pctx.globalAlpha = alpha;
        pctx.drawImage(img, x, y, w, h);
        pctx.restore();

        const c = createCanvas(w, h);
        c.getContext('2d').drawImage(img, 0, 0, w, h);
        const cd = c.getContext('2d').getImageData(0, 0, w, h).data;

        psdLayers.push({
          name: layer.name || 'image',
          left: x,
          top: y,
          imageData: { width: w, height: h, data: new Uint8Array(cd) },
          opacity: alpha,
          _group: layer.group || '排版层',
        });
        continue;
      }

      /* ---- 装饰层：JSON 绘图指令 → 独立栅格图层 ---- */
      if (kind === 'paint') {
        const ops = Array.isArray(layer.ops) ? layer.ops : [];
        if (!ops.length) continue;

        const c = createCanvas(W, H);
        const cc = c.getContext('2d');
        if (layer.opacity != null) {
          cc.globalAlpha = Math.max(0, Math.min(1, Number(layer.opacity) / 100));
        }
        drawOps(cc, ops, { W, H, createCanvas });

        // 只扫指令覆盖到的区域，别整幅 getImageData（A3 单次就 70MB）
        const bounds = opsBounds(ops, W, H);
        const box = inkBox(cc, W, H, bounds);
        if (!box) {
          warnings.push('装饰层无可见内容：' + (layer.name || 'paint'));
          continue;
        }

        const pad = 1;
        const cx = Math.max(0, box.left - pad);
        const cy = Math.max(0, box.top - pad);
        const cw = Math.min(W, box.right + pad + 1) - cx;
        const ch = Math.min(H, box.bottom + pad + 1) - cy;

        const crop = createCanvas(cw, ch);
        const cctx = crop.getContext('2d');
        cctx.drawImage(c, cx, cy, cw, ch, 0, 0, cw, ch);
        const cd = cctx.getImageData(0, 0, cw, ch).data;

        pctx.drawImage(crop, cx, cy);

        psdLayers.push({
          name: layer.name || 'decor',
          left: cx,
          top: cy,
          imageData: { width: cw, height: ch, data: new Uint8Array(cd) },
          opacity: 1, // 透明度已经在指令绘制时乘进像素，PSD 层不再叠加
          _group: layer.group || '装饰层',
        });
        paintCount++;
        continue;
      }

      /* ---- 文本层 ---- */
      const text = String(layer.text ?? '');
      if (!text.trim()) continue;

      const font = resolveFont(layer.font || 'SourceHanSansCN-Regular', warnings);
      const size = Number(layer.size) || 40;

      // 1) 画到整幅临时画布，取墨迹
      const tmp = createCanvas(W, H);
      const tctx = tmp.getContext('2d');
      drawText(tctx, layer, font.alias, font.embolden);
      const box = inkBox(tctx, W, H);

      if (!box) {
        warnings.push(`文本层无墨迹（字体可能不支持这些字符）：${layer.name || text.slice(0, 8)}`);
        continue;
      }

      // 2) 裁到墨迹区域（外扩 2px 抗锯齿余量）
      const pad = 2;
      const cx = Math.max(0, box.left - pad);
      const cy = Math.max(0, box.top - pad);
      const cw = Math.min(W, box.right + pad + 1) - cx;
      const ch = Math.min(H, box.bottom + pad + 1) - cy;

      const crop = createCanvas(cw, ch);
      crop.getContext('2d').drawImage(tmp, cx, cy, cw, ch, 0, 0, cw, ch);
      const cropData = crop.getContext('2d').getImageData(0, 0, cw, ch).data;

      // 3) 合成到预览（整层贴回原位）
      pctx.drawImage(crop, cx, cy);

      // 4) 构造 PSD 文本层
      const color = hex(layer.color, { r: 255, g: 255, b: 255 });
      const justification = layer.align === 'right' ? 'right' : layer.align === 'center' ? 'center' : 'left';
      const leading = Math.round(Number(layer.lineHeight) || size * 1.35);

      psdLayers.push({
        name: layer.name || text.slice(0, 10),
        left: cx,
        top: cy,
        opacity: layer.opacity != null ? Math.max(0, Math.min(1, Number(layer.opacity) / 100)) : 1,
        text: {
          text: String(layer.text).replace(/\r?\n/g, '\r') + '\r',
          transform: [1, 0, 0, 1, Number(layer.x) || 0, Number(layer.y) || 0],
          shapeType: 'point',
          pointBase: [0, 0],
          antiAlias: 'crisp',
          orientation: 'horizontal',
          style: {
            font: { name: font.psdName, script: 3, type: 1, synthetic: 0 },
            fontSize: size,
            fauxBold: false,
            fauxItalic: false,
            autoLeading: layer.lineHeight == null,
            leading,
            horizontalScale: 1,
            verticalScale: 1,
            tracking: Number(layer.tracking) || 0,
            autoKerning: true,
            kerning: 0,
            baselineShift: 0,
            fontCaps: 0,
            fontBaseline: 0,
            underline: false,
            strikethrough: false,
            ligatures: true,
            dLigatures: false,
            baselineDirection: 2,
            tsume: 0,
            styleRunAlignment: 2,
            language: 0,
            noBreak: false,
            fillColor: color,
            strokeColor: { r: 0, g: 0, b: 0 },
            yUnderline: 1,
            hindiNumbers: false,
            kashida: 1,
          },
          paragraphStyle: {
            justification,
            firstLineIndent: 0,
            startIndent: 0,
            endIndent: 0,
            spaceBefore: 0,
            spaceAfter: 0,
            autoHyphenate: false,
            hyphenatedWordSize: 6,
            preHyphen: 2,
            postHyphen: 2,
            consecutiveHyphens: 8,
            zone: 36,
            wordSpacing: [0.8, 1, 1.33],
            letterSpacing: [0, 0, 0],
            glyphSpacing: [1, 1, 1],
            autoLeading: 1.75,
            leadingType: 1,
            hanging: false,
            burasagari: false,
            kinsokuOrder: 0,
            everyLineComposer: false,
          },
        },
        imageData: { width: cw, height: ch, data: new Uint8Array(cropData) },
        _group: layer.group || '排版层',
      });

      textLayers.push({
        name: layer.name || text.slice(0, 10),
        font: font.psdName,
        original: layer.font,
        size,
        align: layer.align || 'left',
        baseline: Number(layer.y) || 0,
        ink: { left: box.left, top: box.top, right: box.right, bottom: box.bottom },
      });
    }

    /* 组装 PSD：按 group 聚合图层组（文字 / 装饰 / 底板），组顺序 = spec 里首次出现的顺序。
       分层比全塞一个组重要得多——设计师要能一键关掉整套装饰看纯文字版。 */
    const groupOrder = [];
    const groupItems = new Map();
    for (const L of psdLayers) {
      const g = L._group || '排版层';
      if (!groupItems.has(g)) {
        groupItems.set(g, []);
        groupOrder.push(g);
      }
      groupItems.get(g).push(L);
    }
    // PSD 的图层记录按「底 → 顶」写入：children[0] 是最下层，数组末尾才是 Photoshop 图层面板里
    // 显示在最上面的那层。所以这里不能反转，直接按绘制顺序排——先铺底色，再叠主视觉/遮罩，
    // 最后才是文字。之前按「children[0] 是最上层」写，结果背景图压在了文字上面，打开 PSD 只能看到一张底色。
    const baseChildren = groupOrder.map((g) => ({
      name: g,
      opened: groupItems.get(g).some((L) => L.text),
      children: groupItems.get(g).slice(), // 组内同样是底→顶，不反转
    }));
    if (!baseChildren.length) baseChildren.push({ name: '排版层', opened: true, children: [] });

    const bgChildren = [];
    if (baseLayerData) bgChildren.push({ name: 'BG_底色', left: 0, top: 0, imageData: baseLayerData });
    if (bgLayerData) bgChildren.push({ name: 'BG_主视觉', left: 0, top: 0, imageData: bgLayerData });
    if (scrimLayerData) bgChildren.push({ name: 'BG_遮罩', left: 0, top: 0, imageData: scrimLayerData });

    const children = bgChildren.concat(baseChildren);

    const psd = {
      width: W,
      height: H,
      imageResources: {
        resolutionInfo: {
          horizontalResolution: DPI,
          horizontalResolutionUnit: 'PPI',
          widthUnit: 'Centimeters',
          verticalResolution: DPI,
          verticalResolutionUnit: 'PPI',
          heightUnit: 'Centimeters',
        },
      },
      children,
    };

    const psdBuffer = agPsd.writePsdBuffer(psd, { generateThumbnail: false });
    const pngBuffer = renderOpts.png === false ? null : await preview.encode('png');

    return {
      width: W,
      height: H,
      dpi: DPI,
      name: spec.name || 'poster',
      psdBuffer,
      pngBuffer,
      warnings,
      texts: textLayers,
      background: bg,
      stats: {
        layers: psdLayers.length,
        textLayers: textLayers.length,
        paintLayers: paintCount,
        groups: children.filter((c) => Array.isArray(c.children)).map((c) => c.name),
      },
    };
  }

  return {
    render,
    agPsd,
    canvas: deps.cv,
    resolveFont,
    fontIndex,
    depsDir: DEPS_DIR,

    /**
     * 辅助绘制（联系表标题、图注、水印条）用的字体 alias。
     *
     * 不能直接写 `sans-serif`：那就绕开了整套字体解析，在没有任何中文字体的机器上
     * 中文会变成一排方块——而联系表恰恰是给人看的第一眼。
     */
    sheetFont: (wantRank = 400) => {
      try {
        const w = [];
        const rec = resolveFont(wantRank >= 600 ? 'NotoSansSC-Bold' : 'NotoSansSC-Regular', w);
        return rec.alias;
      } catch {
        return 'sans-serif';
      }
    },
  };
}

export { hex, css, norm, splitWeight, parseColor, toFill, opsBounds, drawOps, inkBox };
