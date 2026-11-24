/* 其他接口：数据中心、回测、配置、设置、登录、健康检查 */

import { emJson } from '../lib/http.js';
import { cnDate, cnTime, num, round, sessionInfo } from '../lib/util.js';
import { fetchKlines } from '../sources/kline.js';
import { fetchQuote } from '../sources/quotes.js';

const EM_HEADERS = { Referer: 'https://data.eastmoney.com/' };

export const GROUPS = {
  funds: '💰 资金流向',
  market: '📊 市场数据',
  finance: '📋 财务数据',
  rank: '📈 数据排行',
};

export const MODULES = {
  ggzjl: { name: '个股资金流', group: 'funds' },
  hyzjl: { name: '行业资金', group: 'funds' },
  gnzjl: { name: '概念资金', group: 'funds' },
  ddzz: { name: '大单追踪', group: 'funds' },
  longhu: { name: '龙虎榜', group: 'market' },
  dzjy: { name: '大宗交易', group: 'market' },
  rzrq: { name: '融资融券', group: 'market' },
  xsjj: { name: '限售解禁', group: 'market' },
  ggsyl: { name: '个股市盈率', group: 'market' },
  zdfph: { name: '领涨个股', group: 'market' },
  ggsd: { name: '公告速递', group: 'market' },
  abgbj: { name: 'AB股比价', group: 'market' },
  ahgbj: { name: 'AH股比价', group: 'market' },
  jgzy: { name: '机构专用', group: 'market' },
  yjyg: { name: '业绩预告', group: 'finance' },
  yjgg: { name: '业绩公告', group: 'finance' },
  yjkb: { name: '业绩快报', group: 'finance' },
  yypl: { name: '业绩披露时间', group: 'finance' },
  sgpx: { name: '送股派息', group: 'finance' },
  ggjy: { name: '高管持股', group: 'finance' },
  xzjp: { name: '险资举牌', group: 'finance' },
  cxg: { name: '创出新高', group: 'rank' },
  cxd: { name: '创新低', group: 'rank' },
  xstp: { name: '向上突破', group: 'rank' },
  xxtp: { name: '向下突破', group: 'rank' },
  cxfl: { name: '持续放量', group: 'rank' },
  cxsl: { name: '持续缩量', group: 'rank' },
  lxsz: { name: '连续上涨', group: 'rank' },
  lxxd: { name: '连续下跌', group: 'rank' },
  ljqs: { name: '量价齐升', group: 'rank' },
  ljqd: { name: '量价齐跌', group: 'rank' },
};

const A_STOCK_FS = 'm:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23';

const money = (v) => {
  const n = num(v);
  if (!n) return '--';
  const yi = n / 1e8;
  if (Math.abs(yi) >= 0.01) return `${yi >= 0 ? '+' : ''}${yi.toFixed(2)}亿`;
  return `${(n / 1e4).toFixed(0)}万`;
};
const pct = (v) => {
  const n = num(v);
  return Number.isFinite(n) ? `${n >= 0 ? '+' : ''}${n.toFixed(2)}%` : '--';
};
const price = (v) => {
  const n = num(v);
  return n ? n.toFixed(2) : '--';
};
const ratio = (v) => {
  const n = num(v);
  return Number.isFinite(n) ? `${n.toFixed(2)}%` : '--';
};
const amount = (v) => {
  const n = num(v);
  return n ? `${(n / 1e8).toFixed(2)}亿` : '--';
};

const MODULE_SPECS = {
  ggzjl: {
    name: '个股资金流',
    fs: A_STOCK_FS,
    fid: 'f62',
    fields: 'f2,f3,f12,f14,f62,f66,f72,f78,f184',
    columns: [
      ['代码', 'f12', (v) => String(v ?? '')],
      ['名称', 'f14', (v) => String(v ?? '')],
      ['最新价', 'f2', price],
      ['涨跌幅', 'f3', pct],
      ['主力净流入', 'f62', money],
      ['主力净占比', 'f184', ratio],
      ['超大单净流入', 'f66', money],
      ['大单净流入', 'f72', money],
    ],
  },
  hyzjl: {
    name: '行业资金',
    fs: 'm:90+t:2',
    fid: 'f62',
    fields: 'f3,f12,f14,f62,f66,f72,f78,f184',
    columns: [
      ['代码', 'f12', (v) => String(v ?? '')],
      ['行业', 'f14', (v) => String(v ?? '')],
      ['涨跌幅', 'f3', pct],
      ['主力净流入', 'f62', money],
      ['主力净占比', 'f184', ratio],
      ['超大单净流入', 'f66', money],
      ['大单净流入', 'f72', money],
    ],
  },
  gnzjl: {
    name: '概念资金',
    fs: 'm:90+t:3',
    fid: 'f62',
    fields: 'f3,f12,f14,f62,f66,f72,f78,f184',
    columns: [
      ['代码', 'f12', (v) => String(v ?? '')],
      ['概念', 'f14', (v) => String(v ?? '')],
      ['涨跌幅', 'f3', pct],
      ['主力净流入', 'f62', money],
      ['主力净占比', 'f184', ratio],
      ['超大单净流入', 'f66', money],
      ['大单净流入', 'f72', money],
    ],
  },
  zdfph: {
    name: '领涨个股',
    fs: A_STOCK_FS,
    fid: 'f3',
    fields: 'f2,f3,f6,f8,f12,f14',
    columns: [
      ['代码', 'f12', (v) => String(v ?? '')],
      ['名称', 'f14', (v) => String(v ?? '')],
      ['最新价', 'f2', price],
      ['涨跌幅', 'f3', pct],
      ['换手率', 'f8', ratio],
      ['成交额', 'f6', amount],
    ],
  },
};

export async function datacenterModules() {
  const moduleKeys = {};
  Object.entries(MODULES).forEach(([key, meta]) => {
    if (!moduleKeys[meta.group]) moduleKeys[meta.group] = [];
    moduleKeys[meta.group].push(key);
  });
  return { success: true, groups: GROUPS, modules: MODULES, module_keys: moduleKeys };
}

async function fetchModuleRows(spec) {
  const path =
    '/api/qt/clist/get?pn=1&np=1&fltt=2&invt=2' +
    `&fid=${spec.fid}&po=1&pz=30&fs=${encodeURIComponent(spec.fs)}&fields=${spec.fields}`;
  const json = await emJson(path, {
    headers: EM_HEADERS,
    timeout: 8000,
  });
  return (json?.data?.diff || []).slice(0, 30);
}

export async function datacenter(query) {
  const module = String(query.get('module') || '').trim();
  if (!module) return { success: false, msg: '缺少模块参数' };
  const meta = MODULES[module];
  const spec = MODULE_SPECS[module];
  if (!meta) return { success: false, msg: '未知模块' };
  if (!spec) {
    return {
      success: true,
      ok: false,
      module,
      name: meta.name,
      msg: '该模块在云端演示版暂未开放，可先查看资金流向 / 领涨个股',
      columns: [],
      rows: [],
    };
  }
  try {
    const raw = await fetchModuleRows(spec);
    const columns = spec.columns.map(([label]) => label);
    const rows = raw.map((r) => {
      const row = {};
      spec.columns.forEach(([label, field, fmt]) => {
        row[label] = fmt ? fmt(r[field]) : String(r[field] ?? '');
      });
      return row;
    });
    return {
      success: true,
      ok: true,
      module,
      name: spec.name,
      columns,
      rows,
      count: rows.length,
      updated_at: `${cnDate()} ${cnTime()}`,
      msg: rows.length ? '' : '暂无数据',
    };
  } catch (error) {
    const busy = /COOLDOWN|fetch failed|all hosts|abort/i.test(error.message || '');
    return {
      success: true,
      ok: false,
      module,
      name: spec.name,
      msg: busy ? '数据源繁忙，请稍后重试' : '取数失败，请稍后重试',
      columns: [],
      rows: [],
    };
  }
}

/* ---------------- 回测：MA5/MA20 均线策略 ---------------- */

export async function backtest(query) {
  const code = String(query.get('code') || '').trim();
  const start = String(query.get('start') || '').trim();
  if (!code) return { success: false, msg: '请输入代码' };

  const rows = await fetchKlines(code, { scale: 240, len: 500 });
  if (rows.length < 40) return { success: false, msg: 'K 线数据不足，无法回测' };

  const quote = await fetchQuote(code).catch(() => null);
  const bars = start ? rows.filter((r) => r.date >= start) : rows;
  if (bars.length < 30) return { success: false, msg: '回测区间数据不足' };

  const trades = [];
  let holding = null;
  let capital = 100000;
  let peak = capital;
  let maxDrawdown = 0;
  const equity = [];

  for (let i = 20; i < bars.length; i += 1) {
    const slice = bars.slice(i - 19, i + 1);
    const prevSlice = bars.slice(i - 20, i);
    const ma20 = slice.reduce((a, b) => a + b.close, 0) / 20;
    const prevMa20 = prevSlice.reduce((a, b) => a + b.close, 0) / 20;
    const ma5 = bars.slice(i - 4, i + 1).reduce((a, b) => a + b.close, 0) / 5;
    const prevMa5 = bars.slice(i - 5, i).reduce((a, b) => a + b.close, 0) / 5;
    const bar = bars[i];

    if (!holding && ma5 > ma20 && prevMa5 <= prevMa20) {
      holding = { buy_date: bar.date.slice(0, 10), buy_price: bar.close };
    } else if (holding && ma5 < ma20) {
      const profitPct = ((bar.close - holding.buy_price) / holding.buy_price) * 100;
      capital *= 1 + profitPct / 100;
      trades.push({
        ...holding,
        sell_date: bar.date.slice(0, 10),
        sell_price: bar.close,
        profit_pct: round(profitPct, 2),
      });
      holding = null;
    }

    const mark = holding ? (bar.close / holding.buy_price) * capital : capital;
    peak = Math.max(peak, mark);
    maxDrawdown = Math.max(maxDrawdown, ((peak - mark) / peak) * 100);
    equity.push({ x: bar.date.slice(0, 10), y: round(mark, 2) });
  }

  if (holding) {
    const last = bars[bars.length - 1];
    const profitPct = ((last.close - holding.buy_price) / holding.buy_price) * 100;
    trades.push({ ...holding, sell_date: '', sell_price: last.close, profit_pct: round(profitPct, 2) });
  }

  const wins = trades.filter((t) => t.profit_pct > 0).length;
  const totalReturn = ((capital - 100000) / 100000) * 100;

  return {
    success: true,
    code,
    name: quote?.name || code,
    trades,
    summary: {
      win_rate: trades.length ? round((wins / trades.length) * 100, 2) : 0,
      total_return_pct: round(totalReturn, 2),
      max_drawdown_pct: round(maxDrawdown, 2),
      final_capital: round(capital, 2),
      trade_count: trades.length,
    },
    equity,
  };
}

export async function strategyStats() {
  return { success: true, data: [] };
}

export async function strategyStatsByCode() {
  return { success: true, data: null, msg: '云端演示版暂不保存策略统计' };
}

/* ---------------- 配置 / 设置 / 登录 ---------------- */

export async function appConfig() {
  return {
    success: true,
    version: '4.0.0-cloud',
    llm_enabled: false,
    auth_enabled: false,
    user: null,
    trading_session: sessionInfo(),
    etf_top_n: 300,
    build_time: `${cnDate()} ${cnTime()}`,
  };
}

export async function settings() {
  return {
    success: true,
    llm: { enabled: false, model: '', base_url: '', has_api_key: false },
    auth: { enabled: false },
    monitor: { interval_minutes: 5, auto_scan: false },
    version: '4.0.0-cloud',
  };
}

export async function settingsLlm() {
  return { success: false, msg: '云端演示版不支持在线修改大模型配置' };
}

export async function settingsLlmTest() {
  return { success: false, msg: '云端演示版未接入大模型，当前使用规则研判' };
}

export async function login() {
  return { success: false, msg: '云端演示版未开启登录' };
}

export async function logout() {
  return { success: true };
}

export async function me() {
  return { success: true, user: null };
}

export async function health() {
  return { success: true, ok: true, ts: Date.now() };
}
