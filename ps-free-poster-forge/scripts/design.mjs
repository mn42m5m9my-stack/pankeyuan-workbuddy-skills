/**
 * design.mjs —— 排版引擎
 *
 * 输入：内容 + 风格预设 + 目标尺寸
 * 输出：完整 spec（可直接交给 core.mjs 渲染）
 *
 * 和「把一张稿子拉伸成别的尺寸」的根本区别：这里是每个尺寸**重新构图**。
 * 竖版是上下堆叠，横版是左右分栏，超宽是一行信息带，超长竖版加大呼吸感。
 * 字号全部按短边比例制算，所以 1080×1440 和 2480×3508 是同一套逻辑，不用手调。
 */

import { buildDecor } from './decor.mjs';

/* ══════════════════════════════════════════════════════════
   度量工具
   ══════════════════════════════════════════════════════════ */

const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));

const CJK_RE = /[\u2e80-\u9fff\uf900-\ufaff\uff00-\uff60\u3000-\u303f]/;
const hasCJK = (s) => CJK_RE.test(String(s ?? ''));

const NARROW = new Set([...'iIlj.,;:!|\'’`()[]']);

/**
 * 文字宽度估算。
 * 设计阶段没有真实字体度量，用近似值即可——渲染后还有一道越界自愈兜底。
 * CJK 按 1em，ASCII 按 0.55em，窄字符 0.28em。
 */
function estWidth(text, size, tracking = 0) {
  const chars = [...String(text ?? '')];
  let w = 0;
  for (const ch of chars) {
    const c = ch.codePointAt(0);
    if (c < 0x2e80) {
      w += size * (NARROW.has(ch) ? 0.28 : ch === ' ' ? 0.26 : /[0-9]/.test(ch) ? 0.56 : 0.56);
    } else {
      w += size;
    }
  }
  if (chars.length > 1) w += (Number(tracking) / 1000) * size * (chars.length - 1);
  return w;
}

const NO_LINE_START = new Set([...'，。、；：？！）》」』】〉,.;:?!)]}%…']);
const NO_LINE_END = new Set([...'（《「『【〈([{']);

/** 断行：中文逐字断，英文按词断，带最基本的避头尾 */
function wrapText(text, size, maxW, tracking = 0) {
  const out = [];
  for (const para of String(text ?? '').split(/\r?\n/)) {
    const src = para.trim();
    if (!src) {
      if (out.length) out.push('');
      continue;
    }
    const cjk = hasCJK(src);
    const tokens = cjk ? [...src] : src.split(/(\s+)/).filter((t) => t !== '');
    let line = '';
    for (const tk of tokens) {
      const cand = line + tk;
      if (line.trim() && estWidth(cand, size, tracking) > maxW) {
        let next = tk;
        // 行首不能是标点：把上一行末字一起带下来
        if (NO_LINE_START.has(next[0]) && out.length + 1) {
          out.push(line.trimEnd());
          out[out.length - 1] += next[0];
          next = next.slice(1);
        } else {
          out.push(line.trimEnd());
        }
        // 行尾不能是开括号
        if (out.length > 1 && NO_LINE_END.has(out[out.length - 2].slice(-1))) {
          const moved = out[out.length - 2].slice(-1);
          out[out.length - 2] = out[out.length - 2].slice(0, -1);
          next = moved + next;
        }
        line = next.trimStart();
      } else {
        line = cand;
      }
    }
    if (line.trim()) out.push(line.trimEnd());
  }
  return out.length ? out : [''];
}

/**
 * 均衡断行：把「5 个字 + 1 个字」这种孤字行摊平。
 *
 * 贪心断行只看行宽，最后一行剩几个字它不管——「平台上传终 / 验」这种结果
 * 在视觉上就是个错误，尤其是标题。这里按总字数均分重排。
 *
 * 只在纯中文、无空格、且重排后每行仍不超宽时生效，其余情况原样返回：
 * 英文按词断不能硬切，带空格的中文标题（「重构 日常」）也保留作者的原意。
 */
function balanceLines(lines, size, maxW, tracking) {
  if (lines.length < 2) return lines;
  const joined = lines.join('');
  if (!joined || /\s/.test(joined) || !hasCJK(joined)) return lines;

  const n = lines.length;
  const base = Math.floor(joined.length / n);
  const extra = joined.length % n;
  if (base < 1) return lines;

  const out = [];
  let i = 0;
  for (let k = 0; k < n; k++) {
    const len = base + (k < extra ? 1 : 0);
    out.push(joined.slice(i, i + len));
    i += len;
  }

  // 重排后每行变长，超宽就放弃（宁可孤字也不能出血）
  if (out.some((l) => estWidth(l, size, tracking) > maxW)) return lines;
  // 避头尾：行首不能是标点
  if (out.some((l) => NO_LINE_START.has(l[0]))) return lines;
  return out;
}

/** 标题分行：手写了 \n 就尊重手写，否则按宽度自动断 */
function splitTitle(title, size, maxW, tracking) {
  const manual = String(title ?? '')
    .split(/\r?\n/)
    .map((s) => s.trim())
    .filter(Boolean);
  if (manual.length > 1) return manual;
  return balanceLines(wrapText(manual[0] || '', size, maxW, tracking), size, maxW, tracking);
}

/** 标题块字号自适应：宽度、高度双向收敛 */
function fitTitle(title, size0, maxW, maxH, tracking, lead, minSize = 12) {
  let size = size0;
  let lines = splitTitle(title, size, maxW, tracking);
  for (let i = 0; i < 8; i++) {
    const w = Math.max(1, ...lines.map((l) => estWidth(l, size, tracking)));
    const h = (lines.length - 1) * size * lead + size;
    const k = Math.min(1, maxW / w, maxH / h);
    if (k > 0.995) break;
    const next = Math.max(minSize, size * k * 0.995);
    if (Math.abs(next - size) < 0.5) break;
    size = next;
    lines = splitTitle(title, size, maxW, tracking);
  }
  return { size: Math.round(size), lines };
}

/** 字号阶梯：全部相对短边，天然适配任意尺寸 */
function typeScale(S, style) {
  const sc = style.scale || {};
  const r = (k, d) => Math.round(S * (sc[k] ?? d));
  return {
    kicker: r('kicker', 0.0165),
    display: r('display', 0.108),
    title: r('title', 0.07),
    subtitle: r('subtitle', 0.027),
    body: r('body', 0.021),
    meta: r('meta', 0.0245),
    micro: r('micro', 0.0145),
    brand: r('brand', 0.019),
  };
}

function shapeOf(W, H) {
  const r = W / H;
  if (r < 0.62) return 'tall';
  if (r < 0.92) return 'portrait';
  if (r <= 1.08) return 'square';
  if (r <= 1.85) return 'landscape';
  return 'wide';
}

/** 亮度判断，用来决定压在色块上的字用黑还是白 */
function onColor(color) {
  const m = /^#?([0-9a-f]{6})$/i.exec(String(color || '').trim());
  if (!m) return '#ffffff';
  const r = parseInt(m[1].slice(0, 2), 16);
  const g = parseInt(m[1].slice(2, 4), 16);
  const b = parseInt(m[1].slice(4, 6), 16);
  return (0.299 * r + 0.587 * g + 0.114 * b) > 150 ? '#0a0a0a' : '#ffffff';
}

/** 颜色亮度 0-1 */
function luma(color) {
  const m = /^#?([0-9a-f]{6})$/i.exec(String(color || '').trim());
  if (!m) return 0.5;
  const r = parseInt(m[1].slice(0, 2), 16);
  const g = parseInt(m[1].slice(2, 4), 16);
  const b = parseInt(m[1].slice(4, 6), 16);
  return (0.299 * r + 0.587 * g + 0.114 * b) / 255;
}

/* ══════════════════════════════════════════════════════════
   基础构件
   ══════════════════════════════════════════════════════════ */

const tok = (dc, k, fallback) => dc.tokens[k] || fallback;

/** 按语言选字体：中文走中文族，纯英文走拉丁族。混排一律用中文字体 */
function pickFont(dc, key, text) {
  const F = dc.style.fonts || {};
  if (hasCJK(text)) return F[key] || F.body || 'SourceHanSansCN-Regular';
  return F[key + 'Latin'] || F.latin || F[key] || F.body || 'HelveticaNeueLTPro-Roman';
}

function mkText(dc, o) {
  const size = Math.max(6, Math.round(o.size));
  const gc = dc.style.textGlow;
  const useGlow =
    gc && (o.glow === true || (o.glow !== false && (o.key === 'display' || o.key === 'title')));
  return {
    type: 'text',
    name: o.name,
    text: String(o.text),
    x: Math.round(o.x * 10) / 10,
    y: Math.round(o.y * 10) / 10,
    size,
    font: pickFont(dc, o.key || 'body', o.text),
    color: o.color,
    tracking: o.tracking != null ? Math.round(o.tracking) : 0,
    align: o.align || 'left',
    lineHeight: Math.round(o.lineHeight ?? size * 1.35),
    group: '文字层',
    ...(useGlow ? { glow: gc } : {}),
    ...(o.opacity != null ? { opacity: o.opacity } : {}),
  };
}

function mkRect(dc, o) {
  return {
    type: 'rect',
    name: o.name || '色块',
    x: Math.round(o.x),
    y: Math.round(o.y),
    w: Math.max(1, Math.round(o.w)),
    h: Math.max(1, Math.round(o.h)),
    color: o.color,
    ...(o.opacity != null ? { opacity: o.opacity } : {}),
    group: o.group || '装饰层',
  };
}

/** 底部信息区大概占多高，用于给标题留空间 */
function footerHeight(dc) {
  const { T, content: c, layout } = dc;
  let h = 0;
  if (c.brand) h += T.brand * 2.1;
  if (c.cta) h += T.micro * 2.4;
  if (c.date || c.place) h += layout.footer === 'stack' ? T.meta * 3.9 : T.meta * 2.0;
  return h;
}

/* ══════════════════════════════════════════════════════════
   底部信息区
   ══════════════════════════════════════════════════════════ */

function composeFooter(dc, ax, align) {
  const { W, H, M, T, content: c, tr, layout } = dc;
  const fg = tok(dc, 'fg', '#ffffff');
  const muted = tok(dc, 'muted', fg);
  const accent = tok(dc, 'accent', fg);
  const mode = layout.footer || 'split';
  // 底部装饰（比如电影感的宽银幕黑边）会吃掉一段高度，页脚必须让开
  const MB = M + (dc.safeBottom || 0);

  let y = H - MB;
  if (c.rule !== false && layout.footerRule) {
    dc.out.push(
      mkRect(dc, {
        name: '页脚分割线',
        x: M,
        y: y - T.meta * 3.0,
        w: W - M * 2,
        h: Math.max(1, Math.round(dc.S * 0.0012)),
        color: fg,
        opacity: 14,
      })
    );
  }

  if (c.brand) {
    dc.out.push(
      mkText(dc, {
        name: '品牌署名',
        key: 'meta',
        text: c.brand,
        x: mode === 'center' ? W / 2 : ax,
        y,
        size: T.brand,
        color: fg,
        tracking: tr.brand ?? 140,
        align: mode === 'center' ? 'center' : align,
      })
    );
    y -= T.brand * 2.1;
  }

  if (c.cta) {
    dc.out.push(
      mkText(dc, {
        name: '行动号召',
        key: 'meta',
        text: c.cta,
        x: mode === 'center' ? W / 2 : ax,
        y,
        size: T.micro,
        color: accent,
        tracking: tr.micro ?? 200,
        align: mode === 'center' ? 'center' : align,
      })
    );
    y -= T.micro * 2.4;
  }

  if (c.date || c.place) {
    if (mode === 'stack' || mode === 'center') {
      const cx = mode === 'center' ? W / 2 : ax;
      const ca = mode === 'center' ? 'center' : align;
      // 阅读顺序是「时间 → 地点」，所以地点在下、日期在上（从底部往上堆）
      if (c.place) {
        dc.out.push(mkText(dc, { name: '地点', key: 'meta', text: c.place, x: cx, y, size: Math.round(T.meta * 0.86), color: muted, tracking: tr.meta ?? 80, align: ca }));
        y -= T.meta * 1.7;
      }
      if (c.date) {
        dc.out.push(mkText(dc, { name: '日期', key: 'meta', text: c.date, x: cx, y, size: T.meta, color: fg, tracking: tr.meta ?? 80, align: ca }));
      }
    } else {
      // 两端对齐：日期靠左，地点靠右。这是最有设计感也最省空间的排法
      if (c.date) {
        dc.out.push(mkText(dc, { name: '日期', key: 'meta', text: c.date, x: M, y, size: T.meta, color: fg, tracking: tr.meta ?? 80, align: 'left' }));
      }
      if (c.place) {
        dc.out.push(
          mkText(dc, {
            name: '地点',
            key: 'meta',
            text: c.place,
            x: W - M,
            y,
            size: Math.round(T.meta * 0.86),
            color: muted,
            tracking: tr.meta ?? 80,
            align: 'right',
          })
        );
      }
    }
  }
}

/* ══════════════════════════════════════════════════════════
   竖版 / 方图 / 超长竖版：上下堆叠
   ══════════════════════════════════════════════════════════ */

function composeStacked(dc, cfg) {
  const { W, H, M, CW, T, content: c, tr, lead, layout } = dc;
  const align = cfg.align || layout.align || 'left';
  const ax = align === 'center' ? W / 2 : align === 'right' ? W - M : M;

  const fg = tok(dc, 'fg', '#ffffff');
  const accent = tok(dc, 'accent', fg);
  const muted = tok(dc, 'muted', fg);

  const dispTrack = tr.display ?? -15;
  const dispLead = lead.display ?? 1.08;
  const footH = footerHeight(dc);
  const MB = M + (dc.safeBottom || 0);

  let y = M + (dc.safeTop || 0) + H * (cfg.topPad ?? 0) + (cfg.topPadPx ?? 0);

  /* 标签色块：营销、促销类风格的必需品 */
  if (c.badge) {
    const bSize = T.micro;
    const bTrack = tr.micro ?? 120;
    const bw = estWidth(c.badge, bSize, bTrack) + bSize * 2.2;
    const bh = Math.round(bSize * 2.3);
    const bx = align === 'center' ? W / 2 - bw / 2 : align === 'right' ? W - M - bw : M;
    dc.out.push(mkRect(dc, { name: '标签底', x: bx, y: y - bSize * 0.9, w: bw, h: bh, color: accent }));
    dc.out.push(
      mkText(dc, {
        name: '标签文字',
        key: 'meta',
        text: c.badge,
        x: bx + bw / 2,
        y: y + bSize * 0.72,
        size: bSize,
        color: onColor(accent),
        tracking: bTrack,
        align: 'center',
      })
    );
    y += bh + bSize * 1.4;
  }

  if (c.kicker) {
    dc.out.push(
      mkText(dc, {
        name: '顶部眉标',
        key: 'kicker',
        text: dc.style.uppercase ? String(c.kicker).toUpperCase() : c.kicker,
        x: ax,
        y: y + T.kicker * 0.9,
        size: T.kicker,
        color: accent,
        tracking: tr.kicker ?? 220,
        align,
      })
    );
    y += T.kicker * (cfg.gapScale ?? 1) * 2.1;
  } else {
    y += T.kicker * 0.6;
  }

  /* 主标题 */
  const availH = H - MB - footH - y;
  const maxH = Math.max(T.display * 1.1, availH * (cfg.maxTitleH ?? 0.62));
  const fit = fitTitle(c.title, T.display, CW, maxH, dispTrack, dispLead);
  const firstBase = y + fit.size * 0.88;

  fit.lines.forEach((ln, i) => {
    // 末行换强调色：海报里最常见的强调手法，一行白一行彩比整块同色有节奏
    const accentLine = dc.style.titleAccent && i === fit.lines.length - 1 && fit.lines.length > 1;
    dc.out.push(
      mkText(dc, {
        name: `主标题_行${i + 1}`,
        key: 'display',
        text: ln,
        x: ax,
        y: firstBase + i * fit.size * dispLead,
        size: fit.size,
        color: accentLine ? accent : fg,
        tracking: dispTrack,
        align,
        lineHeight: fit.size * dispLead,
      })
    );
  });

  y = firstBase + (fit.lines.length - 1) * fit.size * dispLead + fit.size * 0.62;

  // 把版式锚点交给装饰层：写死坐标的装饰一定会和动态文字撞车
  dc.geom = {
    margin: M,
    footerTop: H - MB - footH,
    titleTop: firstBase - fit.size,
    titleBottom: y,
  };

  /* 副标题 */
  if (c.subtitle) {
    const subSize = T.subtitle;
    const subTrack = tr.subtitle ?? 30;
    const subLead = Math.round(subSize * (lead.subtitle ?? 1.72));
    const subW = CW * (layout.subWidth ?? 0.8);
    const lines = wrapText(c.subtitle, subSize, subW, subTrack).slice(0, 4);
    if (lines.length) {
      y += subSize * 0.8;
      lines.forEach((ln, i) => {
        dc.out.push(
          mkText(dc, {
            name: `副标题_行${i + 1}`,
            key: 'body',
            text: ln,
            x: ax,
            y: y + i * subLead,
            size: subSize,
            color: muted,
            tracking: subTrack,
            align,
            lineHeight: subLead,
          })
        );
      });
      y += (lines.length - 1) * subLead;
      if (dc.geom) dc.geom.subtitleBottom = y;
    }
  }

  /* 要点列表：只在真有空间时画，否则让位给底部信息 */
  if (Array.isArray(c.items) && c.items.length) {
    const itemSize = T.body;
    const iLead = Math.round(itemSize * 2.05);
    const listTop = y + itemSize * (cfg.gapScale ?? 1) * 1.8;
    const listBottom = listTop + (Math.min(c.items.length, 5) - 1) * iLead;
    if (listBottom < H - MB - footH - itemSize * 1.2) {
      c.items.slice(0, 5).forEach((it, i) => {
        dc.out.push(
          mkText(dc, {
            name: `要点_${i + 1}`,
            key: 'body',
            text: it,
            x: ax,
            y: listTop + i * iLead,
            size: itemSize,
            color: fg,
            tracking: tr.body ?? 20,
            align,
          })
        );
      });
      y = listBottom;
    }
  }

  dc.geom.contentBottom = y;
  composeFooter(dc, ax, align);
}

/* ══════════════════════════════════════════════════════════
   横版：左右分栏
   ══════════════════════════════════════════════════════════ */

function composeLandscape(dc) {
  const { W, H, M, CW, T, content: c, tr, lead, layout } = dc;
  const side = layout.side || 'left';
  // 有主视觉时严格分栏；没图时把文字列放宽，否则右半边会空得像漏了东西
  const hasImg = !!dc.content.bg;
  const colW = CW * (hasImg ? (layout.columnWidth ?? 0.46) : (layout.noImgWidth ?? 0.8));
  const tx = side === 'left' ? M : W - M - colW;
  const align = layout.align || 'left';
  const ax = align === 'center' ? tx + colW / 2 : align === 'right' ? tx + colW : tx;

  const fg = tok(dc, 'fg', '#ffffff');
  const accent = tok(dc, 'accent', fg);
  const muted = tok(dc, 'muted', fg);

  const dispTrack = tr.display ?? -15;
  const dispLead = lead.display ?? 1.05;

  /* 先估整块高度，再垂直居中偏上——横版的重心不能贴顶也不能居中 */
  const subSize = T.subtitle;
  const subLead = Math.round(subSize * (lead.subtitle ?? 1.7));
  const subMaxW = Math.min(colW * 0.94, CW * 0.62);
  const subLines = c.subtitle ? wrapText(c.subtitle, subSize, subMaxW, tr.subtitle ?? 30).slice(0, 3) : [];

  /* 横版的文字只占一列，按短边算出来的字号放在宽画面里会显小，这里给一档放大 */
  const baseDisplay = Math.round(T.display * (layout.landscapeScale ?? 1.24));

  let blockH = 0;
  if (c.kicker) blockH += T.kicker * 2.3;
  if (c.badge) blockH += T.micro * 3.6;
  const roughSize = baseDisplay;
  const roughLines = splitTitle(c.title, roughSize, colW, dispTrack);
  blockH += roughLines.length * roughSize * dispLead + roughSize * 0.5;
  if (subLines.length) blockH += subLines.length * subLead + subSize * 1.4;

  const top0 = M + (dc.safeTop || 0);
  const MB = M + (dc.safeBottom || 0);
  const bottom0 = H - MB - footerHeight(dc);
  const room = Math.max(0, bottom0 - top0 - blockH);
  let y = top0 + room * (layout.balance ?? 0.34);

  dc.geom = { margin: M, footerTop: bottom0 };

  if (c.badge) {
    const bSize = T.micro;
    const bTrack = tr.micro ?? 120;
    const bw = estWidth(c.badge, bSize, bTrack) + bSize * 2.2;
    const bh = Math.round(bSize * 2.3);
    dc.out.push(mkRect(dc, { name: '标签底', x: ax - (align === 'left' ? 0 : align === 'center' ? bw / 2 : bw), y, w: bw, h: bh, color: accent }));
    dc.out.push(
      mkText(dc, {
        name: '标签文字', key: 'meta', text: c.badge,
        x: ax - (align === 'left' ? 0 : align === 'center' ? bw / 2 : bw) + bw / 2,
        y: y + bSize * 1.62, size: bSize, color: onColor(accent), tracking: bTrack, align: 'center',
      })
    );
    y += bh + bSize * 1.3;
  }

  if (c.kicker) {
    dc.out.push(
      mkText(dc, {
        name: '顶部眉标', key: 'kicker',
        text: dc.style.uppercase ? String(c.kicker).toUpperCase() : c.kicker,
        x: ax, y: y + T.kicker * 0.9, size: T.kicker, color: accent,
        tracking: tr.kicker ?? 220, align,
      })
    );
    y += T.kicker * 2.3;
  }

  const availH = bottom0 - y;
  const fit = fitTitle(c.title, baseDisplay, colW, Math.max(baseDisplay, availH * 0.72), dispTrack, dispLead);
  const firstBase = y + fit.size * 0.88;

  fit.lines.forEach((ln, i) => {
    const accentLine = dc.style.titleAccent && i === fit.lines.length - 1 && fit.lines.length > 1;
    dc.out.push(
      mkText(dc, {
        name: `主标题_行${i + 1}`, key: 'display', text: ln,
        x: ax, y: firstBase + i * fit.size * dispLead,
        size: fit.size, color: accentLine ? accent : fg, tracking: dispTrack, align,
        lineHeight: fit.size * dispLead,
      })
    );
  });

  y = firstBase + (fit.lines.length - 1) * fit.size * dispLead + fit.size * 0.6;
  dc.geom.titleTop = firstBase - fit.size;
  dc.geom.titleBottom = y;

  if (subLines.length) {
    y += subSize * 0.8;
    subLines.forEach((ln, i) => {
      dc.out.push(
        mkText(dc, {
          name: `副标题_行${i + 1}`, key: 'body', text: ln,
          x: ax, y: y + i * subLead, size: subSize, color: muted,
          tracking: tr.subtitle ?? 30, align, lineHeight: subLead,
        })
      );
    });
    y += (subLines.length - 1) * subLead;
    dc.geom.subtitleBottom = y;
  }

  /* 横版的要点并成一行——竖排会吃掉本来就紧张的纵向空间 */
  if (Array.isArray(c.items) && c.items.length) {
    const itemSize = T.body;
    const sep = '   ·   ';
    let picked = c.items.slice(0, 4);
    let line = picked.join(sep);
    while (picked.length > 1 && estWidth(line, itemSize, tr.body ?? 20) > colW) {
      picked.pop();
      line = picked.join(sep);
    }
    const listTop = y + itemSize * 2.2;
    if (listTop < bottom0 - itemSize * 1.2) {
      dc.out.push(
        mkText(dc, {
          name: '要点', key: 'body', text: line, x: ax, y: listTop,
          size: itemSize, color: muted, tracking: tr.body ?? 20, align,
        })
      );
      dc.geom.contentBottom = listTop;
    }
  }

  dc.geom.contentBottom = dc.geom.contentBottom ?? y;
  composeFooter(dc, ax, align);
}

/* ══════════════════════════════════════════════════════════
   超宽：一行信息带
   ══════════════════════════════════════════════════════════ */

function composeWide(dc) {
  const { W, H, M, CW, T, content: c, tr, layout } = dc;
  const fg = tok(dc, 'fg', '#ffffff');
  const accent = tok(dc, 'accent', fg);
  const muted = tok(dc, 'muted', fg);
  const align = layout.align || 'left';
  const ax = align === 'center' ? W / 2 : align === 'right' ? W - M : M;

  const dispTrack = tr.display ?? -15;
  const title = String(c.title || '').replace(/\n/g, ' ');

  /* 只有左对齐时右侧才真有一列的位置；居中/右对齐时标题会横贯到右边，
     信息列得沉到右下角，否则必然和标题撞在一起 */
  const sideCol = align === 'left';

  /* 超宽幅标题不换行，靠字号吃掉宽度，让它横贯画面 */
  const target = CW * (layout.titleWidth ?? (sideCol ? 0.62 : 0.8));
  const byW = (T.display * target) / Math.max(1, estWidth(title, T.display, dispTrack));
  const dSize = Math.round(clamp(byW, T.title, T.display * 2.2));

  // 基线略低于画面中线：按墨迹算视觉中心，而不是按基线
  const midY = H * 0.5 + dSize * 0.34;
  // 副标离标题的间距要跟标题字号走。按 T.subtitle 算的话，标题一旦放到 200px+
  // 就会被顶到字屁股上——超宽幅标题恰恰总是 200px 起步
  const subY = Math.round(midY + dSize * 0.46);

  const MB = M + (dc.safeBottom || 0);

  dc.geom = {
    margin: M,
    footerTop: H - MB,
    titleTop: midY - dSize,
    titleBottom: c.subtitle ? subY : midY + dSize * 0.4,
    contentBottom: c.subtitle ? subY : midY + dSize * 0.4,
  };

  if (c.kicker) {
    dc.out.push(
      mkText(dc, {
        name: '顶部眉标', key: 'kicker',
        text: dc.style.uppercase ? String(c.kicker).toUpperCase() : c.kicker,
        x: ax, y: midY - dSize * 1.34, size: T.kicker, color: accent,
        tracking: tr.kicker ?? 220, align,
      })
    );
  }

  dc.out.push(
    mkText(dc, {
      name: '主标题_行1', key: 'display', text: title,
      x: ax, y: midY, size: dSize, color: fg,
      tracking: dispTrack, align, lineHeight: dSize * 1.05,
    })
  );

  if (c.subtitle) {
    dc.out.push(
      mkText(dc, {
        name: '副标题', key: 'body', text: c.subtitle,
        x: ax, y: subY, size: T.subtitle, color: muted,
        tracking: tr.subtitle ?? 30, align,
      })
    );
  }

  /* 右侧信息列：收成一列右对齐，整体对齐标题的视觉中心。
     早先是把日期和地点并成一行塞在右边——2:1 这种比例下会直接顶到标题上，
     而且品牌名被挤到最外侧，读起来像一串乱码。分行就解决了。 */
  const rW = sideCol ? Math.max(CW * 0.2, CW - target - CW * 0.06) : CW * 0.44;
  const rTrackB = tr.brand ?? 140;
  const rTrackM = tr.meta ?? 80;
  const brand = c.brand || null;
  const date = c.date || null;
  let place = c.place || null;

  const rowsOf = () => {
    const a = [];
    if (brand) a.push({ name: '品牌署名', text: brand, color: fg, track: rTrackB });
    if (date) a.push({ name: '时间', text: date, color: muted, track: rTrackM });
    if (place) a.push({ name: '地点', text: place, color: muted, track: rTrackM });
    return a;
  };
  const widest = (rs, sz) => Math.max(0, ...rs.map((r) => estWidth(r.text, sz, r.track)));

  let rSize = Math.round(T.meta * 0.92);
  let rows = rowsOf();
  // 装不下先降字号，降到下限还装不下就砍掉地点（日期比地点重要）
  for (let guard = 0; guard < 24 && rows.length; guard++) {
    if (widest(rows, rSize) <= rW) break;
    if (rSize > T.meta * 0.66) {
      rSize = Math.round(rSize * 0.94);
    } else if (place) {
      place = null;
      rows = rowsOf();
    } else if (rSize > T.meta * 0.5) {
      rSize = Math.round(rSize * 0.94);
    } else break;
  }

  if (rows.length) {
    const rLead = Math.round(rSize * 2.0);
    const blockH = (rows.length - 1) * rLead;
    let ry;
    if (sideCol) {
      const centerY = midY - dSize * 0.3;
      ry = Math.round(centerY - blockH / 2 + rSize * 0.35);
    } else {
      // 居中/右对齐：沉到右下角，末行基线压安全边距
      ry = Math.round(H - MB - rSize * 0.2 - blockH);
    }
    rows.forEach((r) => {
      dc.out.push(
        mkText(dc, {
          name: r.name, key: 'meta', text: r.text,
          x: W - M, y: ry, size: rSize, color: r.color,
          tracking: r.track, align: 'right',
        })
      );
      ry += rLead;
    });
  }
}

/* ══════════════════════════════════════════════════════════
   主入口
   ══════════════════════════════════════════════════════════ */

/** 渐变用角度描述（0=向右，90=向下），转成绝对坐标。风格里的渐变必须与尺寸无关 */
function resolveGradient(g, W, H) {
  if (!g || typeof g !== 'object' || g.type !== 'linear' || g.angle == null) return g;
  const a = (Number(g.angle) * Math.PI) / 180;
  const cx = W / 2;
  const cy = H / 2;
  const half = Math.hypot(W, H) / 2;
  return {
    type: 'linear',
    from: [cx - Math.cos(a) * half, cy - Math.sin(a) * half],
    to: [cx + Math.cos(a) * half, cy + Math.sin(a) * half],
    stops: g.stops,
  };
}

/**
 * @param {{ content?: object, style?: object, width: number, height: number, seed?: number }} o
 * @returns {object} spec
 */
export function designPoster({ content = {}, style = {}, width, height, seed, scaleAdjust = 1, bgLuma = null }) {
  const W = Math.round(Number(width) || 1080);
  const H = Math.round(Number(height) || 1440);
  const S = Math.min(W, H);

  let tokens = style.tokens || {};
  let contrastFix = false;

  /* 背景图明暗适配：风格是按纯色底设计的，用户塞进来一张深色照片时，
     深色字会整片消失。这里按图片平均亮度把字色翻过来，比事后加遮罩干净。 */
  if (bgLuma != null) {
    const fgL = luma(tokens.fg);
    if (bgLuma < 0.42 && fgL < 0.52) {
      tokens = { ...tokens, fg: '#ffffff', muted: '#b9c3cf' };
      contrastFix = true;
    } else if (bgLuma > 0.62 && fgL > 0.62) {
      tokens = { ...tokens, fg: '#111111', muted: '#555555' };
      contrastFix = true;
    }
  }

  const layout = style.layout || {};
  const M = Math.round(S * (layout.margin ?? 0.075));

  const base = typeScale(S, style);
  const T =
    scaleAdjust === 1
      ? base
      : Object.fromEntries(Object.entries(base).map(([k, v]) => [k, Math.max(6, Math.round(v * scaleAdjust))]));

  const dc = {
    W, H, S, M,
    CW: W - M * 2,
    r: W / H,
    sh: shapeOf(W, H),
    /* 装饰占掉的上下高度（电影感的宽银幕黑边就是典型）。排版必须避让，
       否则页脚最后一行的基线上会盖一条纯黑色块。 */
    safeTop: Math.round(H * (layout.safeTop ?? 0)),
    safeBottom: Math.round(H * (layout.safeBottom ?? 0)),
    T,
    content,
    style,
    tokens,
    layout,
    tr: style.tracking || {},
    lead: style.leading || {},
    out: [],
  };

  switch (dc.sh) {
    case 'tall': {
      /* 9:16 这类超长画布，内容少的时候会全部堆在上四分之一，中间一大片死区。
         先跑一遍量出内容底，再按空缺把整体下压一点——两遍成本不到 1ms。 */
      const cfg = { topPad: 0.095, gapScale: 1.28, maxTitleH: 0.66 };
      composeStacked(dc, cfg);
      const MB = M + (dc.safeBottom || 0);
      const footTop = H - MB - footerHeight(dc);
      const voidH = footTop - (dc.geom.contentBottom ?? H * 0.5);
      if (voidH > H * 0.26) {
        const extra = Math.min(voidH * 0.42, H * 0.12);
        dc.out.length = 0;
        composeStacked(dc, { ...cfg, topPadPx: extra });
      }
      break;
    }
    case 'portrait':
      composeStacked(dc, { topPad: 0.012, gapScale: 1.0, maxTitleH: 0.62 });
      break;
    case 'square':
      composeStacked(dc, { topPad: 0.018, gapScale: 1.06, maxTitleH: 0.5 });
      break;
    case 'landscape':
      composeLandscape(dc);
      break;
    default:
      composeWide(dc);
      break;
  }

  const decor = buildDecor(style.decor, { W, H, S, tokens, seed, geom: dc.geom });

  /* 横版带主视觉：文字列压在照片上，局部亮部（一道光束、一片反光）就能把正文吃掉。
     整体亮度自适应救不了这种局部情况，所以给文字列垫一层横向渐变的底衬。
     只铺文字那半边，右侧照片保持原样；独立成层，PS 里能一键关掉。
     超宽版不加——标题横贯整幅，层渐变会在大字上留一条看得见的竖边。 */
  const underlay = [];
  const leftCol = dc.sh === 'landscape' && (layout.align || 'left') === 'left';
  if (content.bg && leftCol) {
    const darkText = luma(tokens.fg) < 0.5;
    const rgb = darkText ? '255,255,255' : '0,0,0';
    const spread = 0.6;
    underlay.push({
      type: 'paint',
      name: '文字底衬',
      group: 'BG_底衬',
      ops: [
        {
          op: 'rect',
          x: 0, y: 0, w: Math.round(W * spread), h: H,
          fill: {
            type: 'linear',
            from: [0, 0],
            to: [Math.round(W * spread), 0],
            stops: [
              [0, `rgba(${rgb},0.66)`],
              [0.55, `rgba(${rgb},0.34)`],
              [1, `rgba(${rgb},0)`],
            ],
          },
        },
      ],
    });
  }

  /* 居中排版（以及竖版方图）没有「一边空出来当文字区」这回事，文字直接压在照片中央。
     上下两段渐变盖不住中段——副标常常正好落在两段之间的空档里，灰字压亮光束就看不清。
     所以在文字块背后再加一条软边压暗带：中间恒定、两头渐隐，看着像电影调色，不像色块。 */
  let scrim = style.scrim || null;
  if (content.bg && !leftCol) {
    const darkText = luma(tokens.fg) < 0.5;
    const rgb = darkText ? '255,255,255' : '0,0,0';
    const blockTop = dc.geom.titleTop ?? H * 0.2;
    const blockBot = dc.geom.contentBottom ?? H * 0.62;
    if (!style.scrim && blockBot > blockTop) {
      const padY = (blockBot - blockTop) * 0.22;
      const y0 = Math.max(0, Math.round(blockTop - padY));
      const y1 = Math.min(H, Math.round(blockBot + padY));
      underlay.push({
        type: 'paint',
        name: '文字区压暗',
        group: 'BG_底衬',
        ops: [
          {
            op: 'rect',
            x: 0, y: y0, w: W, h: y1 - y0,
            fill: {
              type: 'linear',
              from: [0, y0],
              to: [0, y1],
              stops: [
                [0, `rgba(${rgb},0)`],
                [0.2, `rgba(${rgb},0.46)`],
                [0.8, `rgba(${rgb},0.46)`],
                [1, `rgba(${rgb},0)`],
              ],
            },
          },
        ],
      });
    }
    if (!style.scrim) {
      scrim = {
        top: 0.3,
        bottom: 0.54,
        topH: 0.3,
        bottomH: 0.42,
        overall: 0.05,
        color: darkText ? 'FFFFFF' : '000000',
      };
    }
  }

  const layers = [...decor.back, ...underlay, ...dc.out, ...decor.front];

  const longEdge = Math.max(W, H);
  const dpi = Number(content.dpi) || (longEdge >= 2200 ? 300 : 72);

  return {
    name: content.name || style.name || 'poster',
    width: W,
    height: H,
    dpi,
    bgColor: resolveGradient(content.bgColor || style.bgColor, W, H) || tokens.bg,
    bg: content.bg || null,
    bgFit: content.bgFit || 'cover',
    ...(content.bgOffsetX != null ? { bgOffsetX: content.bgOffsetX } : {}),
    ...(content.bgOffsetY != null ? { bgOffsetY: content.bgOffsetY } : {}),
    ...(scrim ? { scrim } : {}),
    layers,
    _meta: {
      style: style.id || null,
      shape: dc.sh,
      margin: M,
      displaySize: dc.T.display,
      contrastFix,
      titleSize: dc.out.find((l) => l.name === '主标题_行1')?.size ?? null,
      layers: layers.length,
    },
  };
}

export { estWidth, wrapText, shapeOf, typeScale, hasCJK };
