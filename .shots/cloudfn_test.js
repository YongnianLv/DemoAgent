/**
 * 云函数 proxy 本地实测（不进小程序包）
 * 直接 require 云函数代码，验证转发逻辑对真实后端是否可用。
 */
const path = require('path');
const fn = require(path.join(__dirname, '..', '小程序-trial', 'cloudfunctions', 'proxy', 'index.js'));

const BASE = 'https://came-accommodation-disable-berkeley.trycloudflare.com';

async function run(label, event) {
  const t0 = Date.now();
  try {
    const r = await fn.main(event);
    const ms = Date.now() - t0;
    const preview =
      r.ok === true
        ? 'status=' + r.statusCode + ' keys=' + Object.keys(r.data || {}).slice(0, 8).join(',')
        : 'ERROR ' + r.error;
    console.log('[' + label + '] ' + ms + 'ms  ' + preview);
    return r;
  } catch (e) {
    console.log('[' + label + '] ' + (Date.now() - t0) + 'ms  THROW ' + e.message);
    return null;
  }
}

(async () => {
  // 1. 基础 GET
  const cfg = await run('GET /api/config', { base: BASE, path: '/api/config', method: 'GET', data: {} });
  if (cfg && cfg.ok) {
    console.log('    version=' + (cfg.data.version || '?') + ' llm=' + !!cfg.data.llm_enabled);
  }

  // 2. GET 带 query（资金流搜索）
  await run('GET query', { base: BASE, path: '/api/fund-flow/search', method: 'GET', data: { q: '沪深300' } });

  // 3. 慢接口（机会扫描，缓存未命中时可能 30s+）
  await run('GET /api/opportunities', {
    base: BASE,
    path: '/api/opportunities',
    method: 'GET',
    data: {},
    timeout: 40000
  });

  // 4. POST（AI 对话，规则模式通常 1~3s）—— 字段名与 chat.js 一致
  const chat = await run('POST /api/agent/chat', {
    base: BASE,
    path: '/api/agent/chat',
    method: 'POST',
    data: { question: '今天有什么机会', session_id: 'cloudfn-selftest' },
    timeout: 40000
  });
  if (chat && chat.ok) {
    const d = chat.data || {};
    console.log('    answer=' + String(d.answer || d.msg || '').slice(0, 60).replace(/\n/g, ' '));
    console.log('    cards=' + (Array.isArray(d.cards) ? d.cards.length : 0));
  }

  // 5. 非法 base 应被拦下
  await run('BAD base', { base: 'ftp://x', path: '/api/config', method: 'GET', data: {} });

  // 6. 死地址应返回 ok:false 而不是崩
  await run('DEAD host', {
    base: 'https://this-host-does-not-exist-12345.example.com',
    path: '/api/config',
    method: 'GET',
    data: {},
    timeout: 5000
  });

  process.exit(0);
})();
