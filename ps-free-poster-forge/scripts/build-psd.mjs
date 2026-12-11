#!/usr/bin/env node
/**
 * build-psd.mjs — 把 JSON 排版描述编译成 ExtendScript，交给 Photoshop 执行，
 * 产出「图层可编辑」的 PSD + 一张 PNG 预览。
 *
 * 用法:
 *   node build-psd.mjs <spec.json>
 *
 * 环境变量:
 *   PS_EXE       指定 Photoshop 可执行文件路径（自动探测失败时用）
 *
 * 退出码: 0 成功 / 1 失败
 */
import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import { spawnSync } from 'node:child_process';

const PROJECT = process.cwd();
const specArg = process.argv[2];
if (!specArg) {
  console.error('用法: node build-psd.mjs <spec.json>');
  process.exit(1);
}

const specPath = path.resolve(PROJECT, specArg);
if (!fs.existsSync(specPath)) {
  console.error('找不到 spec 文件: ' + specPath);
  process.exit(1);
}
const spec = JSON.parse(fs.readFileSync(specPath, 'utf8'));

const toPosix = (p) => p.replace(/\\/g, '/');
const abs = (p) => toPosix(path.resolve(PROJECT, p));

/* ---------------- Photoshop 探测 ---------------- */

function findPhotoshop() {
  const env = process.env.PS_EXE;
  if (env && fs.existsSync(env)) return env;

  const out = [];

  if (process.platform === 'win32') {
    // 扫描各盘符下的候选父目录，再匹配 Adobe Photoshop*
    // 注意: PS 可能装在 <盘>\Program Files\Adobe Photoshop 2024\（不经过 Adobe\ 子目录）
    const parents = [
      '',
      'Program Files',
      'Program Files (x86)',
      'Adobe',
      'Program Files\\Adobe',
      'Program Files (x86)\\Adobe',
    ];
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
          continue; // 无权限或不可读
        }
        for (const name of names) {
          if (!/^Adobe Photoshop/i.test(name)) continue;
          for (const rel of ['Photoshop.exe', 'Contents\\Windows\\Photoshop.exe']) {
            const exe = path.join(dir, name, rel);
            if (fs.existsSync(exe)) out.push(exe);
          }
        }
      }
    }
  }

  if (process.platform === 'darwin') {
    const root = '/Applications';
    try {
      for (const name of fs.readdirSync(root)) {
        if (!/^Adobe Photoshop/i.test(name)) continue;
        const exe = path.join(root, name, name + '.app', 'Contents', 'MacOS', name);
        if (fs.existsSync(exe)) out.push(exe);
        const alt = path.join(root, name, 'Contents', 'MacOS', name);
        if (fs.existsSync(alt)) out.push(alt);
      }
    } catch {
      /* 忽略 */
    }
  }

  // 版本号越大越优先
  out.sort((a, b) => {
    const va = (a.match(/Photoshop[^\d]*(\d{4})/) || [, 0])[1];
    const vb = (b.match(/Photoshop[^\d]*(\d{4})/) || [, 0])[1];
    return Number(vb) - Number(va);
  });
  return out[0] || null;
}

const PS = findPhotoshop();
if (!PS) {
  console.error('未找到 Photoshop。请安装，或用环境变量 PS_EXE 指定 Photoshop.exe 路径。');
  process.exit(1);
}

/* ---------------- 路径准备 ---------------- */

const width = Number(spec.width);
const height = Number(spec.height);
const dpi = Number(spec.dpi || 300);
if (!width || !height) {
  console.error('spec 缺少 width / height');
  process.exit(1);
}
if (!spec.bg) {
  console.error('spec 缺少 bg（背景图路径）');
  process.exit(1);
}

const bgPath = abs(spec.bg);
if (!fs.existsSync(bgPath)) {
  console.error('背景图不存在: ' + bgPath);
  process.exit(1);
}

const psdOut = abs(spec.psdOut || 'output/poster.psd');
const pngOut = abs(spec.pngOut || 'output/poster.png');
fs.mkdirSync(path.dirname(psdOut), { recursive: true });
fs.mkdirSync(path.dirname(pngOut), { recursive: true });

// jsx 与日志放系统临时目录，避免污染工作目录 / 规避中文路径转义问题
const work = fs.mkdtempSync(path.join(os.tmpdir(), 'psd-build-'));
const jsxPath = path.join(work, 'task.jsx');
const logPath = toPosix(path.join(work, 'build.log'));

/* ---------------- ExtendScript 生成 ---------------- */

const esc = (s) => String(s).replace(/\\/g, '\\\\').replace(/"/g, '\\"').replace(/\r?\n/g, '\\r');

function textStmt(l) {
  const pt = ((Number(l.size) || 40) * 72 / dpi).toFixed(3);
  const justify = l.align === 'center' ? 'CENTER' : l.align === 'right' ? 'RIGHT' : 'LEFT';
  return `
  (function(){
    var L = doc.artLayers.add();
    L.kind = LayerKind.TEXT;
    var t = L.textItem;
    t.kind = TextType.POINTTEXT;
    t.contents = "${esc(l.text)}";
    t.font = "${esc(l.font)}";
    t.size = new UnitValue(${pt}, "pt");
    t.color = solidColor("${esc(l.color || 'FFFFFF')}");
    t.tracking = ${Number(l.tracking) || 0};
    t.justification = Justification.${justify};
    t.position = [new UnitValue(${Number(l.x) || 0}, "px"), new UnitValue(${Number(l.y) || 0}, "px")];
    L.name = "${esc(l.name || String(l.text).slice(0, 12))}";
    try { L.move(group, ElementPlacement.PLACEATBEGINNING); } catch (e) { log("move fail " + e.message); }
    log("text ok: ${esc(l.name || '')}");
  })();`;
}

function rectStmt(r) {
  const x = Number(r.x) || 0;
  const y = Number(r.y) || 0;
  const w = Number(r.w) || 1;
  const h = Number(r.h) || 1;
  return `
  (function(){
    var L = doc.artLayers.add();
    doc.selection.select([[${x},${y}],[${x + w},${y}],[${x + w},${y + h}],[${x},${y + h}]], SelectionType.REPLACE, 0, true);
    doc.selection.fill(solidColor("${esc(r.color || 'FFFFFF')}"), ColorBlendMode.NORMAL, 100, false);
    doc.selection.deselect();
    L.name = "${esc(r.name || '装饰线')}";
    L.opacity = ${Number(r.opacity) || 100};
    try { L.move(group, ElementPlacement.PLACEATBEGINNING); } catch (e) { log("rect move fail " + e.message); }
    log("rect ok: ${esc(r.name || '')}");
  })();`;
}

const layerJs = (spec.layers || [])
  .map((l) => (l.type === 'rect' ? rectStmt(l) : textStmt(l)))
  .join('\n');

const jsx = `#target photoshop
(function () {
  function log(s) {
    var f = new File("${logPath}");
    f.encoding = "UTF8";
    if (f.exists) { f.open("a"); } else { f.open("w"); }
    f.writeln(String(s));
    f.close();
  }
  // 注意: PS 2024 的 SolidColor.rgb.hex 赋值会抛「内部错误」，必须用 RGB 三分量
  function solidColor(hexStr) {
    var h = String(hexStr).replace("#", "");
    var c = new SolidColor();
    c.rgb.red = parseInt(h.substr(0, 2), 16);
    c.rgb.green = parseInt(h.substr(2, 2), 16);
    c.rgb.blue = parseInt(h.substr(4, 2), 16);
    return c;
  }
  try {
    app.displayDialogs = DialogModes.NO;
    app.preferences.rulerUnits = Units.PIXELS;
    app.preferences.typeUnits = TypeUnits.POINTS;

    var doc = app.documents.add(
      new UnitValue(${width}, "px"),
      new UnitValue(${height}, "px"),
      ${dpi},
      "${esc(spec.name || 'poster')}"
    );
    log("doc " + doc.width.as("px") + "x" + doc.height.as("px") + " @" + doc.resolution + "dpi");

    // 背景必须先置入，再建文字组，否则文字会被背景压住
    var d = new ActionDescriptor();
    d.putPath(charIDToTypeID("null"), new File("${bgPath}"));
    d.putEnumerated(charIDToTypeID("FTcs"), charIDToTypeID("QCSt"), charIDToTypeID("Qcsa"));
    executeAction(charIDToTypeID("Plc "), d, DialogModes.NO);
    var bg = doc.activeLayer;
    bg.name = "BG_主视觉";
    var b = bg.bounds;
    var cw = b[2].as("px") - b[0].as("px");
    var s = (${width} / cw) * 100;
    bg.resize(s, s, AnchorPosition.TOPLEFT);
    var b2 = bg.bounds;
    bg.translate(-b2[0].as("px") + ${Number(spec.bgOffsetX) || 0}, -b2[1].as("px") + ${Number(spec.bgOffsetY) || 0});
    log("bg scaled " + Math.round(s) + "%");

    var group = doc.layerSets.add();
    group.name = "排版层";
    log("group on top ok");
    ${layerJs}

    var psdOpts = new PhotoshopSaveOptions();
    psdOpts.layers = true;
    psdOpts.embedColorProfile = true;
    doc.saveAs(new File("${psdOut}"), psdOpts, false, Extension.LOWERCASE);
    log("PSD saved");

    var pngOpts = new PNGSaveOptions();
    pngOpts.compression = 6;
    doc.saveAs(new File("${pngOut}"), pngOpts, true, Extension.LOWERCASE);
    log("PNG saved");
  } catch (e) {
    log("ERROR " + e.message + " @line " + e.line);
  }
})();
`;

// ExtendScript 需要 UTF-8 BOM 才能正确识别中文
fs.writeFileSync(jsxPath, '\uFEFF' + jsx, 'utf8');

/* ---------------- 分发执行 + 轮询 ---------------- */

console.log('Photoshop : ' + PS);
console.log('spec      : ' + specPath);
console.log('jsx       : ' + jsxPath);

const r = spawnSync(PS, [jsxPath], { encoding: 'utf8', timeout: 30000 });
if (r.error && r.error.code === 'ETIMEDOUT') {
  console.log('PS 分发超时（单实例转发模式下属正常，脚本已在 PS 主进程内执行）');
}

// PS 是单实例应用，命令会立即返回，脚本异步执行 → 轮询日志直到终态
const deadline = Date.now() + 240000;
let txt = '';
let done = false;
while (Date.now() < deadline) {
  txt = fs.existsSync(logPath) ? fs.readFileSync(logPath, 'utf8') : '';
  if (/PNG saved/.test(txt)) { done = true; break; }
  if (/^ERROR/m.test(txt)) { done = true; break; }
  await new Promise((res) => setTimeout(res, 500));
}

console.log('--- 执行日志 ---');
console.log(txt.trim() || '(空 —— 脚本未产生日志，通常是 PS 未响应或脚本语法错误)');

if (done && /PNG saved/.test(txt)) {
  console.log('--- 产物 ---');
  for (const f of [psdOut, pngOut]) {
    const st = fs.statSync(f, { throwIfNoEntry: false });
    console.log((st ? (st.size / 1024 / 1024).toFixed(1) + ' MB' : 'MISSING') + '  ' + f);
  }
  console.log('OK');
  process.exit(0);
}

console.error('FAILED');
process.exit(1);
