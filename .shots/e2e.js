const { chromium, devices } = require('playwright-core');

(async () => {
  const browser = await chromium.launch({ executablePath: 'C:/Program Files/Google/Chrome/Application/chrome.exe', headless: true });
  const ctx = await browser.newContext({
    viewport: { width: 393, height: 852 }, deviceScaleFactor: 3, isMobile: true, hasTouch: true,
    userAgent: devices['iPhone 15 Pro'].userAgent, locale: 'zh-CN',
  });
  const page = await ctx.newPage();
  const errs = [];
  page.on('pageerror', (e) => errs.push(e.message));
  page.on('console', (m) => { if (m.type() === 'error') errs.push('C:' + m.text()); });

  await page.goto('http://127.0.0.1:8799/', { waitUntil: 'networkidle' });
  await page.waitForTimeout(1200);

  // 对话
  await page.click('.tabbar-item[data-tab="chat"]');
  await page.waitForTimeout(800);
  await page.fill('[data-input]', '510300 资金流向怎么样，再看下今天大盘');
  await page.click('[data-send]');
  await page.waitForTimeout(14000);
  await page.screenshot({ path: __dirname + '/chat-answer.png' });

  const chatInfo = await page.evaluate(() => {
    const msgs = [...document.querySelectorAll('.msg--ai .msg-body')];
    const last = msgs[msgs.length - 1];
    return {
      msgCount: document.querySelectorAll('.msg').length,
      toolTrace: last ? last.querySelectorAll('.tool-trace').length : 0,
      cards: last ? last.querySelectorAll('.agent-card').length : 0,
      hasChart: last ? !!last.querySelector('[data-chart]') : false,
      text: last ? last.innerText.slice(0, 200) : '',
    };
  });

  // 数据中心 → 点一个模块
  await page.click('.tabbar-item[data-tab="home"]');
  await page.waitForTimeout(700);
  await page.click('[data-goto="datacenter"]');
  await page.waitForTimeout(1500);
  await page.click('[data-module="longhu"]');
  await page.waitForTimeout(5000);
  await page.screenshot({ path: __dirname + '/dc-longhu.png' });
  const dcInfo = await page.evaluate(() => {
    const t = document.querySelector('.sheetpage.is-active .dtable');
    return { hasTable: !!t, rows: t ? t.querySelectorAll('tbody tr').length : 0,
             cols: t ? t.querySelectorAll('thead th').length : 0 };
  });

  console.log(JSON.stringify({ chatInfo, dcInfo, errs: errs.slice(0, 10) }, null, 2));
  await browser.close();
})();
