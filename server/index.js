/* 游龙 Agent 云端演示版：静态前端 + 行情 API（Node.js 20，无第三方依赖） */

import http from 'node:http';
import fs from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import * as market from './routes/market.js';
import * as monitor from './routes/monitor.js';
import * as agent from './routes/agent.js';
import * as extras from './routes/extras.js';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const PUBLIC_DIR = path.resolve(__dirname, '..', 'public');
const PORT = Number(process.env.PORT || 8000);

const MIME = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.mjs': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.webmanifest': 'application/manifest+json; charset=utf-8',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.webp': 'image/webp',
  '.svg': 'image/svg+xml',
  '.ico': 'image/x-icon',
  '.woff2': 'font/woff2',
  '.txt': 'text/plain; charset=utf-8',
};

const routes = [
  ['GET', '/api/health', () => extras.health()],
  ['GET', '/api/config', () => extras.appConfig()],
  ['GET', '/api/settings', () => extras.settings()],
  ['POST', '/api/settings/llm', () => extras.settingsLlm()],
  ['POST', '/api/settings/llm/test', () => extras.settingsLlmTest()],
  ['POST', '/api/auth/login', () => extras.login()],
  ['POST', '/api/auth/logout', () => extras.logout()],
  ['GET', '/api/auth/me', () => extras.me()],

  ['GET', '/api/market-overview', (q) => market.marketOverview(q)],
  ['GET', '/api/etf-data', (q) => market.etfData(q)],
  ['GET', '/api/us-etf-data', (q) => market.usEtfData(q)],
  ['GET', '/api/hot-money', (q) => market.hotMoney(q)],
  ['GET', '/api/news', (q) => market.news(q)],
  ['GET', '/api/fund-flow', (q) => market.fundFlow(q)],
  ['GET', '/api/fund-flow/search', (q) => market.fundFlowSearch(q)],

  ['GET', '/api/watchlist', (q) => monitor.watchlist(q)],
  ['POST', '/api/watchlist/manual', (q, b) => monitor.watchlistManual(b)],
  ['POST', '/api/watchlist/remove', (q, b) => monitor.watchlistRemove(b)],
  ['GET', '/api/signals', (q) => monitor.signals(q)],
  ['POST', '/api/scan', () => monitor.scan()],
  ['GET', '/api/opportunities', (q) => monitor.opportunityCache(q)],

  ['GET', '/api/agent/daily-brief', () => agent.dailyBrief()],
  ['POST', '/api/agent/chat', (q, b) => agent.chat(b)],
  ['POST', '/api/agent/reset', () => agent.reset()],

  ['GET', '/api/datacenter/modules', () => extras.datacenterModules()],
  ['GET', '/api/datacenter', (q) => extras.datacenter(q)],

  ['GET', '/api/backtest', (q) => extras.backtest(q)],
  ['GET', '/api/strategy-stats', () => extras.strategyStats()],
];

function sendJson(res, status, payload) {
  const body = JSON.stringify(payload);
  res.writeHead(status, {
    'Content-Type': 'application/json; charset=utf-8',
    'Cache-Control': 'no-store',
    'Content-Length': Buffer.byteLength(body),
  });
  res.end(body);
}

async function readBody(req) {
  const chunks = [];
  let size = 0;
  for await (const chunk of req) {
    size += chunk.length;
    if (size > 1024 * 1024) throw new Error('request body too large');
    chunks.push(chunk);
  }
  if (!chunks.length) return {};
  const text = Buffer.concat(chunks).toString('utf8');
  try {
    return JSON.parse(text);
  } catch {
    return {};
  }
}

let indexHtmlCache = null;

function patchIndexHtml(html) {
  return html.replace(/(__YL_API_BASE__\s*=\s*)(['"])[^'"]*\2/g, (m, head, quote) => `${head}${quote}${quote}`);
}

async function serveStatic(req, res, pathname) {
  const relative = pathname === '/' ? '/index.html' : pathname;
  let filePath = path.resolve(PUBLIC_DIR, '.' + decodeURIComponent(relative));
  if (!filePath.startsWith(PUBLIC_DIR)) {
    res.writeHead(403);
    res.end('Forbidden');
    return;
  }
  let stat;
  try {
    stat = await fs.stat(filePath);
    if (stat.isDirectory()) {
      filePath = path.join(filePath, 'index.html');
      stat = await fs.stat(filePath);
    }
  } catch {
    res.writeHead(404, { 'Content-Type': 'text/plain; charset=utf-8' });
    res.end('Not Found');
    return;
  }

  const ext = path.extname(filePath).toLowerCase();
  const headers = {
    'Content-Type': MIME[ext] || 'application/octet-stream',
    'Content-Length': stat.size,
  };
  if (ext === '.html' || filePath.endsWith('sw.js')) {
    headers['Cache-Control'] = 'no-cache';
  } else {
    headers['Cache-Control'] = 'public, max-age=3600';
  }

  if (ext === '.html' && filePath.endsWith(`${path.sep}index.html`)) {
    if (!indexHtmlCache) {
      indexHtmlCache = patchIndexHtml(await fs.readFile(filePath, 'utf8'));
    }
    const buf = Buffer.from(indexHtmlCache);
    headers['Content-Length'] = buf.length;
    res.writeHead(200, headers);
    res.end(req.method === 'HEAD' ? undefined : buf);
    return;
  }

  res.writeHead(200, headers);
  if (req.method === 'HEAD') {
    res.end();
    return;
  }
  const data = await fs.readFile(filePath);
  res.end(data);
}

const server = http.createServer(async (req, res) => {
  const url = new URL(req.url || '/', `http://${req.headers.host || 'localhost'}`);

  if (req.method === 'GET' && url.pathname === '/api/agent/chat-stream') {
    sendJson(res, 405, { success: false, msg: '请使用 POST' });
    return;
  }

  if (url.pathname === '/api/agent/chat-stream' && req.method === 'POST') {
    try {
      const body = await readBody(req);
      await agent.chatStream(req, res, body);
    } catch (error) {
      if (!res.headersSent) sendJson(res, 500, { success: false, msg: error?.message || '处理失败' });
      else res.end();
    }
    return;
  }

  if (url.pathname.startsWith('/api/')) {
    const codeMatch = url.pathname.match(/^\/api\/strategy-stats\/([\w.-]+)$/);
    if (req.method === 'GET' && codeMatch) {
      try {
        sendJson(res, 200, await extras.strategyStatsByCode(codeMatch[1]));
      } catch (error) {
        sendJson(res, 500, { success: false, msg: error?.message || '服务异常' });
      }
      return;
    }

    const route = routes.find(([method, p]) => method === req.method && p === url.pathname);
    if (!route) {
      sendJson(res, 404, { success: false, msg: '接口不存在' });
      return;
    }
    try {
      const body = req.method === 'POST' ? await readBody(req) : {};
      const result = await route[2](url.searchParams, body);
      sendJson(res, 200, result);
    } catch (error) {
      console.error('[api]', url.pathname, error?.message || error);
      sendJson(res, 502, { success: false, msg: error?.message || '数据源暂不可用，请稍后重试' });
    }
    return;
  }

  if (req.method !== 'GET' && req.method !== 'HEAD') {
    res.writeHead(405);
    res.end('Method Not Allowed');
    return;
  }

  try {
    await serveStatic(req, res, url.pathname);
  } catch (error) {
    console.error('[static]', url.pathname, error?.message || error);
    if (!res.headersSent) {
      res.writeHead(500);
      res.end('Internal Server Error');
    }
  }
});

server.listen(PORT, '0.0.0.0', () => {
  console.log(`youlong-agent-cloud listening on 0.0.0.0:${PORT}`);
});

function shutdown(signal) {
  console.log(`${signal} received, closing server`);
  server.close(() => process.exit(0));
  setTimeout(() => process.exit(0), 5000).unref();
}

process.on('SIGTERM', () => shutdown('SIGTERM'));
process.on('SIGINT', () => shutdown('SIGINT'));
