/* 研判「展开全文」验收：正文应为自然段落，不出现 ** / - / 编号等 Markdown 符号 */
const { chromium } = require('playwright-core');

const BASE = process.env.BASE || 'http://127.0.0.1:8803';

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
  const errs = [];
  page.on('pageerror', (e) => errs.push(String(e)));

  await page.goto(BASE + '/', { waitUntil: 'networkidle', timeout: 60000 });
  await page.waitForTimeout(2500);

  const btn = await page.$('[data-brief-more]');
  if (!btn) {
    console.log(JSON.stringify({ ok: false, msg: '未找到展开全文按钮', errs }));
    await browser.close();
    return;
  }
  await btn.click();
  await page.waitForTimeout(1200);
  await page.screenshot({ path: 'brief-sheet.png' });

  const bodyText = await page.evaluate(() => {
    const el = document.querySelector('.brief-sheet-body');
    return el ? el.innerText : '(no body)';
  });
  const raw = await page.evaluate(() => {
    const el = document.querySelector('.brief-sheet-body');
    return el ? el.innerHTML : '';
  });
  console.log(JSON.stringify({
    chars: bodyText.length,
    has_star: bodyText.includes('**'),
    has_hash: /(^|\n)#/.test(bodyText),
    has_dash_line: /(^|\n)\s*[-*·]\s/.test(bodyText),
    has_number_line: /(^|\n)\s*\d+[.)]\s/.test(bodyText),
    preview: bodyText.slice(0, 140),
    errs,
  }, null, 2));
  await browser.close();
})();
