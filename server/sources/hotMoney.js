/* 主力资金榜：东方财富 clist */

import { emJson } from '../lib/http.js';
import { num, round, cached } from '../lib/util.js';
import { getEtfRank, CORE_ETFS } from './etf.js';
import { fetchQuotes } from './quotes.js';

const EM_HEADERS = { Referer: 'https://data.eastmoney.com/' };

const A_STOCK_FS = 'm:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23,m:0+t:81+s:2048';

const FIELDS = 'f2,f3,f12,f14,f62,f66,f69,f72,f75,f78,f81,f84,f87,f184';

function rowFromEm(r) {
  const mainFlow = num(r.f62);
  return {
    code: String(r.f12 ?? ''),
    name: String(r.f14 ?? ''),
    price: num(r.f2),
    change_percent: round(num(r.f3), 2),
    main_net_flow: mainFlow,
    main_net_yi: round(mainFlow / 1e8, 2),
    main_ratio: round(num(r.f184), 2),
    super_net_flow: num(r.f66),
    big_net_flow: num(r.f72),
    mid_net_flow: num(r.f78),
    small_net_flow: num(r.f84),
  };
}

async function fetchRank(fs, pz) {
  const path =
    '/api/qt/clist/get?pn=1&np=1&fltt=2&invt=2' +
    `&fid=f62&po=1&pz=${pz}&fs=${encodeURIComponent(fs)}&fields=${FIELDS}`;
  const json = await emJson(path, {
    headers: EM_HEADERS,
    timeout: 8000,
  });
  return (json?.data?.diff || []).map(rowFromEm).filter((r) => r.code);
}

/**
 * 主力资金 Top 榜
 * @param {number} top
 */
export async function fetchHotMoney(top = 8) {
  const pz = Math.min(Math.max(Number(top) || 8, 1), 30);
  const stocks = await cached(`hot:stocks:${pz}`, 60000, () =>
    fetchRank(A_STOCK_FS, pz).catch(() => []),
  );
  let etfs = (await getEtfRank({ limit: 80, sort: 'main_net_flow' })).slice(0, pz);
  if (!etfs.length) {
    // 资金榜不可用时，用核心 ETF 行情兜底
    const quotes = await fetchQuotes(CORE_ETFS.slice(0, pz).map(([c]) => c)).catch(() => new Map());
    etfs = [...quotes.values()].map((q) => ({
      code: q.code,
      name: q.name,
      price: q.price,
      change_percent: q.change_percent,
      main_net_flow: 0,
      main_net_yi: 0,
      main_ratio: 0,
    }));
  }
  return { stocks, etfs, updated_at: new Date().toISOString() };
}
