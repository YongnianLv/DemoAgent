/**
 * 把 demo-agent/static 里的 v3 PWA 抽成一个可独立托管的前端目录
 *
 * 做的事：
 *   1. 只搬 v3 用到的文件（不搬旧前端 static/app、echarts、qr-access）
 *   2. 把 /static/v3/ → /v3/、/static/ → /  的两级路径改写掉
 *   3. 生成可独立部署的 webapp/（sites 直接托管它的根目录）
 */
const fs = require('fs');
const path = require('path');

const SRC = path.join(__dirname, '..', 'static');
const OUT = path.join(__dirname, '..', 'webapp');

function rmrf(p) {
  if (fs.existsSync(p)) fs.rmSync(p, { recursive: true, force: true });
}

function copyFile(from, to) {
  fs.mkdirSync(path.dirname(to), { recursive: true });
  fs.copyFileSync(from, to);
}

function copyDir(from, to) {
  fs.mkdirSync(to, { recursive: true });
  for (const name of fs.readdirSync(from)) {
    const s = path.join(from, name);
    const d = path.join(to, name);
    if (fs.statSync(s).isDirectory()) copyDir(s, d);
    else copyFile(s, d);
  }
}

/** 文本文件里的路径改写：先长后短，避免 /static/v3/ 被 /static/ 抢先吃掉 */
function rewrite(file) {
  const ext = path.extname(file).toLowerCase();
  if (!['.html', '.js', '.css', '.json', '.webmanifest'].includes(ext)) return false;
  const before = fs.readFileSync(file, 'utf8');
  let after = before.replace(/\/static\/v3\//g, '/v3/').replace(/\/static\//g, '/');
  // sw 缓存名：静态托管没有 Flask 的 __BUILD_ID__ 替换，写死
  after = after.replace('youlong-agent-__BUILD_ID__', 'youlong-web-v1');
  after = after.replace('"version": "__BUILD_ID__"', '"version": "1.0.0"');
  if (after !== before) {
    fs.writeFileSync(file, after, 'utf8');
    return true;
  }
  return false;
}

rmrf(OUT);
fs.mkdirSync(OUT, { recursive: true });

// 1. v3 主体
copyDir(path.join(SRC, 'v3', 'js'), path.join(OUT, 'v3', 'js'));
copyDir(path.join(SRC, 'v3', 'styles'), path.join(OUT, 'v3', 'styles'));

// 2. PWA 外壳
copyFile(path.join(SRC, 'sw.js'), path.join(OUT, 'sw.js'));
copyFile(path.join(SRC, 'manifest.json'), path.join(OUT, 'manifest.json'));
copyFile(path.join(SRC, 'offline.html'), path.join(OUT, 'offline.html'));

// 3. 图标与启动图
for (const f of fs.readdirSync(SRC)) {
  if (/^(icon-|apple-touch-icon-).*\.png$/.test(f)) copyFile(path.join(SRC, f), path.join(OUT, f));
}
if (fs.existsSync(path.join(SRC, 'splash'))) copyDir(path.join(SRC, 'splash'), path.join(OUT, 'splash'));

// 4. 入口页：v3/index.html → 根 index.html
copyFile(path.join(SRC, 'v3', 'index.html'), path.join(OUT, 'index.html'));

// 5. 全量路径改写
let changed = 0;
(function walk(dir) {
  for (const name of fs.readdirSync(dir)) {
    const p = path.join(dir, name);
    if (fs.statSync(p).isDirectory()) walk(p);
    else if (rewrite(p)) changed++;
  }
})(OUT);

// 6. 统计
let files = 0;
let bytes = 0;
(function walk(dir) {
  for (const name of fs.readdirSync(dir)) {
    const p = path.join(dir, name);
    if (fs.statSync(p).isDirectory()) walk(p);
    else {
      files++;
      bytes += fs.statSync(p).size;
    }
  }
})(OUT);

console.log('webapp 生成完成');
console.log('  文件数：' + files);
console.log('  体积：' + (bytes / 1024).toFixed(0) + ' KB');
console.log('  改写文件数：' + changed);
