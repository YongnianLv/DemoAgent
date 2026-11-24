/* 出站 HTTP：超时、重试、GBK 解码 */

import { UA, sleep } from './util.js';

const BASE_HEADERS = {
  'User-Agent': UA,
  Accept: '*/*',
  'Accept-Language': 'zh-CN,zh;q=0.9,en;q=0.8',
};

function decodeBuffer(buf, encoding) {
  if (encoding === 'gbk' || encoding === 'gb2312') {
    try {
      return new TextDecoder('gbk').decode(buf);
    } catch {
      return buf.toString('utf8');
    }
  }
  return new TextDecoder('utf-8').decode(buf);
}

/**
 * 抓取文本
 * @param {string} url
 * @param {{headers?: Record<string,string>, timeout?: number, encoding?: 'utf-8'|'gbk', retries?: number}} opts
 */
export async function getText(url, opts = {}) {
  const { headers = {}, timeout = 10000, encoding = 'utf-8', retries = 1 } = opts;
  let lastError;
  for (let attempt = 0; attempt <= retries; attempt += 1) {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), timeout);
    try {
      const res = await fetch(url, {
        headers: { ...BASE_HEADERS, ...headers },
        signal: ctrl.signal,
        redirect: 'follow',
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const buf = Buffer.from(await res.arrayBuffer());
      return decodeBuffer(buf, encoding);
    } catch (error) {
      lastError = error;
      if (attempt < retries) await sleep(250 * (attempt + 1));
    } finally {
      clearTimeout(timer);
    }
  }
  throw lastError || new Error('request failed');
}

export async function getJson(url, opts = {}) {
  const text = await getText(url, opts);
  const start = text.search(/[[{]/);
  if (start < 0) throw new Error('invalid json');
  return JSON.parse(text.slice(start));
}

/** 依次尝试多个等价 URL（同一接口的不同镜像域名） */
export async function getJsonAny(urls, opts = {}) {
  let lastError;
  for (const url of urls) {
    try {
      return await getJson(url, opts);
    } catch (error) {
      lastError = error;
    }
  }
  throw lastError || new Error('all hosts failed');
}

/** 东方财富常用镜像域名，按可用性依次重试 */
export const EM_HOSTS = [
  'https://push2.eastmoney.com',
  'https://1.push2.eastmoney.com',
  'https://82.push2.eastmoney.com',
];

let emBlockedUntil = 0;
let emLastAt = 0;
let emQueue = Promise.resolve();

/**
 * 东财接口统一入口：串行排队 + 多镜像 + 短暂熔断，降低被限流的概率
 * @param {string} path 以 /api/ 开头的路径
 */
export async function emJson(path, opts = {}) {
  const run = async () => {
    if (Date.now() < emBlockedUntil) throw new Error('EM_COOLDOWN');
    const wait = emLastAt + 800 - Date.now();
    if (wait > 0) await sleep(wait);
    try {
      return await getJsonAny(
        EM_HOSTS.map((host) => host + path),
        { timeout: 7000, retries: 0, ...opts },
      );
    } catch (error) {
      emBlockedUntil = Date.now() + 12000;
      throw error;
    } finally {
      emLastAt = Date.now();
    }
  };
  const task = emQueue.then(run, run);
  emQueue = task.then(
    () => undefined,
    () => undefined,
  );
  return task;
}

/**
 * POST JSON（部分接口使用）
 */
export async function postJson(url, body, opts = {}) {
  const { headers = {}, timeout = 10000 } = opts;
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeout);
  try {
    const res = await fetch(url, {
      method: 'POST',
      headers: { ...BASE_HEADERS, 'Content-Type': 'application/json', ...headers },
      body: typeof body === 'string' ? body : JSON.stringify(body),
      signal: ctrl.signal,
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const text = await res.text();
    return JSON.parse(text);
  } finally {
    clearTimeout(timer);
  }
}
