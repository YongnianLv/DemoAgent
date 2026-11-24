/* 腾讯行情：A 股 / ETF / 指数 / 美股，一次批量拉取 */

import { getText } from '../lib/http.js';
import { num } from '../lib/util.js';

/** 把裸代码转换成腾讯行情代码（带市场前缀） */
export function tencentSymbol(code) {
  const raw = String(code || '').trim();
  const lower = raw.toLowerCase();
  if (/^(sh|sz|bj|hk|us)/.test(lower)) return lower;
  if (/^\d{6}$/.test(raw)) {
    if (/^[569]/.test(raw) || /^(11|13)/.test(raw)) return 'sh' + raw;
    if (/^(43|83|87|92)/.test(raw)) return 'bj' + raw;
    return 'sz' + raw;
  }
  if (/^[a-z.]+$/i.test(raw)) return 'us' + raw.replace(/\.\w+$/, '');
  return lower;
}

function parseQuote(value) {
  const parts = String(value || '').split('~');
  if (parts.length < 10) return null;
  return {
    name: parts[1] || '',
    market_code: parts[2] || '',
    price: num(parts[3]),
    prev_close: num(parts[4]),
    open: num(parts[5]),
    high: num(parts[33]),
    low: num(parts[34]),
    change: num(parts[31]),
    change_percent: num(parts[32]),
    volume: num(parts[36]) || num(parts[6]),
    amount: num(parts[37]),
    turnover_rate: num(parts[38]),
    pe: num(parts[39]),
    amplitude: num(parts[43]),
    circulating_market_cap: num(parts[44]),
    total_market_cap: num(parts[45]),
    pb: num(parts[46]),
    volume_ratio: num(parts[49]),
  };
}

/**
 * 批量行情
 * @param {string[]} codes
 * @returns {Promise<Map<string, object>>} key 为传入代码
 */
export async function fetchQuotes(codes) {
  const uniq = [...new Set((codes || []).filter(Boolean).map(String))];
  const result = new Map();
  for (let i = 0; i < uniq.length; i += 60) {
    const chunk = uniq.slice(i, i + 60);
    const symbols = chunk.map(tencentSymbol);
    const text = await getText(`https://qt.gtimg.cn/q=${symbols.join(',')}`, {
      encoding: 'gbk',
      timeout: 9000,
      retries: 1,
    });
    const re = /v_([a-zA-Z0-9_]+)="([^"]*)"/g;
    const bySymbol = new Map();
    let match;
    while ((match = re.exec(text))) {
      const parsed = parseQuote(match[2]);
      if (parsed) bySymbol.set(match[1].toLowerCase(), parsed);
    }
    chunk.forEach((code, index) => {
      const parsed = bySymbol.get(symbols[index].toLowerCase());
      if (!parsed) return;
      result.set(code, {
        ...parsed,
        code,
        market: symbols[index].replace(/[0-9].*$/, ''),
      });
    });
  }
  return result;
}

/** 单只行情（失败返回 null） */
export async function fetchQuote(code) {
  try {
    const map = await fetchQuotes([code]);
    return map.get(String(code)) || null;
  } catch {
    return null;
  }
}

const ETF_PREFIX = /^(15|16|50|51|52|56|58|159)/;

export function isEtfCode(code) {
  return ETF_PREFIX.test(String(code || ''));
}
