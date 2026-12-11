/**
 * styles.mjs —— 风格预设加载器
 *
 * 风格存在 styles/*.json。每个文件是一套完整的设计语言：
 * 配色、字体搭配、字距、字号比例、构图法则、装饰配方、AI 生图提示词。
 *
 * 支持 "extends" 继承：先深合并父风格，再覆盖本文件写到的字段。
 */

import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

/**
 * 向上找含 SKILL.md 的目录作为技能根。
 * 不写死相对层级——平台只允许「根目录/二级目录/文件」，scripts/lib/ 这种三级结构会被拒；
 * 靠找 SKILL.md 定位，目录怎么挪都不挂。
 * 这里刻意不 import core.mjs：查风格表不该顺带加载 canvas 依赖。
 */
function findSkillRoot(from) {
  let d = from;
  for (let i = 0; i < 4; i++) {
    if (fs.existsSync(path.join(d, 'SKILL.md'))) return d;
    const up = path.dirname(d);
    if (up === d) break;
    d = up;
  }
  return path.dirname(from);
}

const HERE = path.dirname(fileURLToPath(import.meta.url)); // scripts
const STYLE_DIR = path.join(findSkillRoot(HERE), 'styles');

/** 数组整体替换，对象深合并 */
function merge(base, over) {
  if (Array.isArray(over)) return over.slice();
  if (over && typeof over === 'object') {
    const out = { ...(base && typeof base === 'object' && !Array.isArray(base) ? base : {}) };
    for (const [k, v] of Object.entries(over)) {
      out[k] = v && typeof v === 'object' && !Array.isArray(v) ? merge(out[k], v) : Array.isArray(v) ? v.slice() : v;
    }
    return out;
  }
  return over;
}

let cache = null;

function readAll() {
  let files = [];
  try {
    files = fs.readdirSync(STYLE_DIR).filter((f) => f.endsWith('.json'));
  } catch {
    return [];
  }
  const raw = new Map();
  for (const f of files) {
    try {
      const s = JSON.parse(fs.readFileSync(path.join(STYLE_DIR, f), 'utf8').replace(/^\uFEFF/, ''));
      if (s && s.id) raw.set(s.id, s);
    } catch {
      // 单个风格文件坏了不该拖垮全部
    }
  }
  // 解继承，最多 5 层，防环
  const done = new Map();
  const solving = new Set();
  const solve = (id, depth = 0) => {
    if (done.has(id)) return done.get(id);
    const s = raw.get(id);
    if (!s || depth > 5) return s || null;
    if (solving.has(id)) return s; // 环，直接返回自身
    solving.add(id);
    let out = s;
    if (s.extends && raw.has(s.extends)) {
      const parent = solve(s.extends, depth + 1);
      out = merge(parent, s);
      out.extends = s.extends;
    }
    solving.delete(id);
    done.set(id, out);
    return out;
  };
  return [...raw.keys()].map((id) => solve(id)).filter(Boolean);
}

export function allStyles() {
  if (!cache) cache = readAll();
  return cache;
}

export function styleIds() {
  return allStyles().map((s) => s.id);
}

const norm = (s) => String(s || '').trim().toLowerCase().replace(/[\s_\-/]+/g, '');

/**
 * 按 id / 中文名 / 英文名 / 别名 / 标签 / 场景描述 找风格。
 * 用户说「科技风」「赛博」「高端」都能落到具体预设上。
 */
export function findStyle(query) {
  const list = allStyles();
  const q = norm(query);
  if (!q) return null;

  const exact = list.find((s) => norm(s.id) === q || norm(s.name) === q || norm(s.nameEn) === q);
  if (exact) return exact;

  const alias = list.find((s) => (s.aliases || []).some((a) => norm(a) === q));
  if (alias) return alias;

  const partial = list.find(
    (s) =>
      norm(s.name).includes(q) ||
      norm(s.nameEn).includes(q) ||
      (s.aliases || []).some((a) => norm(a).includes(q) || q.includes(norm(a)))
  );
  if (partial) return partial;

  // 最后按场景/标签找，用于「我要个招商用的」「展会海报」这种描述
  return (
    list.find(
      (s) =>
        (s.tags || []).some((t) => norm(t).includes(q) || q.includes(norm(t))) ||
        (s.scenes || []).some((t) => norm(t).includes(q) || q.includes(norm(t)))
    ) || null
  );
}

/** 给 CLI 用的速查表 */
export function styleTable() {
  return allStyles().map((s) => ({
    id: s.id,
    name: s.name,
    nameEn: s.nameEn,
    tags: s.tags || [],
    needsImage: !!s.needsImage,
    desc: s.desc || '',
  }));
}
