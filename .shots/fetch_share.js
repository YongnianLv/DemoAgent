/**
 * 打开 workbuddy 分享页，抓渲染后的文字与截图
 */
const { chromium } = require('playwright-core');

const URL = process.argv[2];
const OUT = process.argv[3] || 'D:/CodeSpace/demo-agent/.shots/share-page.png';

(async () => {
  const browser = await chromium.launch({
    executablePath: 'C:/Program Files/Google/Chrome/Application/chrome.exe',
    args: ['--no-sandbox'],
  });
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 }, deviceScaleFactor: 1.5 });

  page.on('console', (m) => {
    if (m.type() === 'error') console.log('[console error] ' + m.text().slice(0, 200));
  });

  await page.goto(URL, { waitUntil: 'networkidle', timeout: 45000 }).catch((e) => console.log('GOTO ' + e.message));
  await page.waitForTimeout(6000);

  const text = await page.evaluate(() => document.body.innerText.trim());
  await page.screenshot({ path: OUT, fullPage: true });

  console.log('=== 页面文字 ===');
  console.log(text.slice(0, 3000));
  console.log('=== 截图 ===');
  console.log(OUT);

  await browser.close();
})();
