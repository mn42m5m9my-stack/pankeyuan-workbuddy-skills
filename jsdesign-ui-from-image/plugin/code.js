/**
 * 图转UI · 小程序改版  —  Figma 插件主脚本
 * 读取 spec（图层树 JSON），在画布上还原为原生可编辑图层。
 *
 * 兼容说明：即时设计兼容 Figma 插件 API，但全局对象名不同（figma / jsDesign）。
 * 本引擎运行时自动检测宿主，无需手动配置；平台差异（字体列表、图片路线）自动分流。
 *
 * 设计原则：
 *  1. 全部用原生图层（Frame / Rectangle / Text / Ellipse / Vector），不做位图拼贴
 *  2. 文本是真文本层，字体逐级回退，缺字体不报错
 *  3. 单个节点失败不影响整页，错误统一汇总上报
 *  4. 纯 ES5 语法，避免沙箱引擎差异
 */

// 优先认即时设计专有的 jsDesign：某些兼容实现会同时暴露 figma 别名，
// 若先判 figma 会误走 Figma 的字体/图片路线。
var HAS_JSD = typeof jsDesign !== "undefined";
var IS_FIGMA = !HAS_JSD && typeof figma !== "undefined";
var API = HAS_JSD ? jsDesign : (IS_FIGMA ? figma : null);
var TARGET_PLATFORM = IS_FIGMA ? "figma" : "jsdesign";

API.showUI(__html__, { width: 360, height: 520 });

// 启动自检：把关键 API 的可用性报给面板，图片出不来时一眼能定位
(function probeApi() {
  var caps = {};
  var names = ["base64Decode", "createImage", "createImageAsync", "createNodeFromSvg", "loadFontAsync", "listAvailableFontsAsync"];
  for (var i = 0; i < names.length; i++) {
    caps[names[i]] = !!(API && typeof API[names[i]] === "function");
  }
  caps.platform = TARGET_PLATFORM;
  try {
    API.ui.postMessage({ type: "caps", caps: caps });
  } catch (e) {}
})();

/* ------------------------------------------------------------------ */
/* 常量                                                                */
/* ------------------------------------------------------------------ */

var PAGE_GAP = 120; // 多页横向排布时页与页的间距（px）

// 字重 -> 常见字体样式名（Figma web 字体样式名，注意 "Semi Bold" 带空格）
var WEIGHT_STYLES = {
  100: ["Thin", "Extra Light", "Light", "Regular"],
  200: ["Extra Light", "Light", "Regular"],
  300: ["Light", "Regular"],
  400: ["Regular", "Normal"],
  500: ["Medium", "Regular"],
  600: ["Semi Bold", "Medium", "Bold", "Regular"],
  700: ["Bold", "Semi Bold", "Regular"],
  800: ["Extra Bold", "Heavy", "Bold", "Regular"],
  900: ["Black", "Extra Bold", "Heavy", "Bold", "Regular"]
};

// Figma 可用 web 字体（loadFontAsync 只认这些，中文会由 Figma 内置回退渲染）
// 即时设计用中文字体列表（见下方 getFontFamilies）
var FIGMA_FONTS = [
  "Inter",
  "Roboto",
  "Source Sans Pro",
  "Lato",
  "Open Sans",
  "Work Sans",
  "Helvetica",
  "Arial"
];

var JSD_FONTS = [
  "PingFang SC",
  "HarmonyOS Sans SC",
  "Source Han Sans SC",
  "Noto Sans SC",
  "Microsoft YaHei",
  "Arial"
];

function getFontFamilies(custom) {
  var base = TARGET_PLATFORM === "jsdesign" ? JSD_FONTS : FIGMA_FONTS;
  return custom ? [custom].concat(base) : base.slice();
}

/* ------------------------------------------------------------------ */
/* 图标库（lucide 风格 24x24 stroke 图标，MIT）                          */
/* ------------------------------------------------------------------ */

var ICONS = {
  search: '<circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/>',
  home: '<path d="m3 9 9-7 9 7v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/><polyline points="9 22 9 12 15 12 15 22"/>',
  user: '<path d="M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/>',
  cart: '<circle cx="8" cy="21" r="1"/><circle cx="19" cy="21" r="1"/><path d="M2.05 2.05h2l2.66 12.42a2 2 0 0 0 2 1.58h9.78a2 2 0 0 0 1.95-1.57l1.65-7.43H5.12"/>',
  arrowLeft: '<path d="m15 18-6-6 6-6"/>',
  arrowRight: '<path d="m9 18 6-6-6-6"/>',
  arrowUp: '<path d="m18 15-6-6-6 6"/>',
  arrowDown: '<path d="m6 9 6 6 6-6"/>',
  chevronRight: '<path d="m9 18 6-6-6-6"/>',
  plus: '<path d="M5 12h14"/><path d="M12 5v14"/>',
  minus: '<path d="M5 12h14"/>',
  close: '<path d="M18 6 6 18"/><path d="m6 6 12 12"/>',
  check: '<path d="M20 6 9 17l-5-5"/>',
  star: '<polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/>',
  heart: '<path d="M19 14c1.49-1.46 3-3.21 3-5.5A5.5 5.5 0 0 0 16.5 3c-1.76 0-3 .5-4.5 2-1.5-1.5-2.74-2-4.5-2A5.5 5.5 0 0 0 2 8.5c0 2.3 1.5 4.05 3 5.5l7 7Z"/>',
  share: '<circle cx="18" cy="5" r="3"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="19" r="3"/><line x1="8.59" y1="13.51" x2="15.42" y2="17.49"/><line x1="15.41" y1="6.51" x2="8.59" y2="10.49"/>',
  location: '<path d="M20 10c0 6-8 12-8 12s-8-6-8-12a8 8 0 0 1 16 0Z"/><circle cx="12" cy="10" r="3"/>',
  phone: '<path d="M22 16.92v3a2 2 0 0 1-2.18 2 19.79 19.79 0 0 1-8.63-3.07 19.5 19.5 0 0 1-6-6 19.79 19.79 0 0 1-3.07-8.67A2 2 0 0 1 4.11 2h3a2 2 0 0 1 2 1.72 12.84 12.84 0 0 0 .7 2.81 2 2 0 0 1-.45 2.11L8.09 9.91a16 16 0 0 0 6 6l1.27-1.27a2 2 0 0 1 2.11-.45 12.84 12.84 0 0 0 2.81.7A2 2 0 0 1 22 16.92z"/>',
  camera: '<path d="M14.5 4h-5L7 7H4a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V9a2 2 0 0 0-2-2h-3l-2.5-3z"/><circle cx="12" cy="13" r="3"/>',
  filter: '<polygon points="22 3 2 3 10 12.46 10 19 14 21 14 12.46 22 3"/>',
  menu: '<line x1="4" y1="12" x2="20" y2="12"/><line x1="4" y1="6" x2="20" y2="6"/><line x1="4" y1="18" x2="20" y2="18"/>',
  bell: '<path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9"/><path d="M10.3 21a1.94 1.94 0 0 0 3.4 0"/>',
  clock: '<circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/>',
  more: '<circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/><circle cx="5" cy="12" r="1"/>',
  refresh: '<path d="M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8"/><path d="M21 3v5h-5"/><path d="M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16"/><path d="M8 16H3v5"/>',
  trash: '<path d="M3 6h18"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6"/><path d="M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/>',
  edit: '<path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"/><path d="M18.5 2.5a2.12 2.12 0 0 1 3 3L12 15l-4 1 1-4Z"/>',
  download: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/>',
  calendar: '<rect x="3" y="4" width="18" height="18" rx="2" ry="2"/><line x1="16" y1="2" x2="16" y2="6"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/>',
  coupon: '<path d="M2 9a3 3 0 0 1 0 6v2a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-2a3 3 0 0 1 0-6V7a2 2 0 0 0-2-2H4a2 2 0 0 0-2 2Z"/><path d="M13 5v2"/><path d="M13 17v2"/><path d="M13 11v2"/>',
  gift: '<rect x="3" y="8" width="18" height="4" rx="1"/><path d="M12 8v13"/><path d="M19 12v7a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2v-7"/><path d="M7.5 8a2.5 2.5 0 0 1 0-5A4.8 8 0 0 1 12 8a4.8 8 0 0 1 4.5-5 2.5 2.5 0 0 1 0 5"/>',
  wallet: '<path d="M19 7V4a1 1 0 0 0-1-1H5a2 2 0 0 0 0 4h15a1 1 0 0 1 1 1v4h-3a2 2 0 0 0 0 4h3a1 1 0 0 0 1-1v-2a1 1 0 0 0-1-1"/><path d="M3 5v14a2 2 0 0 0 2 2h15a1 1 0 0 0 1-1v-4"/>',
  service: '<path d="M3 18a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h5a4 4 0 0 1 4 4 4 4 0 0 1 4-4h5a1 1 0 0 1 1 1v13a1 1 0 0 1-1 1h-6a3 3 0 0 0-3 3 3 3 0 0 0-3-3z"/>',
  scan: '<path d="M3 7V5a2 2 0 0 1 2-2h2"/><path d="M17 3h2a2 2 0 0 1 2 2v2"/><path d="M21 17v2a2 2 0 0 1-2 2h-2"/><path d="M7 21H5a2 2 0 0 1-2-2v-2"/>',
  play: '<polygon points="6 3 20 12 6 21 6 3"/>',
  dot: '<circle cx="12" cy="12" r="9"/>',
  sprout: '<path d="M7 20h10"/><path d="M12 20c0-4.5 2.2-7.4 6.5-8.4-.9 4.3-3.3 6.9-6.5 8.4z"/><path d="M12 20c0-3.4-1.7-6.2-5.4-7.8.1 4.3 2.3 6.6 5.4 7.8z"/>',
  leaf: '<path d="M11 20A7 7 0 0 1 9.8 6.1C15.5 5 17 4.5 19 2c1 2 2 4.2 2 8 0 5.5-4.8 10-10 10Z"/><path d="M2 21c0-3 1.9-5.4 5.1-6C9.5 14.5 12 13 13 12"/>',
  coffee: '<path d="M10 2v2"/><path d="M14 2v2"/><path d="M16 8a1 1 0 0 1 1 1v8a4 4 0 0 1-4 4H7a4 4 0 0 1-4-4V9a1 1 0 0 1 1-1h14a4 4 0 1 1 0 8h-1"/><path d="M6 2v2"/>',
  compass: '<circle cx="12" cy="12" r="10"/><polygon points="16.2 7.8 14.1 14.1 7.8 16.2 9.9 9.9 16.2 7.8"/>',
  users: '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.9"/><path d="M16 3.1a4 4 0 0 1 0 7.8"/>',
  bag: '<path d="M6 2 3 6v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V6l-3-4Z"/><path d="M3 6h18"/><path d="M16 10a4 4 0 0 1-8 0"/>',
  crown: '<path d="M2 8l4.5 3L12 4l5.5 7L22 8l-2 9H4L2 8z"/><path d="M4 17h16"/>',
  info: '<circle cx="12" cy="12" r="10"/><path d="M12 16v-4"/><path d="M12 8h.01"/>',
  bean: '<ellipse cx="12" cy="12" rx="7" ry="9" transform="rotate(35 12 12)"/><path d="M9 6.5c2.5 3 2.5 8 0 11"/>',
  giftcard: '<rect x="2" y="6" width="20" height="13" rx="2"/><path d="M2 11h20"/>'
};

/* ------------------------------------------------------------------ */
/* base64 解码（自己实现，不依赖平台 API）                              */
/* ------------------------------------------------------------------ */

var B64_CHARS = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";

function b64ToBytes(input) {
  var clean = String(input || "").replace(/^data:[^;]*;base64,/, "").replace(/[^A-Za-z0-9+/=]/g, "");
  var len = clean.length;
  if (!len) return new Uint8Array(0);
  var pad = 0;
  if (clean.charAt(len - 1) === "=") pad++;
  if (clean.charAt(len - 2) === "=") pad++;
  var bytes = new Uint8Array(Math.max(0, Math.floor(len * 3 / 4) - pad));
  var p = 0;
  for (var i = 0; i < len; i += 4) {
    var a = B64_CHARS.indexOf(clean.charAt(i));
    var b = B64_CHARS.indexOf(clean.charAt(i + 1));
    var c = B64_CHARS.indexOf(clean.charAt(i + 2));
    var d = B64_CHARS.indexOf(clean.charAt(i + 3));
    if (a < 0) a = 0;
    if (b < 0) b = 0;
    if (c < 0) c = 0;
    if (d < 0) d = 0;
    if (p < bytes.length) bytes[p++] = (a << 2) | (b >> 4);
    if (p < bytes.length) bytes[p++] = ((b & 15) << 4) | (c >> 2);
    if (p < bytes.length) bytes[p++] = ((c & 3) << 6) | d;
  }
  return bytes;
}

/* ------------------------------------------------------------------ */
/* 工具函数                                                            */
/* ------------------------------------------------------------------ */

var errors = [];
var usedFonts = {};

function pushError(scope, err) {
  var msg = (err && err.message) ? err.message : String(err);
  errors.push({ scope: scope, message: msg });
}

/** #RGB / #RRGGBB / #RRGGBBAA -> {r,g,b} + a */
function parseColor(input) {
  var hex = String(input || "#000000").trim();
  if (hex.charAt(0) === "#") hex = hex.substring(1);
  if (hex.length === 3) {
    hex = hex.charAt(0) + hex.charAt(0) + hex.charAt(1) + hex.charAt(1) + hex.charAt(2) + hex.charAt(2);
  }
  var r = parseInt(hex.substring(0, 2), 16) / 255;
  var g = parseInt(hex.substring(2, 4), 16) / 255;
  var b = parseInt(hex.substring(4, 6), 16) / 255;
  var a = hex.length >= 8 ? parseInt(hex.substring(6, 8), 16) / 255 : 1;
  if (isNaN(r) || isNaN(g) || isNaN(b)) return { r: 0, g: 0, b: 0, a: 1 };
  return { r: r, g: g, b: b, a: a };
}

/**
 * 绕中心旋转的仿射矩阵，用于渐变方向。
 * 入参是「Figma 角度」：0=左→右，90=上→下（顺时针）。
 * spec 里写的是 CSS 角度语义，调用前减 90 换算：0=上→下，90=左→右，135=左上→右下。
 */
function rotateMatrix(deg) {
  var rad = (deg || 0) * Math.PI / 180;
  var c = Math.cos(rad);
  var s = Math.sin(rad);
  // 默认渐变轴为左->右，绕 (0.5,0.5) 旋转
  var a = c, b = s, cc = -s, d = c;
  var e = 0.5 - (a * 0.5 + cc * 0.5);
  var f = 0.5 - (b * 0.5 + d * 0.5);
  return [[a, cc, e], [b, d, f]];
}

/** spec.fill -> Paint[] */
function toPaints(fill) {
  if (!fill) return [];
  if (typeof fill === "string") {
    var c = parseColor(fill);
    return [{ type: "SOLID", color: { r: c.r, g: c.g, b: c.b }, opacity: c.a }];
  }
  if (Array.isArray(fill)) {
    var out = [];
    for (var i = 0; i < fill.length; i++) out = out.concat(toPaints(fill[i]));
    return out;
  }
  if (fill.type === "gradient") {
    var stops = [];
    var list = fill.stops || [];
    for (var s = 0; s < list.length; s++) {
      var col = parseColor(list[s].color);
      stops.push({ position: typeof list[s].at === "number" ? list[s].at : 0, color: { r: col.r, g: col.g, b: col.b, a: col.a } });
    }
    if (!stops.length) return [];
    return [{
      type: "GRADIENT_LINEAR",
      // spec 用 CSS 角度语义（0=向上，90=向右），Figma 是 0=向右，故减 90
      gradientTransform: rotateMatrix((typeof fill.angle === "number" ? fill.angle : 180) - 90),
      gradientStops: stops
    }];
  }
  if (fill.type === "solid") return toPaints(fill.color);
  return [];
}

/** spec.shadow -> Effect[] */
function toEffects(shadow) {
  if (!shadow) return [];
  var list = Array.isArray(shadow) ? shadow : [shadow];
  var out = [];
  for (var i = 0; i < list.length; i++) {
    var sh = list[i];
    if (!sh) continue;
    var c = parseColor(sh.color || "#00000026");
    out.push({
      type: "DROP_SHADOW",
      color: { r: c.r, g: c.g, b: c.b, a: c.a },
      offset: { x: sh.x || 0, y: sh.y || 0 },
      radius: typeof sh.blur === "number" ? sh.blur : 8,
      spread: sh.spread || 0,
      visible: true,
      blendMode: "NORMAL"
    });
  }
  return out;
}

/** 逐级尝试字体，返回可用的 FontName */
function ensureFont(family, weight, done) {
  var w = Math.round((weight || 400) / 100) * 100;
  if (w < 100) w = 100;
  if (w > 900) w = 900;
  var styles = WEIGHT_STYLES[w] || WEIGHT_STYLES[400];
  var families = getFontFamilies(family);
  var candidates = [];
  for (var f = 0; f < families.length; f++) {
    for (var s = 0; s < styles.length; s++) {
      candidates.push({ family: families[f], style: styles[s] });
    }
  }
  var idx = 0;
  function tryNext() {
    if (idx >= candidates.length) {
      done({ family: "Arial", style: "Regular" });
      return;
    }
    var cand = candidates[idx++];
    var key = cand.family + "|" + cand.style;
    if (usedFonts[key] === false) return tryNext();
    API.loadFontAsync(cand).then(function () {
      usedFonts[key] = true;
      done(cand);
    }).catch(function () {
      usedFonts[key] = false;
      tryNext();
    });
  }
  tryNext();
}

function applyGeometry(node, n) {
  node.x = n.x || 0;
  node.y = n.y || 0;
  if (typeof n.w === "number" && typeof n.h === "number") {
    if (typeof node.resizeWithoutConstraints === "function") {
      node.resizeWithoutConstraints(n.w, n.h);
    } else if (typeof node.resize === "function") {
      node.resize(n.w, n.h);
    }
  }
  if (n.opacity !== undefined) node.opacity = n.opacity;
  if (n.visible === false) node.visible = false;
  if (n.locked) { try { node.locked = true; } catch (eLk) {} }
  if (n.rotation) node.rotation = n.rotation;
}

function applyRadius(node, n) {
  if (typeof n.radius === "number") {
    node.cornerRadius = n.radius;
  } else if (typeof n.radius === "string") {
    // 胶囊形
    node.cornerRadius = n.radius === "full" ? Math.min(n.w || 0, n.h || 0) / 2 : 0;
  } else if (n.radius && typeof n.radius === "object") {
    if (typeof n.radius.tl === "number") node.topLeftRadius = n.radius.tl;
    if (typeof n.radius.tr === "number") node.topRightRadius = n.radius.tr;
    if (typeof n.radius.bl === "number") node.bottomLeftRadius = n.radius.bl;
    if (typeof n.radius.br === "number") node.bottomRightRadius = n.radius.br;
  }
}

function applyBorder(node, n) {
  if (!n.stroke) return;
  var c = parseColor(n.stroke.color || "#E5E6EB");
  node.strokes = [{ type: "SOLID", color: { r: c.r, g: c.g, b: c.b }, opacity: c.a }];
  node.strokeWeight = typeof n.stroke.width === "number" ? n.stroke.width : 1;
  node.strokeAlign = n.stroke.align || "INSIDE";
  if (Array.isArray(n.stroke.dash)) node.dashPattern = n.stroke.dash;
}

/* ------------------------------------------------------------------ */
/* 节点构建                                                            */
/* ------------------------------------------------------------------ */

function buildRect(n, parent) {
  var node = API.createRectangle();
  node.name = n.name || "矩形";
  parent.appendChild(node);
  applyGeometry(node, n);
  applyRadius(node, n);
  node.fills = toPaints(n.fill);
  applyBorder(node, n);
  if (n.shadow) node.effects = toEffects(n.shadow);
  return node;
}

function buildEllipse(n, parent) {
  var node = API.createEllipse();
  node.name = n.name || "圆形";
  parent.appendChild(node);
  applyGeometry(node, n);
  node.fills = toPaints(n.fill);
  applyBorder(node, n);
  if (n.shadow) node.effects = toEffects(n.shadow);
  return node;
}

function buildLine(n, parent) {
  var node = API.createRectangle();
  node.name = n.name || "分割线";
  parent.appendChild(node);
  var thickness = n.h || 1;
  node.resizeWithoutConstraints(n.w || 100, thickness);
  node.x = n.x || 0;
  node.y = n.y || 0;
  node.cornerRadius = n.radius || 0;
  var c = parseColor(n.color || "#E5E6EB");
  node.fills = [{ type: "SOLID", color: { r: c.r, g: c.g, b: c.b }, opacity: c.a }];
  return node;
}

function buildIcon(n, parent, done) {
  var color = n.color || "#1D2129";
  var sw = n.strokeWidth || 2;
  var svg;
  if (n.svg) {
    svg = n.svg;
  } else {
    var body = ICONS[n.icon] || ICONS.dot;
    // 关键：stroke/fill 必须写到「每个图元」上。放在根 <svg> 上时，
    // 部分渲染器不会继承，结果就是空图层——图标"消失"。
    var attrs = ' fill="none" stroke="' + color + '" stroke-width="' + sw +
      '" stroke-linecap="round" stroke-linejoin="round"';
    var painted = body.replace(/<(path|circle|line|polyline|polygon|rect|ellipse)([\s\/>])/g,
      "<$1" + attrs + "$2");
    svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="24" height="24">' +
      painted + "</svg>";
  }
  var holder;
  try {
    holder = API.createNodeFromSvg(svg);
  } catch (e) {
    pushError(n.name || "icon", e);
    // 降级为灰色方块
    var ph = API.createRectangle();
    ph.name = (n.name || "图标") + "(降级)";
    parent.appendChild(ph);
    applyGeometry(ph, n);
    ph.fills = [{ type: "SOLID", color: parseColor("#E5E6EB") }];
    done(ph);
    return;
  }
  holder.name = n.name || "图标";
  parent.appendChild(holder);
  var targetW = n.w || 24;
  var targetH = n.h || 24;
  // 直接 resize 到目标尺寸：rescale 依赖原始 bounds，SVG 解析出的尺寸经常不可靠
  try {
    if (typeof holder.resize === "function") holder.resize(targetW, targetH);
    if (typeof holder.resizeWithoutConstraints === "function") {
      holder.resizeWithoutConstraints(targetW, targetH);
    }
  } catch (e2) {
    pushError((n.name || "图标") + "(resize)", e2);
  }
  holder.x = n.x || 0;
  holder.y = n.y || 0;
  if (typeof n.opacity === "number") holder.opacity = n.opacity;
  done(holder);
}

function buildText(n, parent, done) {
  var node = API.createText();
  node.name = n.name || (n.text || "文本").substring(0, 12);
  parent.appendChild(node);
  var size = n.size || 28;
  ensureFont(n.fontFamily, n.weight, function (font) {
    try {
      node.fontName = font;
      node.fontSize = size;
      if (typeof n.letterSpacing === "number" && n.letterSpacing !== 0) {
        node.letterSpacing = { unit: "PIXELS", value: n.letterSpacing };
      }
      if (n.lineHeight) {
        var lh = n.lineHeight;
        node.lineHeight = (typeof lh === "number" && lh <= 3)
          ? { unit: "PERCENT", value: Math.round(lh * 100) }
          : { unit: "PIXELS", value: typeof lh === "number" ? lh : size * 1.4 };
      }
      node.characters = String(n.text === undefined ? "" : n.text);
      node.textAlignHorizontal = (n.align || "left").toUpperCase();
      if (n.alignV) node.textAlignVertical = String(n.alignV).toUpperCase();
      var auto = n.autoResize || "HEIGHT";
      node.textAutoResize = auto;
      // 宽度自适应的文本不能被 w 约束，否则会提前折行
      if (auto !== "WIDTH_AND_HEIGHT") {
        var w = typeof n.w === "number" ? n.w : 300;
        node.resize(w, typeof n.h === "number" ? n.h : size * 1.4);
      }
      node.x = n.x || 0;
      node.y = n.y || 0;
      // 文本也支持渐变填充（标题常用双色渐变），没写 fill 就退回纯色
      if (n.fill) {
        node.fills = toPaints(n.fill);
      } else {
        var c = parseColor(n.color || "#1D2129");
        node.fills = [{ type: "SOLID", color: { r: c.r, g: c.g, b: c.b }, opacity: c.a }];
      }
      if (n.textDecoration) {
        try { node.textDecoration = String(n.textDecoration).toUpperCase(); } catch (e3) {}
      }
      if (typeof n.opacity === "number") node.opacity = n.opacity;
      done(node);
    } catch (e) {
      pushError(n.name || "text", e);
      done(node);
    }
  });
}


/**
 * 内嵌图兜底：createImage(bytes) -> SVG <image> -> 返回 false 让上层走 URL
 */
function fallbackInline(n, parent, node, b64, dataUri, done, pushError) {
  var locked = false;
  try {
    if (typeof API.createImage === "function") {
      var bytes = b64ToBytes(b64);
      if (bytes.length) {
        var img = API.createImage(bytes);
        if (img && img.hash) {
          node.fills = [{ type: "IMAGE", imageHash: img.hash, scaleMode: n.fit || "FILL", rotation: 0 }];
          node.name = n.name || "图片";
          done(node);
          return;
        }
      }
    }
  } catch (eA) {
    pushError((n.name || "图片") + "(createImage)", eA);
  }
  try {
    var W = Math.max(1, Math.round(n.w || 100));
    var H = Math.max(1, Math.round(n.h || 100));
    var svgImg = '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink"' +
      ' width="' + W + '" height="' + H + '" viewBox="0 0 ' + W + " " + H + '">' +
      '<image x="0" y="0" width="' + W + '" height="' + H + '"' +
      ' preserveAspectRatio="xMidYMid slice" href="' + dataUri + '" xlink:href="' + dataUri + '"/></svg>';
    var holder = API.createNodeFromSvg(svgImg);
    if (holder) {
      holder.name = n.name || "图片";
      parent.appendChild(holder);
      try {
        if (typeof holder.resize === "function") holder.resize(W, H);
      } catch (eR) {}
      holder.x = n.x || 0;
      holder.y = n.y || 0;
      try { node.visible = false; } catch (eV) {}
      done(holder);
      return;
    }
  } catch (eB) {
    pushError((n.name || "图片") + "(SVG 内嵌)", eB);
  }
  // 都失败：把节点交回上层，让它走 URL
  done(node, false);
}

function buildImage(n, parent, done) {
  var node = API.createRectangle();
  node.name = n.name || "图片";
  parent.appendChild(node);
  applyGeometry(node, n);
  applyRadius(node, n);
  node.fills = [{ type: "SOLID", color: parseColor("#F2F3F5") }];

  // 优先用 spec 内嵌的 base64：不依赖本地服务、不受沙箱网络限制
  if (n.imgData) {
    var b64raw = String(n.imgData);
    var dataUri = b64raw.indexOf("data:") === 0 ? b64raw : "data:image/png;base64," + b64raw;
    // base64Decode 只吃纯 base64，data URI 前缀必须先剥掉
    var b64 = b64raw.replace(/^data:[^;,]*(;[^,]*)?,/, "");
    var bytes = b64ToBytes(b64raw);
    var tryBytes = function (usePlatformDecode) {
      try {
        if (typeof API.createImage === "function") {
          var raw = bytes;
          if (usePlatformDecode && typeof API.base64Decode === "function") {
            raw = API.base64Decode(b64);
          }
          if (raw && raw.length) {
            var img = API.createImage(raw);
            if (img && img.hash) {
              node.fills = [{ type: "IMAGE", imageHash: img.hash, scaleMode: n.fit || "FILL", rotation: 0 }];
              lockSize();
              if (n.shadow) node.effects = toEffects(n.shadow);
              done(node);
              return true;
            }
          }
        }
      } catch (eA) {
        pushError((n.name || "图片") + "(createImage)", eA);
      }
      return false;
    };

    // 即时设计：createImageAsync 直接吃 data URI（官方签名支持）
    // Figma：createImageAsync 只吃 URL，base64 必须走 createImage(base64Decode(b64))
    if (TARGET_PLATFORM !== "figma" && typeof API.createImageAsync === "function") {
      try {
        API.createImageAsync(dataUri).then(function (im0) {
          if (im0 && im0.hash) {
            node.fills = [{ type: "IMAGE", imageHash: im0.hash, scaleMode: n.fit || "FILL", rotation: 0 }];
            lockSize();
            if (n.shadow) node.effects = toEffects(n.shadow);
            done(node);
          } else {
            fallbackInline(n, parent, node, b64, dataUri, done, pushError);
          }
        }).catch(function (e0) {
          pushError((n.name || "图片") + "(createImageAsync)", e0);
          fallbackInline(n, parent, node, b64, dataUri, done, pushError);
        });
        return;
      } catch (e0s) {
        pushError((n.name || "图片") + "(createImageAsync 同步异常)", e0s);
      }
    }

    // 路线 A：createImage 直接吃字节（Figma 首选，原生 base64Decode 更可靠）
    if (tryBytes(TARGET_PLATFORM === "figma")) return;
    // 自实现解码器兜底
    if (tryBytes(false)) return;

    // 路线 B：createImage 不可用，改走 SVG <image>，几乎所有 SVG 解析器都认
    try {
      var W = Math.max(1, Math.round(n.w || 100));
      var H = Math.max(1, Math.round(n.h || 100));
      var uri = b64.indexOf("data:") === 0 ? b64 : "data:image/png;base64," + b64;
      var svgImg = '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink"' +
        ' width="' + W + '" height="' + H + '" viewBox="0 0 ' + W + " " + H + '">' +
        '<image x="0" y="0" width="' + W + '" height="' + H + '"' +
        ' preserveAspectRatio="xMidYMid slice"' +
        ' href="' + uri + '" xlink:href="' + uri + '"/></svg>';
      var holder = API.createNodeFromSvg(svgImg);
      holder.name = n.name || "图片";
      parent.appendChild(holder);
      try {
        holder.resize(W, H);
        if (typeof holder.resizeWithoutConstraints === "function") holder.resizeWithoutConstraints(W, H);
      } catch (eR) {}
      holder.x = n.x || 0;
      holder.y = n.y || 0;
      if (n.radius && typeof n.radius === "number") {
        try { holder.cornerRadius = n.radius; } catch (eC) {}
      }
      if (typeof n.opacity === "number") holder.opacity = n.opacity;
      // 占位的灰底矩形不要了，避免盖住 SVG
      try { node.remove(); } catch (eRm) { node.visible = false; }
      done(holder);
      return;
    } catch (eB) {
      pushError((n.name || "图片") + "(SVG 内嵌)", eB);
    }
  }
  var url = n.url;
  if (!url && state.baseUrl && n.src) {
    // 中文目录必须逐段编码，否则请求会 404
    var segs = String(n.src).replace(/^\//, "").split("/");
    for (var si = 0; si < segs.length; si++) segs[si] = encodeURIComponent(segs[si]);
    url = state.baseUrl.replace(/\/$/, "") + "/" + segs.join("/");
  }
  if (!url) {
    node.name = (n.name || "图片") + "(待替换)";
    done(node);
    return;
  }
  // 函数声明会提升，imgData 分支里的同步调用也能用（不能用 var 函数表达式）
  function lockSize() {
    // 设完 IMAGE 填充后必须再锁一次尺寸：部分渲染器会按图片原始比例改写节点宽高
    if (typeof n.w === "number" && typeof n.h === "number") {
      try {
        if (typeof node.resizeWithoutConstraints === "function") {
          node.resizeWithoutConstraints(n.w, n.h);
        } else if (typeof node.resize === "function") {
          node.resize(n.w, n.h);
        }
      } catch (e) { /* 锁不住就算了，不影响出图 */ }
    }
  }
  var finish = function (image) {
    try {
      node.fills = [{
        type: "IMAGE",
        imageHash: image.hash,
        scaleMode: n.fit || "FILL",
        rotation: 0
      }];
      lockSize();
      if (n.shadow) node.effects = toEffects(n.shadow);
    } catch (e) {
      pushError(n.name || "image", e);
    }
    done(node);
  };
  try {
    var p = API.createImageAsync(url);
    if (p && typeof p.then === "function") {
      p.then(finish).catch(function (e) {
        pushError((n.name || "图片") + " [" + url + "]", e);
        node.name = (n.name || "图片") + "(取图失败)";
        done(node);
      });
    } else {
      finish(p);
    }
  } catch (e) {
    pushError((n.name || "图片") + " [" + url + "]", e);
    done(node);
  }
}

/** 递归构建，返回 Promise */
function buildChildren(list, parent) {
  if (!list || !list.length) return Promise.resolve();
  var i = 0;
  return new Promise(function (resolve) {
    function next() {
      if (i >= list.length) { resolve(); return; }
      var n = list[i++];
      try {
        buildOne(n, parent, next);
      } catch (e) {
        pushError(n && n.name ? n.name : "unknown", e);
        next();
      }
    }
    next();
  });
}

function buildOne(n, parent, done) {
  if (!n || !n.type) { done(); return; }
  var t = String(n.type).toLowerCase();
  if (t === "rect" || t === "rectangle") {
    var r = buildRect(n, parent);
    buildChildren(n.children, r).then(function () { done(); });
    return;
  }
  if (t === "frame" || t === "group") {
    var f = API.createFrame();
    f.name = n.name || "分组";
    parent.appendChild(f);
    applyGeometry(f, n);
    f.clipsContent = n.clip !== false;
    if (n.fill) f.fills = toPaints(n.fill);
    else f.fills = [];
    applyRadius(f, n);
    applyBorder(f, n);
    if (n.shadow) f.effects = toEffects(n.shadow);
    buildChildren(n.children, f).then(function () { done(); });
    return;
  }
  if (t === "text") { buildText(n, parent, done); return; }
  if (t === "image") { buildImage(n, parent, done); return; }
  if (t === "icon") { buildIcon(n, parent, done); return; }
  if (t === "line") { buildLine(n, parent); done(); return; }
  if (t === "ellipse" || t === "circle") {
    var el = buildEllipse(n, parent);
    buildChildren(n.children, el).then(function () { done(); });
    return;
  }
  pushError(n.name || t, new Error("未知节点类型: " + n.type));
  done();
}

/* ------------------------------------------------------------------ */
/* 页面构建                                                            */
/* ------------------------------------------------------------------ */

var state = { baseUrl: null, builtCount: 0, originX: 0 };

function buildPage(spec, offsetX) {
  return new Promise(function (resolve) {
    var page = spec.page || {};
    var w = page.w || (spec.meta && spec.meta.canvas && spec.meta.canvas.w) || 750;
    var h = page.h || (spec.meta && spec.meta.canvas && spec.meta.canvas.h) || 1624;

    var root = API.createFrame();
    root.name = page.name || (spec.meta && spec.meta.title) || "页面";
    API.currentPage.appendChild(root);
    root.resizeWithoutConstraints(w, h);
    root.x = offsetX;
    root.y = 0;
    root.clipsContent = true;
    root.fills = page.background ? toPaints(page.background) : toPaints("#FFFFFF");

    buildChildren(page.children, root).then(function () {
      resolve(root);
    });
  });
}

function runJob(job) {
  errors = [];
  state.baseUrl = job.baseUrl || null;
  var specs = job.specs || [];
  var built = [];
  var idx = 0;
  var offsetX = 0;
  function next() {
    if (idx >= specs.length) {
      API.viewport.scrollAndZoomIntoView(built);
      var msg = "已生成 " + built.length + " 页";
      if (errors.length) msg += "，" + errors.length + " 处需要检查";
      API.notify(msg, { error: errors.length > 0 });
      var sizes = [];
      for (var bi = 0; bi < built.length; bi++) {
        sizes.push({
          name: built[bi].name,
          w: Math.round(built[bi].width),
          h: Math.round(built[bi].height),
          children: built[bi].children ? built[bi].children.length : 0
        });
      }
      API.ui.postMessage({ type: "done", count: built.length, errors: errors, sizes: sizes });
      return;
    }
    var spec = specs[idx++];
    buildPage(spec, offsetX).then(function (root) {
      built.push(root);
      offsetX = root.x + root.width + PAGE_GAP;
      next();
    }).catch(function (e) {
      pushError("page", e);
      next();
    });
  }
  next();
}

API.ui.onmessage = function (msg) {
  if (!msg || !msg.type) return;
  if (msg.type === "build") {
    runJob(msg);
  } else if (msg.type === "close") {
    API.closePlugin();
  }
};

/* 供本地 mock 测试使用（插件沙箱内 module 不存在，不会执行） */
if (typeof module !== "undefined" && module.exports) {
  module.exports = {
    parseColor: parseColor,
    b64ToBytes: b64ToBytes,
    toPaints: toPaints,
    toEffects: toEffects,
    rotateMatrix: rotateMatrix,
    buildOne: buildOne,
    buildPage: buildPage,
    runJob: runJob,
    ICONS: ICONS,
    _state: state,
    _platform: TARGET_PLATFORM,
    _isFigma: IS_FIGMA,
    _errors: function () { return errors; }
  };
}
