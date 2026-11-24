/* K 线：新浪日线 / 5 分钟线 + 简化做多信号 */

import { getText } from '../lib/http.js';
import { num, round } from '../lib/util.js';
import { tencentSymbol } from './quotes.js';

function sinaSymbol(code) {
  const symbol = tencentSymbol(code);
  return /^(sh|sz|bj)/.test(symbol) ? symbol : 'sh' + code;
}

/**
 * 拉取 K 线
 * @param {string} code
 * @param {{scale?: number, len?: number}} opts scale: 240=日线, 5=5分钟
 */
export async function fetchKlines(code, { scale = 240, len = 120 } = {}) {
  const symbol = sinaSymbol(code);
  const url =
    'https://quotes.sina.cn/cn/api/json_v2.php/CN_MarketDataService.getKLineData' +
    `?symbol=${symbol}&scale=${scale}&ma=no&datalen=${Math.min(Math.max(len, 30), 800)}`;
  const text = await getText(url, { timeout: 8000, retries: 0 });
  const start = text.indexOf('[');
  if (start < 0) return [];
  let rows;
  try {
    rows = JSON.parse(text.slice(start));
  } catch {
    return [];
  }
  if (!Array.isArray(rows)) return [];
  return rows
    .map((r) => ({
      date: String(r.day || r.date || ''),
      time: String(r.day || '').slice(11, 16),
      open: num(r.open),
      high: num(r.high),
      low: num(r.low),
      close: num(r.close),
      volume: num(r.volume),
    }))
    .filter((r) => r.close > 0);
}

function avg(rows, field) {
  if (!rows.length) return 0;
  return rows.reduce((acc, r) => acc + r[field], 0) / rows.length;
}

/** 日线做多：收盘站上 MA5、MA5 > MA20、量能温和放大 */
export function checkDailyLong(rows) {
  if (!rows || rows.length < 25) return null;
  const closes = rows.map((r) => r.close);
  const vols = rows.map((r) => r.volume);
  const ma5 = closes.slice(-5).reduce((a, b) => a + b, 0) / 5;
  const ma20 = closes.slice(-20).reduce((a, b) => a + b, 0) / 20;
  const last = rows[rows.length - 1];
  const prevAvgVol = vols.slice(-6, -1).reduce((a, b) => a + b, 0) / 5 || 1;
  const volRatio = last.volume / prevAvgVol;
  const priceUp = last.close > closes[closes.length - 2];
  if (!(ma5 > ma20 && last.close >= ma5 && priceUp && volRatio >= 1.05)) return null;
  return {
    ma5: round(ma5, 3),
    ma20: round(ma20, 3),
    volume_ratio: round(volRatio, 2),
    detail: `收盘站上MA5，MA5>MA20，量能放大 ${round(volRatio, 2)} 倍`,
  };
}

/** 5 分钟放量：最后一根量能显著放大且收红 */
export function checkVolumeSpike(rows) {
  if (!rows || rows.length < 22) return null;
  const vols = rows.map((r) => r.volume);
  const last = rows[rows.length - 1];
  const prev = rows[rows.length - 2];
  const avgVol = avg(rows.slice(-21, -1), 'volume') || 1;
  const ratio = last.volume / avgVol;
  const up = last.close > prev.close;
  if (!(ratio >= 2.2 && up)) return null;
  return {
    time: last.time || last.date.slice(11, 16),
    volume_ratio: round(ratio, 2),
    detail: `5分钟量能放大 ${round(ratio, 1)} 倍`,
  };
}

/**
 * 扫描单只标的
 * @returns {Promise<{code:string, price:number, date:string, kline:object|null, volume:object|null}>}
 */
export async function scanSymbol(code) {
  const daily = await fetchKlines(code, { scale: 240, len: 120 }).catch(() => []);
  const kline = checkDailyLong(daily);
  let volume = null;
  if (kline) {
    const min5 = await fetchKlines(code, { scale: 5, len: 80 }).catch(() => []);
    volume = checkVolumeSpike(min5);
  }
  const last = daily[daily.length - 1];
  return {
    code,
    price: last?.close || 0,
    date: last?.date?.slice(0, 10) || '',
    kline,
    volume,
  };
}
