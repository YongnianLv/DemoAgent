const { chromium, devices } = require('playwright-core');
(async () => {
  const browser = await chromium.launch({
    executablePath: 'C:/Program Files/Google/Chrome/Application/chrome.exe',
    headless: true, args: ['--disable-dev-shm-usage', '--no-sandbox', '--disable-gpu'],
  });
  const ctx = await browser.newContext({
    viewport: { width: 393, height: 852 }, deviceScaleFactor: 3, isMobile: true, hasTouch: true,
    userAgent: devices['iPhone 15 Pro'].userAgent, locale: 'zh-CN',
  });
  const page = await ctx.newPage();
  const errs = [];
  page.on('pageerror', (e) => errs.push(e.message));
  page.on('console', (m) => { if (m.type() === 'error') errs.push('C:' + m.text()); });

  await page.goto('http://127.0.0.1:8799/', { waitUntil: 'domcontentloaded' });
  await page.waitForTimeout(1000);
  await page.click('.tabbar-item[data-tab="money"]');
  await page.waitForTimeout(9000);

  await page.evaluate(() => {
    const s = document.querySelector('[data-tab="money"] .scroll');
    if (s) s.scrollTop = 760;
  });
  await page.waitForTimeout(800);
  await page.screenshot({ path: __dirname + '/money-bs2.png' });

  // 点一个 B 标记
  const hit = await page.$('.sig-hit');
  if (hit) { await hit.click(); await page.waitForTimeout(900); await page.screenshot({ path: __dirname + '/money-sig-detail.png' }); }

  const st = await page.evaluate(() => ({
    svg: !!document.querySelector('[data-tab="money"] svg'),
    hits: document.querySelectorAll('.sig-hit').length,
  }));
  console.log(JSON.stringify({ st, errs: errs.slice(0, 5) }));
  await browser.close();
})();
