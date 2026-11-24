/* 本地验收脚本：iPhone 视口跑 v3，抓控制台报错并逐页截图 */
const { chromium, devices } = require('playwright-core');
const path = require('path');

const BASE = process.env.BASE || 'http://127.0.0.1:8799';
const OUT = path.join(__dirname);

(async () => {
  const browser = await chromium.launch({
    executablePath: 'C:/Program Files/Google/Chrome/Application/chrome.exe',
    headless: true,
  });

  const iphone = devices['iPhone 15 Pro'] || { userAgent: 'Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)' };
  const ctx = await browser.newContext({
    viewport: { width: 393, height: 852 },
    deviceScaleFactor: 3,
    isMobile: true,
    hasTouch: true,
    userAgent: iphone.userAgent,
    locale: 'zh-CN',
  });

  const page = await ctx.newPage();
  const errors = [];
  const consoleErrors = [];

  page.on('pageerror', (e) => errors.push(String(e)));
  page.on('console', (m) => { if (m.type() === 'error') consoleErrors.push(m.text()); });
  page.on('requestfailed', (r) => consoleErrors.push('REQFAIL ' + r.url() + ' ' + r.failure()?.errorText));

  await page.goto(BASE + '/', { waitUntil: 'networkidle', timeout: 45000 }).catch((e) => errors.push('goto: ' + e.message));
  await page.waitForTimeout(2500);

  const shots = [
    ['home', 'home'],
    ['market', 'market'],
    ['money', 'money'],
    ['monitor', 'monitor'],
    ['chat', 'chat'],
  ];

  for (const [tab, name] of shots) {
    await page.click(`.tabbar-item[data-tab="${tab}"]`).catch((e) => errors.push('click ' + tab + ': ' + e.message));
    await page.waitForTimeout(4000);
    await page.screenshot({ path: path.join(OUT, name + '.png'), fullPage: false });
  }

  // 二级页：数据中心
  await page.click('.tabbar-item[data-tab="home"]').catch(() => {});
  await page.waitForTimeout(600);
  const dcBtn = await page.$('[data-goto="datacenter"]');
  if (dcBtn) {
    await dcBtn.click();
    await page.waitForTimeout(4000);
    await page.screenshot({ path: path.join(OUT, 'datacenter.png') });
  }

  console.log(JSON.stringify({
    pageErrors: errors,
    consoleErrors: consoleErrors.slice(0, 30),
    tabbarCount: await page.$$eval('.tabbar-item', (n) => n.length),
    activeTab: await page.$eval('.tabview.is-active', (n) => n.dataset.tab).catch(() => null),
  }, null, 2));

  await browser.close();
})();
