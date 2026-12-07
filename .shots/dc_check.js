/* 数据中心验收：模块页底部必须同时出现「数据日期」与「更新于」 */
const { chromium } = require('playwright-core');

const BASE = process.env.BASE || 'http://127.0.0.1:8801';

(async () => {
  const browser = await chromium.launch({
    executablePath: 'C:/Program Files/Google/Chrome/Application/chrome.exe',
    headless: true,
  });
  const ctx = await browser.newContext({
    viewport: { width: 393, height: 852 },
    deviceScaleFactor: 3,
    isMobile: true,
    hasTouch: true,
    locale: 'zh-CN',
  });
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', (e) => errors.push(String(e)));

  await page.goto(BASE + '/', { waitUntil: 'networkidle', timeout: 45000 });
  await page.waitForTimeout(2000);

  await page.click('[data-goto="datacenter"]');
  await page.waitForTimeout(1800);
  await page.screenshot({ path: 'dc-home.png' });

  await page.click('[data-module="rzrq"]');
  await page.waitForTimeout(3500);
  await page.screenshot({ path: 'dc-rzrq.png', fullPage: true });
  const foot = await page.evaluate(() => {
    const el = [...document.querySelectorAll('div')].find((d) => d.textContent.includes('数据日期'));
    return el ? el.textContent.replace(/\s+/g, ' ').trim() : '(未找到数据日期)';
  });

  await page.goBack?.().catch(() => {});
  await page.waitForTimeout(800);
  console.log(JSON.stringify({ foot, errors }, null, 2));
  await browser.close();
})();
