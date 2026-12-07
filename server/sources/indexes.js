/* 指数与大盘概览：东方财富 push2 ulist（UTF-8 JSON，稳定） */

import { emJson } from '../lib/http.js';
import { num, round } from '../lib/util.js';
import { fetchQuotes } from './quotes.js';

const A_INDEXES = [
  ['1.000001', 'sh000001', '上证指数'],
  ['0.399001', 'sz399001', '深证成指'],
  ['0.399006', 'sz399006', '创业板指'],
  ['1.000688', 'sh000688', '科创50'],
  ['1.000300', 'sh000300', '沪深300'],
  ['1.000905', 'sh000905', '中证500'],
  ['1.000852', 'sh000852', '中证1000'],
  ['0.899050', 'bj899050', '北证50'],
];

const GLOBAL_INDEXES = [
  ['100.DJIA', 'DJI', '道琼斯'],
  ['100.NDX', 'IXIC', '纳斯达克'],
  ['100.SPX', 'SPX', '标普500'],
  ['100.HSI', 'HSI', '恒生指数'],
  ['100.N225', 'N225', '日经225'],
  ['100.KS11', 'KS11', '韩国综合'],
  ['100.TWII', 'TWII', '台湾加权'],
  ['100.FTSE', 'FTSE', '英国富时100'],
  ['100.GDAXI', 'GDAXI', '德国DAX'],
];

const TENCENT_A = [
  ['sh000001', '上证指数'],
  ['sz399001', '深证成指'],
  ['sz399006', '创业板指'],
  ['sh000688', '科创50'],
  ['sh000300', '沪深300'],
  ['sh000905', '中证500'],
  ['sh000852', '中证1000'],
  ['bj899050', '北证50'],
];

const TENCENT_GLOBAL = [
  ['usDJI', 'DJI', '道琼斯'],
  ['usIXIC', 'IXIC', '纳斯达克'],
  ['usINX', 'SPX', '标普500'],
  ['hkHSI', 'HSI', '恒生指数'],
];

/** 腾讯行情兜底（东财不可用时保证首页仍有指数） */
async function fetchTencentIndexes(entries) {
  const quotes = await fetchQuotes(entries.map((e) => e[0])).catch(() => new Map());
  return entries
    .map(([symbol, codeOrName, fallbackName]) => {
      const q = quotes.get(symbol);
      if (!q || !q.price) return null;
      const code = fallbackName ? codeOrName : symbol;
      return {
        code,
        name: fallbackName || codeOrName,
        price: q.price,
        change: q.change,
        change_percent: round(q.change_percent, 2),
      };
    })
    .filter(Boolean);
}

async function fetchUlist(entries) {
  const secids = entries.map((e) => e[0]).join(',');
  const path =
    '/api/qt/ulist.np/get?fltt=2&invt=2' +
    `&fields=f1,f2,f3,f4,f12,f13,f14&secids=${encodeURIComponent(secids)}`;
  const json = await emJson(path, {
    headers: { Referer: 'https://quote.eastmoney.com/' },
    timeout: 8000,
  });
  const rows = json?.data?.diff || [];
  const bySecid = new Map();
  rows.forEach((r) => {
    const market = r.f13;
    const code = String(r.f12 ?? '');
    bySecid.set(`${market}.${code}`, r);
  });
  return entries
    .map(([secid, code, fallbackName]) => {
      const row = bySecid.get(secid) || bySecid.get(secid.replace(/^0\./, '0.'));
      if (!row) return null;
      const price = num(row.f2);
      if (!price) return null;
      return {
        code,
        name: fallbackName || row.f14 || code,
        price,
        change: num(row.f4),
        change_percent: round(num(row.f3), 2),
      };
    })
    .filter(Boolean);
}

export async function fetchMarketOverview() {
  const all = await fetchUlist([...A_INDEXES, ...GLOBAL_INDEXES]).catch(() => []);
  const aCodes = new Set(A_INDEXES.map((e) => e[1]));
  const emA = all.filter((r) => aCodes.has(r.code));
  const emGlobal = all.filter((r) => !aCodes.has(r.code));
  const aIndexes = emA.length ? emA : await fetchTencentIndexes(TENCENT_A);
  const global = emGlobal.length ? emGlobal : await fetchTencentIndexes(TENCENT_GLOBAL);
  return { data: [...aIndexes, ...global], a_share: aIndexes, global };
}
