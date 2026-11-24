/* 监控类接口：监控池、信号、手动加入、扫描、今日机会 */

import { cached, mapLimit, cnDate, cnTime, round, sessionInfo } from '../lib/util.js';
import { fetchEtfData, CORE_ETFS } from '../sources/etf.js';
import { fetchQuotes } from '../sources/quotes.js';
import { scanSymbol } from '../sources/kline.js';
import {
  getPool,
  addManual,
  removeManual,
  poolCodes,
  getSignals,
  addSignals,
  setLastScan,
} from '../store.js';

export async function watchlist(query) {
  const force = String(query.get('refresh') || '') === 'true';
  return getPool(force);
}

export async function watchlistManual(body) {
  const { code, name } = body || {};
  return addManual(code, name);
}

export async function watchlistRemove(body) {
  const { code } = body || {};
  return removeManual(code);
}

export async function signals(query) {
  const limit = Number(query.get('limit') || 40);
  return { success: true, data: getSignals(limit) };
}

/** 扫描监控池：日线做多 + 5 分钟放量 */
export async function scan() {
  const started = Date.now();
  const pool = await getPool(false).catch(() => ({ stocks: [] }));
  const names = new Map((pool.stocks || []).map((s) => [s.code, s.name]));
  const codes = [...new Set([...(pool.stocks || []).map((s) => s.code), ...CORE_ETFS.map(([c]) => c)])].slice(0, 18);

  const results = await mapLimit(codes, 4, async (code) => {
    const r = await scanSymbol(code);
    return { ...r, name: names.get(code) || code };
  });

  const found = [];
  results.forEach((r) => {
    if (r.status !== 'fulfilled') return;
    const v = r.value;
    if (v.kline) {
      found.push({
        code: v.code,
        name: v.name,
        signal_type: 'long',
        price: v.price,
        note: v.kline.detail,
      });
    }
    if (v.volume) {
      found.push({
        code: v.code,
        name: v.name,
        signal_type: 'volume',
        price: v.price,
        note: v.volume.detail,
      });
    }
  });

  const added = addSignals(found);
  setLastScan({ scanned: codes.length, at: `${cnDate()} ${cnTime()}` });
  return {
    success: true,
    count: added.length,
    data: added,
    scanned: codes.length,
    duration_ms: Date.now() - started,
  };
}

function toBsRows(rows) {
  const items = [];
  rows.forEach((r) => {
    const ratio = Number(r.main_ratio || 0);
    const flowYi = Number(r.main_net_flow || 0) / 1e8;
    if (!r.price || !Number.isFinite(ratio) || ratio === 0) return;
    if (Math.abs(ratio) < 3 || Math.abs(flowYi) < 0.05) return;
    items.push({
      code: r.code,
      name: r.name,
      side: ratio > 0 ? 'buy' : 'sell',
      kind: 'bs',
      mark: ratio > 0 ? 'B' : 'S',
      date: cnDate(),
      time: '',
      price: r.price,
      main_ratio: ratio,
      detail: `主力净流入 ${flowYi >= 0 ? '+' : ''}${flowYi.toFixed(2)} 亿，净占比 ${ratio.toFixed(1)}%`,
      confluence: ratio > 0 ? ['主力资金'] : [],
      conflict: [],
    });
  });
  return items
    .sort((a, b) => Math.abs(b.main_ratio) - Math.abs(a.main_ratio))
    .slice(0, 8);
}

/** 今日机会：资金榜 + 核心 ETF 的 K 线/量能信号 */
export async function opportunities(query) {
  const limit = Number(query.get('limit') || 40);
  const etf = await fetchEtfData({ limit: 80, sort: 'main_net_flow' }).catch(() => ({ data: [] }));
  const rows = etf.data || [];

  // 东财资金榜不可用时，用腾讯行情保证页面仍有涨幅榜可看
  let quoteRows = rows;
  if (!quoteRows.length) {
    const quotes = await fetchQuotes(CORE_ETFS.map(([c]) => c)).catch(() => new Map());
    quoteRows = [...quotes.values()].map((q) => ({
      code: q.code,
      name: q.name,
      price: q.price,
      change_percent: q.change_percent,
      main_net_flow: 0,
      amount_yi: round((q.amount * 1e4) / 1e8, 2),
      main_ratio: 0,
    }));
  }

  const movers = quoteRows
    .filter((r) => Number.isFinite(r.change_percent))
    .slice()
    .sort((a, b) => b.change_percent - a.change_percent)
    .slice(0, 5)
    .map((r) => ({
      code: r.code,
      name: r.name,
      change_pct: r.change_percent,
      main_net_yi: Number.isFinite(r.main_net_flow) && r.main_net_flow ? Number((r.main_net_flow / 1e8).toFixed(2)) : null,
    }));

  const totalFlowYi = rows.reduce((acc, r) => acc + Number(r.main_net_flow || 0), 0) / 1e8;

  const items = toBsRows(rows).slice(0, 8);

  const scanCodes = [
    ...CORE_ETFS.slice(0, 8).map(([c]) => c),
    ...quoteRows.slice(0, 4).map((r) => r.code),
  ];
  const uniqueCodes = [...new Set(scanCodes)].slice(0, 10);
  const scanResults = await mapLimit(uniqueCodes, 4, async (code) => {
    const r = await scanSymbol(code);
    return { ...r, name: quoteRows.find((x) => x.code === code)?.name || code };
  });
  scanResults.forEach((r) => {
    if (r.status !== 'fulfilled') return;
    const v = r.value;
    if (v.kline) {
      items.push({
        code: v.code,
        name: v.name,
        side: 'buy',
        kind: 'kline',
        mark: 'K',
        date: v.date,
        price: v.price,
        detail: v.kline.detail,
        confluence: [],
        conflict: [],
      });
    }
    if (v.volume) {
      items.push({
        code: v.code,
        name: v.name,
        side: 'buy',
        kind: 'volume',
        mark: '量',
        date: v.date,
        time: v.volume.time,
        price: v.price,
        detail: v.volume.detail,
        confluence: [],
        conflict: [],
      });
    }
  });

  const info = sessionInfo();
  if (!items.length) {
    // 兜底：用涨幅榜给出可点击的观察名单
    quoteRows
      .filter((r) => r.change_percent > 0)
      .slice(0, 6)
      .forEach((r) => {
        items.push({
          code: r.code,
          name: r.name,
          side: 'buy',
          kind: 'bs',
          mark: 'B',
          date: cnDate(),
          price: r.price,
          main_ratio: r.main_ratio,
          detail: `涨幅 ${Number(r.change_percent).toFixed(2)}%，成交额 ${Number(r.amount_yi || 0).toFixed(1)} 亿`,
          confluence: [],
          conflict: [],
        });
      });
  }

  const counts = {
    bs_buy: items.filter((r) => r.kind === 'bs' && r.side === 'buy').length,
    bs_sell: items.filter((r) => r.kind === 'bs' && r.side === 'sell').length,
    kline: items.filter((r) => r.kind === 'kline').length,
    volume: items.filter((r) => r.kind === 'volume').length,
  };

  const now = `${cnDate()} ${cnTime()}`;
  return {
    success: true,
    items: items.slice(0, Math.max(4, Math.min(limit, 40))),
    counts,
    scanned: quoteRows.length + uniqueCodes.length,
    updated_at: now,
    session_label: info.label,
    warming: false,
    movers: {
      gainers: movers,
      flow_yi: Number(totalFlowYi.toFixed(2)),
      flow_text:
        Math.abs(totalFlowYi) >= 0.01
          ? `ETF 合计主力净${totalFlowYi >= 0 ? '流入' : '流出'} ${Math.abs(totalFlowYi).toFixed(1)} 亿元`
          : '',
    },
  };
}

export async function opportunityCache(query) {
  const key = 'monitor:opportunities';
  return cached(key, 5 * 60 * 1000, () => opportunities(query), String(query.get('refresh') || '') === 'true');
}
