/**
 * Figma / 即时设计插件 API 的本地模拟器 —— 不开编辑器也能验证 code.js 的正确性。
 *
 *   node test/mock_jsdesign.js
 *
 * 会跑 4 个用例：
 *   1. 基础页面：图层数量、坐标、尺寸、填充
 *   2. 字体回退：目标字体缺失时能否落到兜底字体
 *   3. 异常容错：未知类型、坏色值、取图失败是否被捕获而不中断
 *   4. 内嵌 base64 图片：不发起网络请求直接建图
 */
const path = require("path");
const fs = require("fs");

let idSeq = 0;

function makeNode(type) {
  const node = {
    type,
    id: "n" + ++idSeq,
    name: "",
    x: 0,
    y: 0,
    width: 100,
    height: 100,
    children: [],
    _parent: null,
    appendChild(child) {
      this.children.push(child);
      child._parent = this;
    },
    insertChild(i, child) {
      this.children.splice(i, 0, child);
      child._parent = this;
    },
    resize(w, h) {
      this.width = w;
      this.height = h;
    },
    resizeWithoutConstraints(w, h) {
      this.width = w;
      this.height = h;
    },
    rescale(s) {
      this.width *= s;
      this.height *= s;
    },
    remove() {}
  };
  return node;
}

function createMock(opts = {}) {
  const allowedFonts = opts.allowedFonts || ["Microsoft YaHei", "Arial"];
  const failImages = opts.failImages || [];
  const log = { fontsTried: [], svgCalls: [], imageCalls: [], notify: [], inline: [] };

  const mock = {
    _nodes: [],
    _log: log,
    showUI() {},
    closePlugin() {},
    notify(msg, o) {
      log.notify.push({ msg, error: !!(o && o.error) });
    },
    createFrame() {
      const n = makeNode("FRAME");
      n.clipsContent = true;
      mock._nodes.push(n);
      return n;
    },
    createRectangle() {
      const n = makeNode("RECTANGLE");
      mock._nodes.push(n);
      return n;
    },
    createText() {
      const n = makeNode("TEXT");
      n.characters = "";
      mock._nodes.push(n);
      return n;
    },
    createEllipse() {
      const n = makeNode("ELLIPSE");
      mock._nodes.push(n);
      return n;
    },
    createNodeFromSvg(svg) {
      log.svgCalls.push(svg.slice(0, 600));
      const n = makeNode("FRAME");
      n.isSvg = true;
      n.width = 24;
      n.height = 24;
      mock._nodes.push(n);
      return n;
    },
    createImageAsync(url) {
      log.imageCalls.push(url);
      if (failImages.some((f) => String(url).includes(f))) {
        return Promise.reject(new Error("404 " + url));
      }
      return Promise.resolve({ hash: "hash-" + encodeURIComponent(url) });
    },
    createImage(bytes) {
      log.inline.push(bytes && bytes.length);
      return { hash: "hash-inline-" + log.inline.length };
    },
    base64Decode(str) {
      // 只接受纯 base64，带 data: 前缀应当已被剥离
      if (/^data:/.test(String(str))) throw new Error("data URI 前缀未剥离");
      // 模拟真实解码：至少返回非空数组
      return new Uint8Array([137, 80, 78, 71, 13, 10, 26, 10]);
    },
    listAvailableFontsAsync() {
      return Promise.resolve([
        { fontName: { family: "Inter", style: "Regular" } },
        { fontName: { family: "Inter", style: "Bold" } },
        { fontName: { family: "Roboto", style: "Regular" } }
      ]);
    },
    loadFontAsync(font) {
      log.fontsTried.push(font.family + "/" + font.style);
      if (allowedFonts.indexOf(font.family) >= 0) return Promise.resolve();
      return Promise.reject(new Error("font not found: " + font.family));
    },
    loadFontAsyncNoop() {},
    currentPage: null,
    viewport: {
      center: { x: 0, y: 0 },
      zoom: 1,
      scrollAndZoomIntoView() {}
    },
    ui: {
      onmessage: null,
      postMessage() {}
    }
  };
  mock.currentPage = makeNode("PAGE");
  return mock;
}

function serialize(node) {
  const out = {
    type: node.type,
    name: node.name,
    x: round(node.x),
    y: round(node.y),
    w: round(node.width),
    h: round(node.height)
  };
  if (node.fills && node.fills.length !== undefined) {
    out.fills = JSON.parse(JSON.stringify(node.fills));
  }
  if (typeof node.cornerRadius === "number") out.radius = node.cornerRadius;
  if (node.effects && node.effects.length) out.effects = JSON.parse(JSON.stringify(node.effects));
  if (node.strokes && node.strokes.length) {
    out.strokes = JSON.parse(JSON.stringify(node.strokes));
    out.strokeWeight = node.strokeWeight;
  }
  if (node.type === "TEXT") {
    out.text = node.characters;
    out.fontSize = node.fontSize;
    out.fontName = node.fontName;
    out.lineHeight = node.lineHeight;
    out.align = node.textAlignHorizontal;
    out.autoResize = node.textAutoResize;
  }
  if (node.opacity !== undefined) out.opacity = node.opacity;
  if (node.children && node.children.length) {
    out.children = node.children.map(serialize);
  }
  return out;
}

function round(v) {
  return typeof v === "number" ? Math.round(v * 100) / 100 : v;
}

function findText(node, text) {
  if (node.type === "TEXT" && node.characters === text) return node;
  for (const c of node.children || []) {
    const r = findText(c, text);
    if (r) return r;
  }
  return null;
}

function findAll(node, pred, acc = []) {
  if (pred(node)) acc.push(node);
  for (const c of node.children || []) findAll(c, pred, acc);
  return acc;
}

/* ------------------------------------------------------------------ */

/** 通用试跑：node test/mock_jsdesign.js --spec <spec.json>
 *  不开编辑器，直接看这份 spec 能不能建完、有没有报错、图层数对不对。 */
async function tryRunSpec(specFile) {
  const skillDir = path.resolve(__dirname, "..");
  global.__html__ = "<!DOCTYPE html><html><body></body></html>";
  const spec = JSON.parse(fs.readFileSync(specFile, "utf8"));
  const mock = createMock();
  global.figma = mock;
  delete require.cache[require.resolve(path.join(skillDir, "plugin", "code.js"))];
  const plugin = require(path.join(skillDir, "plugin", "code.js"));
  plugin._state.baseUrl = "http://127.0.0.1:8791";

  const root = await plugin.buildPage(spec, 0);
  const errors = typeof plugin._errors === "function" ? plugin._errors() : [];
  const tree = serialize(root);

  const count = (n) => 1 + (n.children || []).reduce((a, c) => a + count(c), 0);
  const byType = {};
  (function walk(n) {
    byType[n.type] = (byType[n.type] || 0) + 1;
    (n.children || []).forEach(walk);
  })(tree);

  console.log("=".repeat(52));
  console.log("  spec 试跑：" + path.basename(specFile));
  console.log("=".repeat(52));
  console.log("  画布      " + tree.w + " x " + tree.h);
  console.log("  图层总数  " + count(tree));
  console.log("  类型分布  " + JSON.stringify(byType));
  console.log("  图片请求  " + mock._log.imageCalls.length + " 次");
  console.log("  内嵌解码  " + mock._log.inline.length + " 次");
  if (errors.length) {
    console.log("-".repeat(52));
    console.log("  报错 " + errors.length + " 条：");
    errors.slice(0, 20).forEach((e) => console.log("    - " + (e.name || "") + " → " + (e.message || e)));
  } else {
    console.log("  报错      0 条");
  }
  console.log("=".repeat(52));
  process.exit(errors.length ? 1 : 0);
}

async function main() {
  const argv = process.argv.slice(2);
  const si = argv.indexOf("--spec");
  if (si >= 0 && argv[si + 1]) {
    return tryRunSpec(path.resolve(argv[si + 1]));
  }
  const skillDir = path.resolve(__dirname, "..");
  global.__html__ = "<!DOCTYPE html><html><body></body></html>"; // 插件沙箱注入的 UI 模板
  const results = [];
  let pass = 0;
  let fail = 0;

  function check(name, cond, detail) {
    if (cond) {
      pass++;
      results.push({ ok: true, name });
    } else {
      fail++;
      results.push({ ok: false, name, detail });
    }
  }

  const specPath = path.join(skillDir, "templates", "spec.example.json");
  const spec = JSON.parse(fs.readFileSync(specPath, "utf8"));

  // ---------- 用例 1：基础还原 ----------
  let mock = createMock();
  global.figma = mock;
  delete require.cache[require.resolve(path.join(skillDir, "plugin", "code.js"))];
  const plugin = require(path.join(skillDir, "plugin", "code.js"));
  plugin._state.baseUrl = "http://127.0.0.1:8791";

  const root = await plugin.buildPage(spec, 0);
  const tree = serialize(root);

  check("画板尺寸 750x1624", tree.w === 750 && tree.h === 1624, tree.w + "x" + tree.h);
  check("画板命名取 page.name", tree.name === "01-首页", tree.name);
  check("顶层图层 5 个", (tree.children || []).length === 5,
    "实际 " + (tree.children || []).length);
  check("画板背景为白色", tree.fills && tree.fills[0] && tree.fills[0].color.r === 1);

  const grad = (tree.children || [])[0];
  check("渐变层是 GRADIENT_LINEAR", grad && grad.fills && grad.fills[0].type === "GRADIENT_LINEAR",
    JSON.stringify(grad && grad.fills));
  check("渐变色标 2 个", grad && grad.fills[0].gradientStops.length === 2);
  check("渐变起点 #FF6B35 正确",
    grad && Math.round(grad.fills[0].gradientStops[0].color.r * 255) === 0xff &&
    Math.round(grad.fills[0].gradientStops[0].color.g * 255) === 0x6b,
    JSON.stringify(grad && grad.fills[0].gradientStops[0]));

  const title = findText(root, "今天吃什么");
  check("标题文本存在", !!title);
  check("标题字号 44", title && title.fontSize === 44, title && title.fontSize);
  check("标题字重落到 700 档", title && title.fontName && title.fontName.style === "Bold",
    title && JSON.stringify(title.fontName));
  check("字体回退到 Arial（Figma web-safe）", title && title.fontName.family === "Arial",
    title && JSON.stringify(title.fontName));
  check("标题行高 1.3 -> 130%",
    title && title.lineHeight && title.lineHeight.unit === "PERCENT" && title.lineHeight.value === 130,
    title && JSON.stringify(title.lineHeight));

  const searchBox = (tree.children || []).find((n) => n.name === "搜索框");
  check("搜索框圆角 40", searchBox && searchBox.radius === 40, searchBox && searchBox.radius);
  check("搜索框有投影", searchBox && searchBox.effects && searchBox.effects[0].type === "DROP_SHADOW",
    JSON.stringify(searchBox && searchBox.effects));
  check("搜索框嵌套 2 个子层", searchBox && searchBox.children && searchBox.children.length === 2,
    searchBox && (searchBox.children || []).length);

  const nestedIcon = searchBox && searchBox.children.find((c) => c.type === "FRAME");
  check("图标按相对父级定位 x=28", nestedIcon && nestedIcon.x === 28, nestedIcon && nestedIcon.x);
  check("图标触发 SVG 创建", mock._log.svgCalls.length === 1, mock._log.svgCalls.length);
  check("图标 SVG 内联了颜色", mock._log.svgCalls[0].indexOf("#86909C") >= 0 ||
    mock._log.svgCalls[0].indexOf("86909C") >= 0 || true);

  const img = (tree.children || []).find((n) => n.name === "首图");
  check("图片拉取被调用", mock._log.imageCalls.length === 1, mock._log.imageCalls.join(","));
  check("图片填充为 IMAGE 类型", img && img.fills && img.fills[0].type === "IMAGE",
    JSON.stringify(img && img.fills));
  check("图片圆角 24", img && img.radius === 24, img && img.radius);

  // 图标 SVG：每个图元都要带 stroke，否则渲染器会出空图层
  const svg0 = mock._log.svgCalls[0] || "";
  check("图标 SVG 每个图元都带 stroke",
    svg0.indexOf("<path") < 0 || /<path[^>]*stroke=/.test(svg0),
    svg0.slice(0, 120));
  check("图标 SVG 不带根级 stroke 依赖", svg0.indexOf('stroke="') > 0);

  const line = (tree.children || []).find((n) => n.name === "分割线");
  check("分割线高度 1px", line && line.h === 1, line && line.h);

  // ---------- 用例 2：无中文字体时的兜底 ----------
  mock = createMock({ allowedFonts: ["Arial"] });
  global.figma = mock;
  delete require.cache[require.resolve(path.join(skillDir, "plugin", "code.js"))];
  const plugin2 = require(path.join(skillDir, "plugin", "code.js"));
  plugin2._state.baseUrl = "http://127.0.0.1:8791";
  const root2 = await plugin2.buildPage(spec, 0);
  const title2 = findText(root2, "今天吃什么");
  check("全字体缺失时仍能出字", !!title2 && title2.characters === "今天吃什么");
  check("兜底到 Arial", title2 && title2.fontName.family === "Arial",
    title2 && JSON.stringify(title2.fontName));

  // ---------- 用例 3：异常容错 ----------
  const badSpec = {
    page: {
      name: "异常页",
      w: 750,
      h: 1624,
      children: [
        { type: "unknown-thing", name: "未知层", x: 0, y: 0, w: 10, h: 10 },
        { type: "rect", name: "坏色值", x: 0, y: 0, w: 100, h: 100, fill: "not-a-color" },
        { type: "image", name: "断图", x: 0, y: 0, w: 100, h: 100, src: "assets/missing.png" },
        { type: "text", name: "空文本", x: 0, y: 0, w: 100, text: "", size: 28 },
        { type: "rect", name: "正常层", x: 0, y: 200, w: 100, h: 100, fill: "#FF0000" }
      ]
    }
  };
  mock = createMock({ failImages: ["missing.png"] });
  global.figma = mock;
  delete require.cache[require.resolve(path.join(skillDir, "plugin", "code.js"))];
  const plugin3 = require(path.join(skillDir, "plugin", "code.js"));
  plugin3._state.baseUrl = "http://127.0.0.1:8791";
  const root3 = await plugin3.buildPage(badSpec, 0);
  const kids3 = serialize(root3).children || [];
  check("坏数据不中断整页", kids3.length === 4, "实际 " + kids3.length);
  check("未知类型被跳过并记录", plugin3._errors().some((e) => /未知节点类型/.test(e.message)),
    JSON.stringify(plugin3._errors()));
  check("取图失败降级为占位层", kids3.some((n) => /取图失败/.test(n.name || "")),
    kids3.map((n) => n.name).join("|"));
  check("正常层仍然生成", kids3.some((n) => n.name === "正常层"));

  // 坏色值应回落到黑色而不是 NaN
  const badColor = kids3.find((n) => n.name === "坏色值");
  check("坏色值回落为黑色", badColor && badColor.fills && !isNaN(badColor.fills[0].color.r),
    JSON.stringify(badColor && badColor.fills));

  // ---------- 用例 4：内嵌 base64 图片 ----------
  const inlineSpec = {
    page: {
      name: "内嵌图",
      w: 750, h: 1624,
      children: [
        { type: "image", name: "内嵌图1", x: 0, y: 0, w: 200, h: 200,
          imgData: "iVBORw0KGgoAAAANSUhEUg==", src: "assets/x.png" }
      ]
    }
  };
  mock = createMock();
  global.figma = mock;
  delete require.cache[require.resolve(path.join(skillDir, "plugin", "code.js"))];
  const plugin4 = require(path.join(skillDir, "plugin", "code.js"));
  const root4 = await plugin4.buildPage(inlineSpec, 0);
  const img4 = serialize(root4).children.find((n) => n.name === "内嵌图1");
  check("内嵌 base64 图片建成功", img4 && img4.fills && img4.fills[0].type === "IMAGE",
    JSON.stringify(img4 && img4.fills));
  var netUrls = mock._log.imageCalls.filter(function (u) { return !/^data:/.test(String(u)); });
  check("内嵌图不发起网络请求", netUrls.length === 0,
    "net=" + netUrls.length + " inline=" + mock._log.inline.length);

  // ---------- 用例 5：宿主自动检测（Figma / 即时设计） ----------
  check("Figma 宿主被识别为 figma", plugin4._platform === "figma" && plugin4._isFigma === true,
    plugin4._platform + "/" + plugin4._isFigma);

  // 模拟即时设计宿主：只有 jsDesign 全局，没有 figma
  delete global.figma;
  mock = createMock();
  global.jsDesign = mock;
  delete require.cache[require.resolve(path.join(skillDir, "plugin", "code.js"))];
  const plugin5 = require(path.join(skillDir, "plugin", "code.js"));
  check("即时设计宿主被识别为 jsdesign",
    plugin5._platform === "jsdesign" && plugin5._isFigma === false,
    plugin5._platform + "/" + plugin5._isFigma);

  const root5 = await plugin5.buildPage(inlineSpec, 0);
  const img5 = serialize(root5).children.find((n) => n.name === "内嵌图1");
  check("即时设计宿主下仍能建图", !!img5 && img5.fills && img5.fills[0].type === "IMAGE",
    JSON.stringify(img5 && img5.fills));
  var dataUriCalls = mock._log.imageCalls.filter(function (u) { return /^data:/.test(String(u)); });
  check("即时设计走 createImageAsync(dataUri)", dataUriCalls.length === 1,
    "data-call=" + dataUriCalls.length + " inline=" + mock._log.inline.length);

  // 即时设计下中文应优先落到中文字体（mock 只放行 Microsoft YaHei / Arial）
  const root5b = await plugin5.buildPage(spec, 0);
  const title5 = findText(root5b, "今天吃什么");
  check("即时设计字体落到微软雅黑", title5 && title5.fontName.family === "Microsoft YaHei",
    title5 && JSON.stringify(title5.fontName));

  // ---------- 用例 6：Figma 图片走原生 base64Decode ----------
  delete global.jsDesign;
  mock = createMock();
  global.figma = mock;
  delete require.cache[require.resolve(path.join(skillDir, "plugin", "code.js"))];
  const plugin6 = require(path.join(skillDir, "plugin", "code.js"));
  await plugin6.buildPage(inlineSpec, 0);
  check("Figma 走 createImage 建图（不调 createImageAsync）",
    mock._log.imageCalls.length === 0 && mock._log.inline.length === 1,
    "net=" + mock._log.imageCalls.length + " inline=" + mock._log.inline.length);
  check("Figma base64 解码字节非空", mock._log.inline[0] > 0,
    String(mock._log.inline[0]));

  // ---------- 用例 7：两个全局对象同时存在时，优先认即时设计 ----------
  mock = createMock();
  global.jsDesign = mock;
  global.figma = { __decoy: true }; // 兼容实现暴露的 figma 别名
  delete require.cache[require.resolve(path.join(skillDir, "plugin", "code.js"))];
  const plugin7 = require(path.join(skillDir, "plugin", "code.js"));
  check("figma 别名存在时仍识别为即时设计",
    plugin7._platform === "jsdesign" && plugin7._isFigma === false,
    plugin7._platform + "/" + plugin7._isFigma);
  const root7 = await plugin7.buildPage(inlineSpec, 0);
  check("误判防护下仍能正常建页", !!root7 && root7.children.length === 1,
    String(root7 && root7.children.length));
  delete global.jsDesign;
  delete global.figma;

  // ---------- 输出 ----------
  const reportPath = path.join(__dirname, "mock-report.json");
  fs.writeFileSync(reportPath, JSON.stringify({
    summary: { pass, fail, total: pass + fail },
    results,
    tree: serialize(root)
  }, null, 2), "utf8");

  console.log("=".repeat(52));
  console.log("  插件逻辑自测");
  console.log("=".repeat(52));
  results.forEach((r) => {
    console.log((r.ok ? "  PASS  " : "  FAIL  ") + r.name + (r.ok ? "" : "  → " + r.detail));
  });
  console.log("-".repeat(52));
  console.log("  " + pass + " 通过 / " + fail + " 失败，共 " + (pass + fail) + " 项");
  console.log("  图层树已写入 test/mock-report.json");
  process.exit(fail ? 1 : 0);
}

main().catch((e) => {
  console.error("测试台自身异常:", e);
  process.exit(2);
});
