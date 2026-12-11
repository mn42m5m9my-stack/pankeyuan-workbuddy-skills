/**
 * decor.mjs —— 装饰配方编译器
 *
 * 风格之所以「像」，八成靠这层。极简靠留白和细线，科技靠网格和光晕，
 * 波普靠半调和粗描边，国潮靠笔触和印章——这些都不是换配色能解决的。
 *
 * 输入：风格 preset 里的 decor 数组（全部用 0-1 相对坐标，任意尺寸自动适配）
 * 输出：paint 图层数组，每层是独立的 PSD 图层，设计师可关可调
 *
 * 图层分两拨：
 *   back  —— 压在文字下面（网格、光晕、色块、笔触）
 *   front —— 压在文字上面（扫描线、颗粒、暗角），只有确实需要「覆盖感」的才放这
 */

import { parseColor } from './core.mjs';

/** token 名或色值 → 带透明度的 rgba 字符串 */
function col(env, v, alpha) {
  if (v == null) return 'rgba(255,255,255,1)';
  const tokens = env.tokens || {};
  const base = typeof tokens[v] === 'string' ? tokens[v] : v;
  if (typeof base !== 'string') return base;
  const c = parseColor(base);
  const a = alpha == null ? c.a : Math.max(0, Math.min(1, alpha));
  return `rgba(${c.r},${c.g},${c.b},${a})`;
}

/** token 名或色值 → 纯色（不带 alpha），用于渐变色标 */
function solid(env, v) {
  const tokens = env.tokens || {};
  const base = typeof tokens[v] === 'string' ? tokens[v] : v;
  const c = parseColor(base);
  return { r: c.r, g: c.g, b: c.b };
}

const rgba = (c, a) => `rgba(${c.r},${c.g},${c.b},${a})`;

/**
 * 纵向定位。
 * 装饰写死 y 会和动态排版的文字撞车：标题几行、副标多长，都会改变文字位置。
 * 所以具象装饰用 anchorY 挂到版式锚点上，背景类装饰继续用相对 y。
 */
function resolveY(d, env) {
  const g = env.geom || {};
  const off = (d.offsetY ?? 0) * env.H;
  switch (d.anchorY) {
    case 'belowTitle':
      if (g.titleBottom != null) return g.titleBottom + off;
      break;
    case 'belowSubtitle':
      if (g.subtitleBottom != null) return g.subtitleBottom + off;
      break;
    case 'aboveFooter':
      if (g.footerTop != null) return g.footerTop + off;
      break;
    case 'center':
      return env.H / 2 + off;
    default:
      break;
  }
  return (d.y ?? 0) * env.H + off;
}

/** 取区域：[x, y, w, h]，相对值，默认铺到右/下边缘 */
function box(d, env) {
  const x = (d.x ?? 0) * env.W;
  const y = resolveY(d, env);
  const w = (d.w ?? 1 - (d.x ?? 0)) * env.W;
  const h = d.anchorY ? (d.h ?? 0.12) * env.H : (d.h ?? 1 - (d.y ?? 0)) * env.H;
  return { x, y, w, h };
}

/* ══════════════════════════════════════════════════════════
   装饰构件
   ══════════════════════════════════════════════════════════ */

const BUILDERS = {
  /** 网格：科技、瑞士、建筑类的基本语言。axis 控制只画横线或只画竖线 */
  grid(d, env) {
    const b = box(d, env);
    const axis = d.axis || 'both';
    const step = (d.step ?? 0.04) * env.S;
    const width = d.width ?? 1;
    const color = col(env, d.color || 'fg', d.alpha ?? 0.06);
    let op;
    if (axis === 'both') op = { op: 'grid', ...b, step, width, color, dash: d.dash };
    else op = { op: 'stripe', ...b, angle: axis === 'y' ? 90 : 0, gap: step, width, color };
    return { name: d.name || '装饰_网格', ops: [op] };
  },

  /** 点阵：编辑设计、科技背景 */
  dots(d, env) {
    const b = box(d, env);
    return {
      name: d.name || '装饰_点阵',
      ops: [
        {
          op: 'dots',
          ...b,
          step: (d.step ?? 0.022) * env.S,
          r: d.r ?? 1.4,
          color: col(env, d.color || 'fg', d.alpha ?? 0.18),
        },
      ],
    };
  },

  /** 光晕：科技、发布会、流体 */
  glow(d, env) {
    const cx = (d.x ?? 0.7) * env.W;
    const cy = d.anchorY ? resolveY(d, env) : (d.y ?? 0.25) * env.H;
    const r = (d.r ?? 0.55) * env.S;
    const c = solid(env, d.color || 'accent');
    const a = d.alpha ?? 0.3;
    return {
      name: d.name || '装饰_光晕',
      ops: [
        {
          op: 'rect',
          x: cx - r,
          y: cy - r,
          w: r * 2,
          h: r * 2,
          fill: {
            type: 'radial',
            cx,
            cy,
            r0: 0,
            r,
            stops: [
              [0, rgba(c, a)],
              [0.45, rgba(c, a * 0.45)],
              [0.75, rgba(c, a * 0.12)],
              [1, rgba(c, 0)],
            ],
          },
        },
      ],
    };
  },

  /** 四角标记：科技、建筑、测量感 */
  corner(d, env) {
    const { W, H, S } = env;
    const inset = (d.inset ?? 0.032) * S;
    const len = (d.len ?? 0.042) * S;
    const wd = d.width ?? 2;
    const color = col(env, d.color || 'accent', d.alpha ?? 0.85);
    const corners = [
      [inset, inset, 1, 1],
      [W - inset, inset, -1, 1],
      [inset, H - inset, 1, -1],
      [W - inset, H - inset, -1, -1],
    ];
    const ops = [];
    for (const [x, y, sx, sy] of corners) {
      ops.push({ op: 'line', x1: x, y1: y, x2: x + sx * len, y2: y, color, width: wd });
      ops.push({ op: 'line', x1: x, y1: y, x2: x, y2: y + sy * len, color, width: wd });
    }
    return { name: d.name || '装饰_角标', ops };
  },

  /** 内框：编辑、luxury、票券 */
  frame(d, env) {
    const { W, H, S } = env;
    const inset = (d.inset ?? 0.035) * S;
    return {
      name: d.name || '装饰_内框',
      ops: [
        {
          op: 'rect',
          x: inset,
          y: inset,
          w: W - inset * 2,
          h: H - inset * 2,
          stroke: col(env, d.color || 'fg', d.alpha ?? 0.25),
          width: d.width ?? 1,
        },
      ],
    };
  },

  /** 分割线：几乎每个风格都用得上，fade 让两端自然消失 */
  rule(d, env) {
    const { W, H } = env;
    const y = d.anchorY ? resolveY(d, env) : (d.y ?? 0.5) * H;
    const x0 = (d.x0 ?? 0.07) * W;
    const x1 = (d.x1 ?? 0.93) * W;
    const wd = d.width ?? 1;
    const a = d.alpha ?? 0.3;
    const c = solid(env, d.color || 'fg');
    if (d.fade === false) {
      return {
        name: d.name || '装饰_分割线',
        ops: [{ op: 'line', x1: x0, y1: y, x2: x1, y2: y, color: rgba(c, a), width: wd }],
      };
    }
    return {
      name: d.name || '装饰_分割线',
      ops: [
        {
          op: 'rect',
          x: x0,
          y: y - wd / 2,
          w: x1 - x0,
          h: wd,
          fill: {
            type: 'linear',
            from: [x0, y],
            to: [x1, y],
            stops: [
              [0, rgba(c, 0)],
              [0.15, rgba(c, a)],
              [0.85, rgba(c, a)],
              [1, rgba(c, 0)],
            ],
          },
        },
      ],
    };
  },

  /** 色块：大字报、pop、瑞士的底色块。aspect:"square" 时按短边取正方形，避免横版被拉成长条 */
  block(d, env) {
    const b = box(d, env);
    if (d.aspect === 'square') {
      const s = Math.min(b.w, b.h);
      b.w = s;
      b.h = s;
    }
    let fill;
    if (d.grad) {
      const g = d.grad;
      const c0 = solid(env, g[0]);
      const c1 = solid(env, g[1]);
      const ang = (d.angle ?? 90) * (Math.PI / 180);
      const cx = b.x + b.w / 2;
      const cy = b.y + b.h / 2;
      const half = Math.hypot(b.w, b.h) / 2;
      fill = {
        type: 'linear',
        from: [cx - Math.cos(ang) * half, cy - Math.sin(ang) * half],
        to: [cx + Math.cos(ang) * half, cy + Math.sin(ang) * half],
        stops: [[0, rgba(c0, 1)], [1, rgba(c1, 1)]],
      };
    } else {
      fill = col(env, d.color || 'accent', d.alpha ?? 1);
    }
    return {
      name: d.name || '装饰_色块',
      ops: [{ op: 'rect', ...b, radius: (d.radius ?? 0) * env.S, fill }],
    };
  },

  /** 颗粒：胶片感、质感、去掉数字图的塑料味 */
  noise(d, env) {
    return {
      name: d.name || '装饰_颗粒',
      ops: [
        {
          op: 'noise',
          x: 0,
          y: 0,
          w: env.W,
          h: env.H,
          density: d.density ?? 0.28,
          px: d.px ?? 2,
          alpha: d.alpha ?? 0.1,
          color: col(env, d.color || 'fg', 1),
          seed: d.seed ?? 20261027,
        },
      ],
    };
  },

  /** 斜纹：酸设计、警戒、印刷感 */
  stripe(d, env) {
    const b = box(d, env);
    return {
      name: d.name || '装饰_斜纹',
      ops: [
        {
          op: 'stripe',
          ...b,
          angle: d.angle ?? 45,
          gap: (d.gap ?? 0.018) * env.S,
          width: d.width ?? 1,
          color: col(env, d.color || 'fg', d.alpha ?? 0.08),
        },
      ],
    };
  },

  /** 半调网点：波普、复古印刷、报纸感。r0/r1 是网点半径占 step 的比例 */
  halftone(d, env) {
    const b = box(d, env);
    const step = (d.step ?? 0.014) * env.S;
    return {
      name: d.name || '装饰_半调',
      ops: [
        {
          op: 'halftone',
          ...b,
          step,
          r0: (d.r0 ?? 0.08) * step,
          r1: (d.r1 ?? 0.47) * step,
          dir: d.dir || 'x',
          color: col(env, d.color || 'accent', d.alpha ?? 0.9),
        },
      ],
    };
  },

  /** 扫描线：赛博、CRT、监控感 */
  scan(d, env) {
    return {
      name: d.name || '装饰_扫描线',
      ops: [
        {
          op: 'stripe',
          x: 0,
          y: 0,
          w: env.W,
          h: env.H,
          angle: 0,
          gap: (d.gap ?? 0.004) * env.S,
          width: d.width ?? 1,
          color: col(env, d.color || 'accent', d.alpha ?? 0.07),
        },
      ],
    };
  },

  /** 圆弧：科技环、装饰线、唱片感 */
  arc(d, env) {
    const cx = (d.x ?? 0.5) * env.W;
    const cy = d.anchorY ? resolveY(d, env) : (d.y ?? 0.5) * env.H;
    const r = (d.r ?? 0.4) * env.S;
    return {
      name: d.name || '装饰_圆弧',
      ops: [
        {
          op: 'arc',
          cx,
          cy,
          r,
          a0: d.a0 ?? 0,
          a1: d.a1 ?? Math.PI * 2,
          width: d.width ?? 2,
          color: col(env, d.color || 'accent', d.alpha ?? 0.45),
          dash: d.dash,
          cap: 'round',
        },
      ],
    };
  },

  /**
   * 笔触：国潮、手作、zine 的核心质感。
   * 关键是轮廓要「起笔重、行笔变细、收笔出锋」——只做正弦包络会得到一个胖椭圆。
   */
  brush(d, env) {
    const x = (d.x ?? 0.04) * env.W;
    const y = d.anchorY ? resolveY(d, env) : (d.y ?? 0.5) * env.H;
    const w = (d.w ?? 0.42) * env.W;
    const h = (d.h ?? 0.035) * env.H;
    const n = 44;
    const taper = d.taper ?? 0.42;
    const jitter = d.jitter ?? 0.26;
    const top = [];
    const bot = [];
    for (let i = 0; i <= n; i++) {
      const t = i / n;
      // 前 12% 快速起笔，中段饱满，末段收锋
      const swell = Math.pow(Math.sin(Math.PI * Math.min(1, t * 1.04)), taper);
      const fall = 1 - 0.42 * Math.pow(t, 1.8);
      const hh = h * swell * fall;
      const jt = (env.rnd() - 0.5) * h * jitter;
      top.push([x + w * t, y - hh * 0.5 + jt]);
      bot.push([x + w * t, y + hh * 0.5 + jt * 0.55]);
    }
    const pts = [...top, ...bot.reverse()];
    return {
      name: d.name || '装饰_笔触',
      ops: [{ op: 'poly', pts, closed: true, fill: col(env, d.color || 'accent', d.alpha ?? 0.9) }],
    };
  },

  /** 印章：国潮、东方、认证感。红块 + 白栏格，远看就是一方印 */
  seal(d, env) {
    const size = (d.size ?? 0.075) * env.S;
    const x = (d.x ?? 0.82) * env.W;
    const y = d.anchorY ? resolveY(d, env) - size : (d.y ?? 0.78) * env.H;
    const c = solid(env, d.color || '#c0392b');
    const a = d.alpha ?? 0.92;
    return {
      name: d.name || '装饰_印章',
      ops: [
        { op: 'rect', x, y, w: size, h: size, fill: rgba(c, a), radius: size * 0.05 },
        {
          op: 'rect',
          x: x + size * 0.1,
          y: y + size * 0.1,
          w: size * 0.8,
          h: size * 0.8,
          stroke: 'rgba(255,255,255,0.8)',
          width: Math.max(1, size * 0.022),
        },
        {
          op: 'line',
          x1: x + size * 0.5,
          y1: y + size * 0.16,
          x2: x + size * 0.5,
          y2: y + size * 0.84,
          color: 'rgba(255,255,255,0.62)',
          width: Math.max(1, size * 0.018),
        },
      ],
    };
  },

  /** 胶带：zine、拼贴、手账 */
  tape(d, env) {
    const { W, S } = env;
    const x = (d.x ?? 0.6) * W;
    const y = d.anchorY ? resolveY(d, env) : (d.y ?? 0.2) * env.H;
    const w = (d.w ?? 0.22) * W;
    const h = (d.h ?? 0.035) * S;
    const ang = (d.angle ?? -8) * (Math.PI / 180);
    const c = solid(env, d.color || 'fg');
    const dx = Math.cos(ang);
    const dy = Math.sin(ang);
    const pts = [
      [x - (dx * w) / 2 + (dy * h) / 2, y - (dy * w) / 2 - (dx * h) / 2],
      [x + (dx * w) / 2 + (dy * h) / 2, y + (dy * w) / 2 - (dx * h) / 2],
      [x + (dx * w) / 2 - (dy * h) / 2, y + (dy * w) / 2 + (dx * h) / 2],
      [x - (dx * w) / 2 - (dy * h) / 2, y - (dy * w) / 2 + (dx * h) / 2],
    ];
    return {
      name: d.name || '装饰_胶带',
      ops: [{ op: 'poly', pts, closed: true, fill: rgba(c, d.alpha ?? 0.28) }],
    };
  },

  /** 竖色带：瑞士、编辑、海报侧边条 */
  band(d, env) {
    const { W, H } = env;
    const w = (d.w ?? 0.055) * W;
    const x = (d.x ?? 0.06) * W;
    return {
      name: d.name || '装饰_色带',
      ops: [{ op: 'rect', x, y: 0, w, h: H, fill: col(env, d.color || 'accent', d.alpha ?? 1) }],
    };
  },

  /** 暗角：电影感、把视线压回中心 */
  vignette(d, env) {
    const { W, H } = env;
    const c = solid(env, d.color || '#000000');
    const a = d.alpha ?? 0.55;
    return {
      name: d.name || '装饰_暗角',
      ops: [
        {
          op: 'rect',
          x: 0,
          y: 0,
          w: W,
          h: H,
          fill: {
            type: 'radial',
            cx: W / 2,
            cy: H / 2,
            r0: Math.min(W, H) * 0.28,
            r: Math.hypot(W, H) * 0.62,
            stops: [
              [0, rgba(c, 0)],
              [0.55, rgba(c, a * 0.25)],
              [1, rgba(c, a)],
            ],
          },
        },
      ],
    };
  },
};

/** 兼容别名 */
BUILDERS.scanline = BUILDERS.scan;
BUILDERS.brushstroke = BUILDERS.brush;

/**
 * 把风格的 decor 配方编译成图层。
 * @param {Array} list 风格里的 decor 数组
 * @param {{W:number,H:number,S:number,tokens:object,seed?:number}} env
 * @returns {{back: Array, front: Array}}
 */
export function buildDecor(list, env) {
  const back = [];
  const front = [];
  if (!Array.isArray(list)) return { back, front };

  // 确定性随机：同一个 spec 每次渲染结果必须完全一致，否则像素比对和版本管理全失效
  let seed = (env.seed ?? 20261027) >>> 0 || 1;
  const rnd = () => ((seed = (seed * 1664525 + 1013904223) >>> 0) / 4294967296);
  const ctx = { ...env, S: Math.min(env.W, env.H), rnd };

  for (const d of list) {
    if (!d || !d.kind) continue;
    const fn = BUILDERS[d.kind];
    if (!fn) continue;
    try {
      const layer = fn(d, ctx);
      if (!layer || !Array.isArray(layer.ops) || !layer.ops.length) continue;
      (d.layer === 'front' ? front : back).push({
        type: 'paint',
        name: layer.name,
        group: d.group || '装饰层',
        ops: layer.ops,
        opacity: d.opacity,
      });
    } catch {
      // 单个装饰出错不该拖垮整张图
    }
  }
  return { back, front };
}

export const DECOR_KINDS = Object.keys(BUILDERS).filter((k) => !k.startsWith('_'));
