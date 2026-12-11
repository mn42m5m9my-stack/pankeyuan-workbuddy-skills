#!/usr/bin/env node
/**
 * gen-image.mjs — 用即梦官方 CLI 出图并下载原图（可选能力）
 *
 * 前提: 已安装 dreamina CLI 并完成 `dreamina login`。
 *       即梦 CLI 的登录态与浏览器网页登录是两套，互相独立。
 *       若本机无 CLI 或无积分，直接用宿主的内置生图工具出图即可，不影响后续出 PSD。
 *
 * 用法:
 *   node gen-image.mjs "提示词" [--ratio 3:4] [--model 5.0] [--resolution 2k] [--num 1] [--out ./assets]
 *
 * 退出码: 0 成功 / 1 失败
 */
import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import { spawnSync } from 'node:child_process';

const win = process.platform === 'win32';

/* ---------- 参数 ---------- */

const argv = process.argv.slice(2);
const opt = (name, def) => {
  const i = argv.indexOf('--' + name);
  return i >= 0 && argv[i + 1] ? argv[i + 1] : def;
};
const positional = argv.filter((a, i) => !a.startsWith('--') && !(i > 0 && argv[i - 1].startsWith('--')));
const PROMPT = positional[0] || '';

if (!PROMPT) {
  console.error('用法: node gen-image.mjs "提示词" [--ratio 3:4] [--resolution 2k] [--out ./assets]');
  process.exit(1);
}

const RATIO = opt('ratio', '3:4');
const MODEL = opt('model', '5.0');
const RES = opt('resolution', '2k');
const NUM = String(opt('num', '1'));
const OUT_DIR = path.resolve(process.cwd(), opt('out', 'assets'));

/* ---------- 定位 CLI ---------- */

function findDreamina() {
  const cands = [process.env.DREAMINA_BIN, path.join(os.homedir(), '.workbuddy', 'bin', win ? 'dreamina.exe' : 'dreamina')];
  const w = spawnSync(win ? 'where' : 'which', ['dreamina'], { encoding: 'utf8', timeout: 15000 });
  if (w.stdout) cands.push(w.stdout.split(/\r?\n/)[0].trim());
  for (const c of cands.filter(Boolean)) if (fs.existsSync(c)) return c;
  return null;
}

const BIN = findDreamina();
if (!BIN) {
  console.error('未找到 dreamina CLI。请改用宿主内置生图工具出图，或安装即梦 CLI 后重试。');
  process.exit(1);
}

const run = (args, timeout = 120000) => spawnSync(BIN, args, { encoding: 'utf8', timeout });

console.log('即梦 CLI : ' + BIN);
console.log('提示词   : ' + PROMPT.slice(0, 60) + (PROMPT.length > 60 ? '…' : ''));

/* ---------- 积分检查 ---------- */

const creditOut = run(['user_credit'], 30000).stdout || '';
let credit = null;
try {
  credit = Number(JSON.parse(creditOut).total_credit);
} catch {
  credit = null;
}
if (credit !== null) {
  console.log('当前积分 : ' + credit);
  if (credit <= 0) {
    console.error('积分为 0 或未登录。先运行 `dreamina login` 完成 OAuth 设备登录，或改用内置生图工具。');
    process.exit(1);
  }
}

/* ---------- 提交 ---------- */

const submit = run(
  [
    'text2image',
    '--prompt=' + PROMPT,
    '--ratio=' + RATIO,
    '--model_version=' + MODEL,
    '--resolution_type=' + RES,
    '--generate_num=' + NUM,
    '--poll=0',
  ],
  180000
);

const submitRaw = (submit.stdout || '') + (submit.stderr || '');
let submitJson = null;
try {
  submitJson = JSON.parse(submit.stdout || '{}');
} catch {
  /* 非 JSON 输出，走正则兜底 */
}

let submitId = submitJson && (submitJson.submit_id || submitJson.submitId || (submitJson.data && submitJson.data.submit_id));
if (!submitId) {
  const m = /"submit_id"\s*:\s*"([^"]+)"/.exec(submitRaw) || /submit_id[^a-z0-9]{1,8}([0-9a-f]{8,})/i.exec(submitRaw);
  if (m) submitId = m[1];
}
if (!submitId) {
  console.error('提交失败，未拿到 submit_id。原始输出：');
  console.error(submitRaw.trim().slice(0, 1500));
  process.exit(1);
}
console.log('submit_id: ' + submitId);

/* ---------- 轮询 + 下载 ---------- */

fs.mkdirSync(OUT_DIR, { recursive: true });

// 在任意深度的 JSON 里找图片文件路径
function deepImages(node, acc = []) {
  if (typeof node === 'string') {
    if (/\.(png|jpe?g|webp)$/i.test(node)) acc.push(node);
  } else if (Array.isArray(node)) {
    for (const v of node) deepImages(v, acc);
  } else if (node && typeof node === 'object') {
    for (const v of Object.values(node)) deepImages(v, acc);
  }
  return acc;
}

const before = new Set(fs.existsSync(OUT_DIR) ? fs.readdirSync(OUT_DIR) : []);

let finalRaw = '';
let ok = false;
for (let attempt = 1; attempt <= 60; attempt++) {
  const q = run(['query_result', '--submit_id=' + submitId, '--download_dir=' + OUT_DIR], 120000);
  finalRaw = (q.stdout || '') + (q.stderr || '');

  let j = null;
  try {
    j = JSON.parse(q.stdout || '{}');
  } catch {
    /* ignore */
  }

  const status = j ? String(j.status || j.state || (j.data && (j.data.status || j.data.state)) || '') : '';
  if (/success|succeed|done|finished/i.test(status)) {
    ok = true;
    break;
  }
  if (/fail|error|cancel/i.test(status)) {
    console.error('任务失败: ' + status + '\n' + finalRaw.trim().slice(0, 1200));
    process.exit(1);
  }
  // 没有 status 字段时，以「是否出现下载好的图片」为准
  if (!status) {
    const files = deepImages(j || {});
    if (files.length) {
      ok = true;
      break;
    }
  }
  if (attempt === 1 || attempt % 5 === 0) console.log('等待中… ' + attempt * 3 + 's');
  await new Promise((r) => setTimeout(r, 3000));
}

if (!ok) {
  console.error('轮询超时，任务可能仍在生成。可稍后手动执行：');
  console.error('  dreamina query_result --submit_id=' + submitId + ' --download_dir=' + OUT_DIR);
  console.error(finalRaw.trim().slice(0, 1000));
  process.exit(1);
}

// 优先用输出里给出的路径，其次用目录差异判断新文件
const saved = [];
let j = null;
try {
  j = JSON.parse(finalRaw);
} catch {
  /* ignore */
}
for (const p of j ? deepImages(j) : []) {
  if (fs.existsSync(p)) saved.push(p);
  else {
    const local = path.join(OUT_DIR, path.basename(p));
    if (fs.existsSync(local)) saved.push(local);
  }
}
if (!saved.length) {
  for (const f of fs.readdirSync(OUT_DIR)) {
    if (before.has(f)) continue;
    saved.push(path.join(OUT_DIR, f));
  }
}

if (!saved.length) {
  console.error('任务已完成但未找到下载文件。原始输出：');
  console.error(finalRaw.trim().slice(0, 1200));
  process.exit(1);
}

console.log('--- 产物 ---');
for (const f of saved) console.log(f);
console.log('OK');
