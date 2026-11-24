/**
 * 东方财富数据层
 *
 * 全部函数直连东财公开接口，返回结构与原来的 Flask `/api/*` **保持一致**，
 * 这样页面上的 fmt.xxxVM 视图模型不用改。
 *
 * 接口一览：
 *   clist/get          榜单（按任意字段排序）
 *   ulist.np/get       按 secid 批量取行情（用于搜索命中的标的）
 *   ZJLX/getDBHistoryData   个股/ETF 历史资金流
 *   suggest/get        标的搜索建议
 *   getFastNewsList    7x24 快讯
 *
 * 约定：东财对「无数据」返回字符串 "-"（不是 null），所有数值统一走 num() 收敛，
 * 否则 `or 0` 会被击穿，最后表现为 NaN 或整行空白。
 */
const {
  EM_UT, EM_PUSH_HOSTS, EM_FLOW_HOSTS, EM_SEARCH, EM_NEWS, EM_FS
} = require('../config/index');
const { get, tryHosts } = require('./http');

/* ---------------- 基础工具 ---------------- */

/** 东财数值归一化："-" / "" / null → 0 */
function num(v) {
  if (v === null || v === undefined || v === '' || v === '-') return 0;
  const x = Number(v);
  return isFinite(x) ? x : 0;
}

/** 6 位代码 → 东财 secid 前缀：0=深 1=沪 2=北 */
function marketOf(code) {
  const c = String(code || '');
  if (c.length < 6) return '0';
  const h = c.charAt(0);
  if (h === '5' || h === '6' || h === '7' || h === '9') return '1';
  if (h === '8' || h === '4') return '2';
  return '0';
}

/** 6 位代码 → secid（如 510300 → 1.510300） */
function secid(code) {
  return marketOf(code) + '.' + String(code || '');
}

/** 5/15/16/18 开头视为场内基金 */
function isEtfCode(code) {
  const c = String(code || '');
  return /^\d{6}$/.test(c) && /^(5|15|16|18)/.test(c);
}

function pad2(v) {
  return v < 10 ? '0' + v : '' + v;
}

/** 当前时间字符串（本地） */
function nowText() {
  const d = new Date();
  return d.getFullYear() + '-' + pad2(d.getMonth() + 1) + '-' + pad2(d.getDate()) +
    ' ' + pad2(d.getHours()) + ':' + pad2(d.getMinutes()) + ':' + pad2(d.getSeconds());
}

/* ---------------- 榜单 / 批量行情 ---------------- */

/**
 * 东财 clist 榜单
 *
 * @param {object} p
 * @param {string} p.fs      板块过滤串，见 config.EM_FS
 * @param {string} p.fields  需要的字段，逗号分隔
 * @param {string} [p.fid]   排序字段，默认 f62（主力净流入）
 * @param {number} [p.pz]    条数
 * @param {number} [p.pn]    页码，从 1 开始
 * @param {boolean} [p.asc]  是否升序
 */
async function clist(p) {
  const query =
    'pn=' + (p.pn || 1) +
    '&pz=' + (p.pz || 20) +
    '&po=' + (p.asc ? 0 : 1) +
    '&np=1&ut=' + EM_UT +
    '&fltt=2&invt=2' +
    '&fid=' + (p.fid || 'f62') +
    '&fs=' + encodeURIComponent(p.fs) +
    '&fields=' + p.fields;

  const data = await tryHosts(EM_PUSH_HOSTS, function (host) {
    return host + '/api/qt/clist/get?' + query;
  }, {
    timeout: 15000,
    header: { Referer: 'https://quote.eastmoney.com/' },
    // 断连时东财可能返回 200 + 空体，这里把「没有 diff」也当作失败
    isOk: function (d) { return !!(d && d.data && d.data.diff); }
  });

  return {
    total: num(data.data.total),
    rows: data.data.diff || []
  };
}

/** 按 secid 批量取行情（最多 ~50 个） */
async function quotesBySecids(secids, fields) {
  const query =
    'fltt=2&invt=2&ut=' + EM_UT +
    '&fields=' + (fields || 'f2,f3,f4,f12,f13,f14,f62,f184') +
    '&secids=' + secids.join(',');

  const data = await tryHosts(EM_PUSH_HOSTS, function (host) {
    return host + '/api/qt/ulist.np/get?' + query;
  }, {
    timeout: 12000,
    header: { Referer: 'https://quote.eastmoney.com/' },
    isOk: function (d) { return !!(d && d.data && d.data.diff); }
  });
  return data.data.diff || [];
}

/* ---------------- 资金榜（今日 / 资金页用） ---------------- */

/**
 * 主力净流入榜：个股 + ETF
 * 返回 { stocks: [...], etfs: [...], updated_at }
 */
async function hotMoney(top) {
  const n = top || 10;
  const stockFields = 'f2,f3,f12,f14,f18,f62,f184';

  const tasks = [
    clist({ fs: EM_FS.stocks, fields: stockFields, fid: 'f62', pz: n * 3 }),
    clist({ fs: EM_FS.funds, fields: stockFields, fid: 'f62', pz: n * 4 })
  ];
  const res = await Promise.all(tasks.map(function (p) {
    return p.then(function (v) { return v; }).catch(function () { return { rows: [] }; });
  }));

  const stocks = [];
  const etfs = [];

  (res[0].rows || []).forEach(function (r) {
    const name = String(r.f14 || '');
    if (!r.f12 || /ST/i.test(name)) return;
    if (isEtfCode(r.f12)) return;
    if (stocks.length >= n) return;
    stocks.push(rowOf(r));
  });

  (res[1].rows || []).forEach(function (r) {
    if (!r.f12 || !isEtfCode(r.f12)) return;
    if (etfs.length >= n) return;
    etfs.push(rowOf(r));
  });

  return { stocks: stocks, etfs: etfs, updated_at: nowText() };
}

/** clist 行 → 榜单/行情统一结构 */
function rowOf(r) {
  // 盘前 / 停牌时东财给的是 "-"，此时资金应该是「无数据」而不是「0」——
  // 0 会被页面渲染成 "0"，看起来像真的净额为 0
  const hasFlow = hasValue(r.f62);
  return {
    code: String(r.f12 || ''),
    name: String(r.f14 || ''),
    // 盘前 f2 为 "-"（今日还没成交），退回 f18 昨收，避免整屏 0.000
    price: num(r.f2) || num(r.f18),
    prev_close: num(r.f18),
    change_percent: num(r.f3),
    change: num(r.f4),
    main_net_flow: hasFlow ? num(r.f62) : null,
    main_flow_ratio: hasFlow ? num(r.f184) : null,
    main_inflow_rate: hasFlow ? num(r.f184) : null,
    turnover_rate: num(r.f8),
    volume_ratio: num(r.f10),
    amplitude: num(r.f7),
    wb_ratio: num(r.f191)
  };
}

/** 东财字段是否真的有值（"-" / 缺失都算没有） */
function hasValue(v) {
  return v !== null && v !== undefined && v !== '' && v !== '-';
}

/* ---------------- ETF 列表（行情页） ---------------- */

/** 排序键 → 东财字段 */
const SORT_FIELD = {
  change_percent: 'f3',
  main_net_flow: 'f62',
  turnover_rate: 'f8',
  volume_ratio: 'f10',
  wb_ratio: 'f191'
};

const ETF_FIELDS = 'f2,f3,f7,f8,f10,f12,f14,f18,f62,f184,f191';

/**
 * A 股 ETF 列表
 *
 * @param {object} [p]
 * @param {number} [p.limit]  每页条数
 * @param {number} [p.offset] 偏移
 * @param {string} [p.sort]   排序键（见 SORT_FIELD）
 * @param {boolean} [p.asc]
 * @param {string} [p.search] 代码或名称关键词
 */
async function etfList(p) {
  const o = p || {};
  const limit = o.limit || 20;
  const offset = o.offset || 0;
  const keyword = String(o.search || '').trim();

  if (keyword) {
    const hits = await search(keyword, Math.min(limit, 20));
    const list = (hits.data || []).map(function (h) {
      return Object.assign({}, h, { asset: undefined });
    });
    return {
      success: true,
      total: list.length,
      offset: 0,
      limit: limit,
      flow_ready: true,
      data: list
    };
  }

  const page = Math.floor(offset / limit) + 1;
  const res = await clist({
    fs: EM_FS.funds,
    fields: ETF_FIELDS,
    fid: SORT_FIELD[o.sort] || 'f62',
    asc: !!o.asc,
    pz: limit,
    pn: page
  });

  const rows = (res.rows || []).filter(function (r) { return isEtfCode(r.f12); }).map(rowOf);
  const flowReady = rows.some(function (r) {
    return typeof r.main_net_flow === 'number' && r.main_net_flow !== 0;
  });

  return {
    success: true,
    total: res.total || rows.length,
    offset: offset,
    limit: limit,
    flow_ready: flowReady,
    data: rows
  };
}

/* ---------------- 标的搜索 ---------------- */

/**
 * 名称 / 代码搜索（东财 suggest）
 * 返回 { success, data: [{code, name, asset, category}] }
 */
async function search(q, limit) {
  const keyword = String(q || '').trim();
  if (!keyword) return { success: true, data: [] };

  const url = EM_SEARCH + '/api/suggest/get?input=' + encodeURIComponent(keyword) +
    '&type=14&token=D43BF722C8E33BDC906FB84D85E326E8&count=' + (limit || 12);

  let json = null;
  try {
    json = await get(url, { timeout: 10000, header: { Referer: 'https://www.eastmoney.com/' } });
  } catch (e) {
    return { success: true, data: [] };
  }

  const raw = (json && json.QuotationCodeTable && json.QuotationCodeTable.Data) || [];
  const out = [];
  raw.forEach(function (it) {
    const code = String(it.Code || '');
    if (!/^\d{6}$/.test(code)) return;          // 只要沪深 6 位代码
    if (out.length >= (limit || 12)) return;
    out.push({
      code: code,
      name: String(it.Name || code),
      asset: isEtfCode(code) ? 'ETF' : '股票',
      category: String(it.SecurityTypeName || '')
    });
  });
  return { success: true, data: out };
}

/* ---------------- 资金流向（详情页） ---------------- */

/**
 * 把 fflow 一行解析成资金流结构
 *
 * 列顺序（16 列，与东财 f51–f65 对应）：
 *   0 日期, 1 主力, 2 小单, 3 中单, 4 大单, 5 超大单,
 *   6 主力占比, 7 小单占比, 8 中单占比, 9 大单占比, 10 超大单占比,
 *   11 收盘价, 12 涨跌幅, 13 f63, 14 f64, 15 f65
 */
function parseFlowLine(line, isEtf) {
  const p = String(line).split(',');
  if (p.length < 13) return null;
  const main = num(p[1]);
  const small = num(p[2]);
  const mid = num(p[3]);
  const big = num(p[4]);
  const sup = num(p[5]);
  return {
    date: p[0],
    close: num(p[11]),
    change_pct: num(p[12]),
    main_net_yi: Math.round(main / 1e8 * 1e6) / 1e6,
    main_ratio: num(p[6]),
    super_net_wan: Math.round(sup / 1e4 * 1e4) / 1e4,
    super_ratio: num(p[10]),
    big_net_yi: Math.round(big / 1e8 * 1e6) / 1e6,
    big_ratio: num(p[9]),
    mid_net_wan: Math.round(mid / 1e4 * 1e4) / 1e4,
    mid_ratio: num(p[8]),
    small_net_wan: Math.round(small / 1e4 * 1e4) / 1e4,
    small_ratio: num(p[7])
  };
}

/**
 * 个股 / ETF 历史资金流
 *
 * 两个通道同一份数据：emdatah5（稳定）优先，push2his（常被限速）兜底。
 * 返回结构与后端 /api/fund-flow 一致，页面无需改动。
 */
async function fundFlow(code) {
  const c = String(code || '').trim();
  if (!/^\d{6}$/.test(c)) throw new Error('只支持 6 位 A 股 / ETF 代码');

  const isEtf = isEtfCode(c);
  const params =
    'secid=' + secid(c) +
    '&fields1=f1,f2,f3' +
    '&fields2=f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61,f62,f63,f64,f65' +
    '&klt=101&fqt=0&lmt=121&ut=b2884a393a59ad64002292a3e90d46a5';

  const data = await tryHosts(EM_FLOW_HOSTS, function (host) {
    // 两个域名的路径不同：h5 走 /dc/ZJLX/，push2his 走 /api/qt/stock/
    const path = host.indexOf('emdatah5') >= 0
      ? '/dc/ZJLX/getDBHistoryData?'
      : '/api/qt/stock/fflow/daykline/get?';
    return host + path + params;
  }, {
    timeout: 15000,
    header: { Referer: 'https://data.eastmoney.com/' },
    isOk: function (d) { return !!(d && d.data && d.data.klines && d.data.klines.length); }
  });

  const history = [];
  (data.data.klines || []).forEach(function (line) {
    const rec = parseFlowLine(line, isEtf);
    if (rec) history.push(rec);
  });
  if (!history.length) throw new Error('暂无该标的资金流向数据');
  history.reverse();                                   // 东财是旧→新，统一成新→旧

  let sum = function (days) {
    let s = 0;
    history.slice(0, days).forEach(function (h) { s += h.main_net_yi; });
    return Math.round(s * 100) / 100;
  };

  return {
    success: true,
    code: c,
    name: String(data.data.name || c),
    is_etf: isEtf,
    updated_at: history[0].date,
    today: history[0],
    accum: { '3d': sum(3), '5d': sum(5), '20d': sum(20), '60d': sum(60) },
    history: history,
    /**
     * 策略信号（B/S）依赖 K 线 + 资金流共振状态机，原本由后端计算。
     * 小程序端不重算，保持空对象；页面的标记列会自然留空，
     * 不伪造信号 —— 需要时接回后端或改由云端函数计算。
     */
    signals: {},
    source: 'eastmoney',
    degraded: false
  };
}

/* ---------------- 今日机会（首页） ---------------- */

/**
 * 今日机会：涨幅榜 ∩ 主力净流入
 *
 * 原后端是对全市场跑 K 线策略（双阳 + MA50 + 放量），小程序端不做重策略，
 * 改用「涨得强 + 资金真流入」这个可解释的筛选，规则写在这里，一眼可查。
 */
async function opportunities() {
  const fields = 'f2,f3,f4,f8,f10,f12,f14,f18,f62,f184';
  const settled = await Promise.all([
    clist({ fs: EM_FS.stocks, fields: fields, fid: 'f3', pz: 60 }).catch(function () { return { rows: [] }; }),
    clist({ fs: EM_FS.funds, fields: fields, fid: 'f62', pz: 40 }).catch(function () { return { rows: [] }; })
  ]);

  const gainers = (settled[0].rows || [])
    .filter(function (r) { return r.f12 && !isEtfCode(r.f12) && !/ST/i.test(String(r.f14 || '')); })
    .map(rowOf);

  const flowTop = (settled[1].rows || [])
    .filter(function (r) { return r.f12 && isEtfCode(r.f12); })
    .map(rowOf);

  // 个股：涨 + 主力净流入 → 资金共振
  const flowIn = gainers.filter(function (r) {
    return r.change_percent > 0 && r.main_net_flow > 0;
  }).slice(0, 12).map(function (r) {
    return oppItem(r, 'flow', '涨+资金', '涨幅 ' + r.change_percent.toFixed(2) + '%，主力净流入');
  });

  // ETF：主力净流入靠前 → 资金流入
  const etfFlow = flowTop.filter(function (r) { return r.main_net_flow > 0; })
    .slice(0, 8).map(function (r) {
      return oppItem(r, 'flow', 'ETF资金', '主力净流入居前');
    });

  // 强势：涨幅 ≥ 5%
  const surge = gainers.filter(function (r) { return r.change_percent >= 5; })
    .slice(0, 8).map(function (r) {
      return oppItem(r, 'surge', '强势', '涨幅 ' + r.change_percent.toFixed(2) + '%');
    });

  const items = flowIn.concat(etfFlow);
  const groups = { all: items, flow_in: items, surge: surge };

  return {
    items: items,
    groups: groups,
    counts: {
      all: items.length,
      flow_in: items.length,
      surge: surge.length
    },
    movers: {
      // 首页涨幅榜卡片按 main_net_yi（亿元）渲染，这里补一层换算
      gainers: gainers.slice(0, 5).map(function (r) {
        return {
          code: r.code,
          name: r.name,
          price: r.price,
          change_pct: r.change_percent,
          main_net_yi: Math.round(r.main_net_flow / 1e6) / 100
        };
      }),
      flow_text: items.length ? ('今日 ' + items.length + ' 个标的涨幅与主力资金同向') : '今日暂无资金共振标的'
    },
    updated_at: nowText(),
    session_label: sessionLabel(),
    warming: false
  };
}

function oppItem(r, kind, label, detail) {
  return {
    code: r.code,
    name: r.name,
    kind: kind,
    side: 'buy',
    label: label,
    detail: detail,
    price: r.price,
    date: r.date || '',
    score: Math.max(1, Math.round(Math.abs(r.main_net_flow) / 1e8))
  };
}

/** A 股交易时段（前端本地判断，仅用于文案） */
function sessionLabel() {
  const d = new Date();
  const day = d.getDay();
  if (day === 0 || day === 6) return '休市';
  const m = d.getHours() * 60 + d.getMinutes();
  if (m < 9 * 60 + 15) return '盘前';
  if (m <= 11 * 60 + 30) return '盘中';
  if (m < 13 * 60) return '午间';
  if (m <= 15 * 60) return '盘中';
  return '盘后';
}

/** 是否处于交易时段 */
function isTrading() {
  const s = sessionLabel();
  return s === '盘中';
}

/* ---------------- 快讯 ---------------- */

/** 7x24 快讯 */
async function news(limit) {
  const n = limit || 20;
  const url = EM_NEWS + '/comm/web/getFastNewsList?client=web&biz=web_724&fastColumn=102' +
    '&sortEnd=&pageSize=' + n + '&req_trace=' + Date.now();

  const json = await get(url, { timeout: 15000, header: { Referer: 'https://kuaixun.eastmoney.com/' } });
  const list = (json && json.data && json.data.fastNewsList) || [];

  return {
    success: true,
    total: list.length,
    data: list.map(function (it) {
      return {
        title: String(it.summary || ''),
        content: String(it.summary || ''),
        source: '东财快讯',
        time: String(it.showTime || '').slice(5, 16),
        url: it.code ? ('https://finance.eastmoney.com/a/' + it.code + '.html') : ''
      };
    })
  };
}

module.exports = {
  num,
  secid,
  isEtfCode,
  hotMoney,
  etfList,
  search,
  fundFlow,
  opportunities,
  news,
  quotesBySecids,
  isTrading,
  sessionLabel,
  nowText
};
