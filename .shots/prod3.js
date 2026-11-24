const { chromium, devices } = require('playwright-core');
const BASE = 'https://came-accommodation-disable-berkeley.trycloudflare.com';

(async () => {
  const browser = await chromium.launch({ executablePath: 'C:/Program Files/Google/Chrome/Application/chrome.exe', headless: true });
  const ctx = await browser.newContext({
    viewport: { width: 393, height: 852 }, deviceScaleFactor: 3, isMobile: true, hasTouch: true,
    userAgent: devices['iPhone 15 Pro'].userAgent, locale: 'zh-CN', ignoreHTTPSErrors: true,
  });
  const page = await ctx.newPage();
  const errs = [];
  page.on('pageerror', (e) => errs.push('PAGEERROR ' + e.message));
  page.on('console', (m) => { if (m.type() === 'error') errs.push('C:' + m.text()); });

  await page.goto(BASE + '/', { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.waitForTimeout(2200);
  if (await page.isVisible('#loginPage')) {
    await page.fill('#loginUser', 'admin');
    await page.fill('#loginPass', 'youlong888');
    await page.click('#loginBtn');
    await page.waitForSelector('.tabview.is-active', { timeout: 30000 });
  }
  await page.waitForTimeout(9000);
  await page.screenshot({ path: __dirname + '/final-home.png' });

  // 监控 → 信号 tab
  await page.click('.tabbar-item[data-tab="monitor"]');
  await page.waitForTimeout(4000);
  await page.click('.seg-item[data-tab="sig"]');
  await page.waitForTimeout(1500);
  await page.screenshot({ path: __dirname + '/final-signals.png' });
  const sigText = await page.$eval('[data-tab="monitor"] [data-list]', (n) => n.innerText.slice(0, 120));

  // 行情
  await page.click('.tabbar-item[data-tab="market"]');
  await page.waitForTimeout(3500);
  await page.screenshot({ path: __dirname + '/final-market.png' });

  // 对话
  await page.click('.tabbar-item[data-tab="chat"]');
  await page.waitForTimeout(1200);
  await page.fill('[data-input]', '最近有什么信号');
  await page.click('[data-send]');
  await page.waitForTimeout(15000);
  await page.screenshot({ path: __dirname + '/final-chat.png' });
  const chat = await page.evaluate(() => {
    const last = [...document.querySelectorAll('.msg--ai .msg-body')].pop();
    return { cards: last ? last.querySelectorAll('.agent-card').length : 0, text: last ? last.innerText.slice(0, 100) : '' };
  });

  console.log(JSON.stringify({ sigText, chat, errs: errs.slice(0, 6) }, null, 2));
  await browser.close();
})();
