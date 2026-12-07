/**
 * 网页版验收：本地静态服务 / 线上托管地址都能跑
 * 关注四件事：模块是否全部加载、console 有无报错、首屏有没有渲染出内容、接口是否真通
 *
 * 用法：
 *   node .shots/webapp_check.js
 *   WEBAPP_URL=https://xxx SHOT_OUT=xxx.png node .shots/webapp_check.js
 *   NO_CORS=1   绕过跨域（仅本地验证用，浏览器关闭同源策略）
 */
const { chromium } = require('playwright-core');

const URL = process.env.WEBAPP_URL || 'http://127.0.0.1:8899/';
const OUT = process.env.SHOT_OUT || 'D:/CodeSpace/demo-agent/.shots/webapp-local.png';
const EXE = 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const VIEWPORT = { width: 390, height: 844 };

(async () => {
  let context;
  if (process.env.NO_CORS) {
    context = await chromium.launchPersistentContext('C:/Users/admin/.workbuddy/tmp/chrome-nocors', {
      executablePath: EXE,
      args: ['--no-sandbox', '--disable-web-security'],
      viewport: VIEWPORT,
      deviceScaleFactor: 2,
    });
  } else {
    const browser = await chromium.launch({ executablePath: EXE, args: ['--no-sandbox'] });
    context = await browser.newContext({ viewport: VIEWPORT, deviceScaleFactor: 2 });
  }

  const page = context.pages()[0] || (await context.newPage());

  const errors = [];
  const failed = [];
  const apiCalls = [];
  page.on('console', (m) => {
    if (m.type() === 'error') errors.push(m.text().slice(0, 260));
  });
  page.on('pageerror', (e) => errors.push('PAGEERROR ' + String(e.message).slice(0, 260)));
  page.on('requestfailed', (r) => {
    failed.push(r.method() + ' ' + r.url().slice(0, 110) + ' :: ' + ((r.failure() || {}).errorText || ''));
  });
  page.on('response', (r) => {
    if (r.url().includes('/api/')) apiCalls.push(r.status() + ' ' + r.url().replace(/^https?:\/\/[^/]+/, '').slice(0, 60));
  });

  await page.goto(URL, { waitUntil: 'networkidle', timeout: 30000 }).catch((e) => errors.push('GOTO ' + e.message));
  await page.waitForTimeout(4000);

  const info = await page.evaluate(() => {
    const viewport = document.querySelector('#viewport');
    return {
      title: document.title,
      tabs: document.querySelectorAll('#tabbar [data-tab]').length,
      viewportChars: viewport ? viewport.innerText.trim().length : -1,
      viewportHead: viewport ? viewport.innerText.trim().slice(0, 200).replace(/\n/g, ' | ') : '',
      apiBase: window.__YL_API_BASE__ || '',
      sw: !!(navigator.serviceWorker && navigator.serviceWorker.controller),
    };
  });

  await page.screenshot({ path: OUT });
  await context.close();

  console.log('title       :', info.title);
  console.log('tab count   :', info.tabs);
  console.log('viewport len:', info.viewportChars);
  console.log('viewport    :', info.viewportHead);
  console.log('apiBase     :', info.apiBase);
  console.log('api calls   :', apiCalls.length);
  apiCalls.slice(0, 10).forEach((c) => console.log('   . ' + c));
  console.log('console err :', errors.length);
  errors.slice(0, 6).forEach((e) => console.log('   ! ' + e));
  console.log('failed req  :', failed.length);
  failed.slice(0, 6).forEach((e) => console.log('   x ' + e));
  console.log('screenshot  :', OUT);
})();
