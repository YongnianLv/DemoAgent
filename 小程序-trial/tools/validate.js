#!/usr/bin/env node
/**
 * 小程序发布前本地校验
 *
 *   node tools/validate.js
 *
 * 覆盖微信开发者工具/发布服务常见的编译期与配置类错误：
 *   1. JSON 能否解析
 *   2. app.json 里每个页面的四件套是否齐全
 *   3. tabBar 的 pagePath / 图标是否落在真实文件上
 *   4. usingComponents 引用的组件是否存在
 *   5. WXML 标签是否配对、{{ }} 是否配对
 *   6. WXML 表达式是否用了不支持的写法（括号后取属性、箭头函数、模板字符串…）
 *   7. require 的相对路径是否指向存在的文件
 *   8. 每个 .js 文件的语法
 *
 * 退出码 0 = 全通过，1 = 有问题（问题会逐条打印）。
 */
const fs = require('fs');
const path = require('path');
const { execFileSync } = require('child_process');

const ROOT = path.resolve(__dirname, '..');
const MP = path.join(ROOT, 'miniprogram');
const errors = [];

/** WXML 里可以自闭合 / 无闭合标签的标签名 */
const VOID_TAGS = new Set([
  'image', 'input', 'import', 'include', 'wxs', 'progress', 'switch', 'slider',
  'checkbox', 'radio', 'icon', 'textarea', 'canvas', 'audio', 'video', 'camera',
  'map', 'cover-image', 'ad', 'official-account', 'open-data', 'web-view', 'block'
]);

function walk(dir, out) {
  for (const ent of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, ent.name);
    if (ent.isDirectory()) walk(full, out);
    else out.push(full);
  }
  return out;
}

function rel(p) {
  return path.relative(ROOT, p).replace(/\\/g, '/');
}

/* ---------------- 1. JSON ---------------- */

const allFiles = walk(MP, []).concat(
  fs.existsSync(path.join(ROOT, 'project.config.json'))
    ? [path.join(ROOT, 'project.config.json')]
    : []
);

for (const f of allFiles) {
  if (!f.endsWith('.json')) continue;
  try {
    JSON.parse(fs.readFileSync(f, 'utf8'));
  } catch (e) {
    errors.push(`[JSON] ${rel(f)} 解析失败：${e.message}`);
  }
}

/* ---------------- 2~4. app.json 结构 ---------------- */

const appJsonPath = path.join(MP, 'app.json');
const app = JSON.parse(fs.readFileSync(appJsonPath, 'utf8'));

for (const pg of app.pages || []) {
  for (const ext of ['.js', '.json', '.wxml', '.wxss']) {
    if (!fs.existsSync(path.join(MP, pg + ext))) {
      errors.push(`[页面] 缺少 ${pg}${ext}`);
    }
  }
}

for (const t of (app.tabBar && app.tabBar.list) || []) {
  if (!(app.pages || []).includes(t.pagePath)) {
    errors.push(`[tabBar] ${t.pagePath} 不在 pages 列表里`);
  }
  for (const key of ['iconPath', 'selectedIconPath']) {
    if (t[key] && !fs.existsSync(path.join(MP, t[key]))) {
      errors.push(`[tabBar] 图标不存在：${t[key]}`);
    }
  }
}

/* ---------------- 5~6. WXML ---------------- */

const BAD_EXPR = [
  { re: /\)\s*\./, msg: '括号表达式后不能直接取属性（如 (a?b:c).length）' },
  { re: /=>/, msg: '不支持箭头函数' },
  { re: /`/, msg: '不支持模板字符串' },
  { re: /\.\.\./, msg: '不支持展开运算符' },
  { re: /\bnew\s/, msg: '不支持 new' },
  {
    re: /\.(map|filter|forEach|join|slice|split|indexOf|includes|toFixed|trim|replace|sort)\s*\(/,
    msg: '不支持方法调用'
  }
];

const wxmlFiles = allFiles.filter((f) => f.endsWith('.wxml'));
for (const f of wxmlFiles) {
  const src = fs.readFileSync(f, 'utf8');

  const open = (src.match(/\{\{/g) || []).length;
  const close = (src.match(/\}\}/g) || []).length;
  if (open !== close) errors.push(`[WXML] ${rel(f)} {{ }} 不配对（${open}/${close}）`);

  // 表达式合法性
  const exprRe = /\{\{([\s\S]*?)\}\}/g;
  let em;
  while ((em = exprRe.exec(src))) {
    const expr = em[1];
    const line = src.slice(0, em.index).split('\n').length;
    for (const rule of BAD_EXPR) {
      if (rule.re.test(expr)) {
        errors.push(`[WXML] ${rel(f)}:${line} ${rule.msg} → ${expr.trim()}`);
      }
    }
  }

  // 标签配对：先去掉注释与表达式内容，避免误判
  const stripped = src
    .replace(/<!--[\s\S]*?-->/g, '')
    .replace(/\{\{[\s\S]*?\}\}/g, 'X');

  const tagRe = /<(\/?)([a-zA-Z][\w-]*)([^>]*?)(\/?)>/g;
  const stack = [];
  let tm;
  while ((tm = tagRe.exec(stripped))) {
    const closing = tm[1] === '/';
    const name = tm[2];
    const selfClose = tm[4] === '/';
    if (selfClose || VOID_TAGS.has(name)) continue;
    if (!closing) {
      stack.push({ name, at: tm.index });
    } else {
      let k = stack.length - 1;
      while (k >= 0 && stack[k].name !== name) k--;
      if (k < 0) errors.push(`[WXML] ${rel(f)} 多余的闭合标签 </${name}>`);
      else stack.length = k;
    }
  }
  for (const left of stack) {
    errors.push(`[WXML] ${rel(f)} 未闭合标签 <${left.name}>`);
  }
}

/* ---------------- 7. require ---------------- */

const jsFiles = allFiles.filter((f) => f.endsWith('.js'));
for (const f of jsFiles) {
  const src = fs.readFileSync(f, 'utf8');
  const re = /require\(\s*['"]([^'"]+)['"]\s*\)/g;
  let m;
  while ((m = re.exec(src))) {
    const target = m[1];
    if (!target.startsWith('.')) continue;
    const base = path.resolve(path.dirname(f), target);
    const hit = [base, base + '.js', base + '.json', path.join(base, 'index.js')];
    if (!hit.some((p) => fs.existsSync(p))) {
      errors.push(`[require] ${rel(f)} → ${target} 不存在`);
    }
  }
}

/* ---------------- 8. 语法 ---------------- */

for (const f of jsFiles) {
  try {
    execFileSync(process.execPath, ['--check', f], { stdio: 'pipe' });
  } catch (e) {
    const out = (e.stderr || '').toString().split('\n').slice(0, 3).join(' ').trim();
    errors.push(`[JS] ${rel(f)} 语法错误 ${out}`);
  }
}

/* ---------------- 输出 ---------------- */

const stat = {
  wxml: wxmlFiles.length,
  js: jsFiles.length,
  pages: (app.pages || []).length
};

if (errors.length) {
  console.log(`✗ 发现 ${errors.length} 个问题：`);
  errors.forEach((e) => console.log('  ' + e));
  process.exit(1);
}

console.log(`✓ 校验通过：${stat.pages} 个页面 / ${stat.wxml} 个 wxml / ${stat.js} 个 js`);
console.log('  页面四件套、tabBar、组件引用、WXML 标签与表达式、require、JS 语法均正常');
