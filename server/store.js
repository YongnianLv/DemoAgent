/* 进程内状态：监控池 / 信号 / 最近一次扫描结果 */

import { fetchHotMoney } from './sources/hotMoney.js';
import { CORE_ETFS } from './sources/etf.js';
import { fetchQuotes, isEtfCode } from './sources/quotes.js';
import { cnDate, cnTime, round, sessionInfo } from './lib/util.js';

const POOL_TTL = 10 * 60 * 1000;

const state = {
  pool: [],
  poolAt: 0,
  poolSources: new Map(),
  signals: [],
  lastScan: null,
};

function scoreOf(row) {
  const base = 5 + Number(row.main_ratio || 0) / 2 + Number(row.change_percent || 0) / 2;
  return Math.max(1, Math.min(10, Math.round(base)));
}

function upsert(rows, row) {
  if (!row.code) return;
  const found = rows.find((r) => r.code === row.code);
  if (found) {
    found.sources = [...new Set([...(found.sources || []), ...(row.sources || [])])];
    found.score = Math.max(found.score || 0, row.score || 0);
    if (row.price) {
      found.price = row.price;
      found.change_percent = row.change_percent;
    }
    return;
  }
  rows.push(row);
}

export async function getPool(force = false) {
  const fresh = state.pool.length && Date.now() - state.poolAt < POOL_TTL;
  if (!force && fresh) return snapshotPool();

  const rows = [];
  const hot = await fetchHotMoney(10).catch(() => ({ stocks: [], etfs: [] }));

  hot.stocks.slice(0, 10).forEach((s) => {
    upsert(rows, {
      code: s.code,
      name: s.name,
      price: s.price,
      change_percent: s.change_percent,
      asset: 'stock',
      sources: ['hot_stock'],
      score: scoreOf(s),
      main_net_yi: s.main_net_yi,
      main_ratio: s.main_ratio,
    });
  });

  hot.etfs.slice(0, 8).forEach((s) => {
    upsert(rows, {
      code: s.code,
      name: s.name,
      price: s.price,
      change_percent: s.change_percent,
      asset: 'etf',
      sources: ['hot_etf'],
      score: scoreOf(s),
      main_net_yi: s.main_net_yi,
      main_ratio: s.main_ratio,
    });
  });

  const coreCodes = CORE_ETFS.map(([c]) => c).filter((c) => !rows.some((r) => r.code === c));
  if (coreCodes.length) {
    const quotes = await fetchQuotes(coreCodes.slice(0, 10)).catch(() => new Map());
    coreCodes.slice(0, 10).forEach((code) => {
      const q = quotes.get(code);
      if (!q) return;
      upsert(rows, {
        code,
        name: q.name || code,
        price: q.price,
        change_percent: q.change_percent,
        asset: 'etf',
        sources: ['custom'],
        score: 6,
      });
    });
  }

  // 保留手工加入的标的
  state.pool.forEach((old) => {
    if ((old.sources || []).includes('custom') && !rows.some((r) => r.code === old.code)) {
      rows.push(old);
    }
  });

  state.pool = rows.slice(0, 24);
  state.poolAt = Date.now();
  state.poolSources = new Map(state.pool.map((r) => [r.code, r]));
  return snapshotPool();
}

function snapshotPool() {
  const info = sessionInfo();
  return {
    success: true,
    count: state.pool.length,
    stocks: state.pool,
    updated_at: state.pool.length ? `${cnDate(state.poolAt)} ${cnTime(state.poolAt)}` : '',
    session_label: info.label,
  };
}

export async function addManual(code, name) {
  const target = String(code || '').trim();
  if (!target) throw new Error('缺少代码');
  let displayName = name;
  let price = 0;
  let change = 0;
  try {
    const quotes = await fetchQuotes([target]);
    const q = quotes.get(target);
    if (q) {
      displayName = q.name || displayName;
      price = q.price;
      change = q.change_percent;
    }
  } catch {
    /* 行情失败不影响加入 */
  }
  state.pool = state.pool.filter((r) => r.code !== target);
  state.pool.unshift({
    code: target,
    name: displayName || target,
    price,
    change_percent: change,
    asset: isEtfCode(target) ? 'etf' : 'stock',
    sources: ['custom'],
    score: 7,
  });
  state.pool = state.pool.slice(0, 24);
  state.poolAt = Date.now();
  return snapshotPool();
}

export function removeManual(code) {
  const target = String(code || '').trim();
  state.pool = state.pool.filter((r) => r.code !== target);
  return snapshotPool();
}

export function poolCodes() {
  return state.pool.map((r) => r.code);
}

export function getSignals(limit = 40) {
  return state.signals.slice(0, Math.max(1, Number(limit) || 40));
}

export function addSignals(list) {
  const today = cnDate();
  const added = [];
  [...list].reverse().forEach((s) => {
    if (!s || !s.code) return;
    const exists = state.signals.some(
      (old) => old.code === s.code && old.signal_type === s.signal_type && String(old.date) === today,
    );
    if (exists) return;
    const row = {
      id: `${s.code}-${s.signal_type}-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
      date: today,
      created_at: `${today} ${cnTime()}:00`,
      ...s,
      price: s.price ? round(s.price, 3) : 0,
    };
    added.push(row);
  });
  state.signals = [...added.reverse(), ...state.signals].slice(0, 200);
  return added;
}

export function setLastScan(payload) {
  state.lastScan = { ...payload, saved_at: `${cnDate()} ${cnTime()}` };
}

export function getLastScan() {
  return state.lastScan;
}
