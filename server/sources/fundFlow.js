/* 资金流向：东方财富 push2his 日线资金流 */

import { getJson } from '../lib/http.js';
import { num, round, cnDate, cnTime } from '../lib/util.js';
import { fetchQuote, isEtfCode, tencentSymbol } from './quotes.js';

function toSecid(code) {
  const symbol = tencentSymbol(code);
  if (symbol.startsWith('sh')) return '1.' + symbol.slice(2);
  if (symbol.startsWith('bj')) return '0.' + symbol.slice(2);
  return '0.' + symbol.replace(/^sz/, '');
}

const FIELDS2 = 'f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61,f62,f63,f64,f65';

function parseKlines(klines) {
  return (klines || [])
    .map((line) => {
      const p = String(line).split(',');
      if (p.length < 13) return null;
      return {
        date: p[0],
        main_net: num(p[1]),
        small_net: num(p[2]),
        mid_net: num(p[3]),
        big_net: num(p[4]),
        super_net: num(p[5]),
        main_ratio: round(num(p[6]), 2),
        small_ratio: round(num(p[7]), 2),
        mid_ratio: round(num(p[8]), 2),
        big_ratio: round(num(p[9]), 2),
        super_ratio: round(num(p[10]), 2),
        close: num(p[11]),
        change_pct: round(num(p[12]), 2),
      };
    })
    .filter(Boolean);
}

/** 单标的资金流详情 */
export async function fetchFundFlow(code) {
  const target = String(code || '').trim();
  if (!target) throw new Error('缺少代码');
  const secid = toSecid(target);
  const url =
    'https://push2his.eastmoney.com/api/qt/stock/fflow/daykline/get?lmt=0&klt=101' +
    `&secid=${secid}&fields1=f1,f2,f3,f7&fields2=${FIELDS2}`;
  const json = await getJson(url, {
    headers: { Referer: 'https://data.eastmoney.com/' },
    timeout: 10000,
    retries: 2,
  });
  const klines = parseKlines(json?.data?.klines);
  if (!klines.length) throw new Error('暂无资金流数据');

  const quote = await fetchQuote(target).catch(() => null);
  const latest = klines[klines.length - 1];
  const isEtf = isEtfCode(target) || /ETF/i.test(quote?.name || json?.data?.name || '');

  const sumMain = (days) =>
    round(
      klines
        .slice(Math.max(0, klines.length - days))
        .reduce((acc, row) => acc + row.main_net, 0) / 1e8,
      2,
    );

  const today = {
    date: latest.date,
    close: quote?.price || latest.close,
    change_pct: quote?.change_percent ?? latest.change_pct,
    main_net_yi: round(latest.main_net / 1e8, 2),
    main_ratio: latest.main_ratio,
    super_net_wan: round(latest.super_net / 1e4, 2),
    super_ratio: latest.super_ratio,
    big_net_yi: round(latest.big_net / 1e8, 2),
    big_ratio: latest.big_ratio,
    mid_net_wan: round(latest.mid_net / 1e4, 2),
    mid_ratio: latest.mid_ratio,
    small_net_wan: round(latest.small_net / 1e4, 2),
    small_ratio: latest.small_ratio,
    realtime: false,
  };

  return {
    success: true,
    code: String(quote?.market_code || target),
    name: quote?.name || json?.data?.name || target,
    is_etf: isEtf,
    updated_at: `${cnDate()} ${cnTime()}`,
    degraded: latest.date !== cnDate(),
    today,
    accum: {
      '3d': sumMain(3),
      '5d': sumMain(5),
      '20d': sumMain(20),
      '60d': sumMain(60),
    },
    history: klines
      .slice(-90)
      .reverse()
      .map((row) => ({
        date: row.date,
        close: row.close,
        change_pct: row.change_pct,
        main_net_wan: round(row.main_net / 1e4, 2),
        main_net_yi: round(row.main_net / 1e8, 2),
        main_ratio: row.main_ratio,
        super_net_wan: round(row.super_net / 1e4, 2),
        big_net_yi: round(row.big_net / 1e8, 2),
        mid_net_wan: round(row.mid_net / 1e4, 2),
        small_net_wan: round(row.small_net / 1e4, 2),
      })),
    signals: {},
  };
}

/** 标的搜索：东财 suggest，优先 ETF / 个股 */
export async function searchSymbols(keyword, limit = 8) {
  const q = String(keyword || '').trim();
  if (!q) return [];
  const url =
    'https://searchapi.eastmoney.com/api/suggest/get?type=14&token=D43BF722C8E33BDC906FB84D85E326E8' +
    `&count=${Math.min(limit * 3, 30)}&input=${encodeURIComponent(q)}`;
  const json = await getJson(url, { timeout: 8000 });
  const items = json?.QuotationCodeTable?.Data || [];
  return items
    .filter((it) => it && it.Code && it.Name)
    .map((it) => ({
      code: String(it.Code),
      name: String(it.Name),
      type: it.SecurityTypeName || '',
      is_etf: isEtfCode(it.Code) || /ETF|LOF/i.test(it.Name || ''),
    }))
    .slice(0, Math.min(limit, 10));
}
