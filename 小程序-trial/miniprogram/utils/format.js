/**
 * 格式化工具 + 视图模型（API 原始数据 → 可直接渲染的字段）
 *
 * 小程序模板里不能调用 JS 函数，所以统一在页面 load 阶段把数据转成
 * 「带 Text/Cls 后缀的视图模型」，WXML 只负责摆放。
 *
 * A 股规范：正数=涨=红，负数=跌=绿。
 */

/* ---------------- 基础 ---------------- */

function has(v) {
  return v !== null && v !== undefined && v !== '' && isFinite(Number(v));
}

function n(v, fallback) {
  const x = Number(v);
  return isFinite(x) ? x : (fallback === undefined ? 0 : fallback);
}

/** 涨跌方向：up / down / flat */
function cls(v) {
  if (!has(v)) return 'flat';
  const x = Number(v);
  return x > 0 ? 'up' : x < 0 ? 'down' : 'flat';
}

/** 千分位 */
function thousands(str) {
  const parts = String(str).split('.');
  parts[0] = parts[0].replace(/\B(?=(\d{3})+(?!\d))/g, ',');
  return parts.join('.');
}

/** 百分比：23.456 → "23.46%" */
function pct(v, opts) {
  const o = opts || {};
  const digits = o.digits === undefined ? 2 : o.digits;
  if (!has(v)) return '--';
  const x = Number(v);
  return (o.sign && x > 0 ? '+' : '') + x.toFixed(digits) + '%';
}

/** 价格：小于 10 默认 3 位小数（ETF 常见），否则 2 位 */
function price(v, digits) {
  if (!has(v)) return '--';
  const x = Number(v);
  const d = digits !== undefined ? digits : (Math.abs(x) < 10 ? 3 : 2);
  return thousands(x.toFixed(d));
}

/** 金额（元）→ 亿/万 */
function money(v, opts) {
  const o = opts || {};
  const digits = o.digits === undefined ? 2 : o.digits;
  if (!has(v)) return '--';
  const x = Number(v);
  if (Math.abs(x) >= 1e8) return (x / 1e8).toFixed(digits) + '亿';
  if (Math.abs(x) >= 1e4) return (x / 1e4).toFixed(1) + '万';
  return x.toFixed(0);
}

/** 已经是「亿」单位，带正负号 */
function yi(v, digits) {
  const d = digits === undefined ? 2 : digits;
  if (!has(v)) return '--';
  const x = Number(v);
  return (x > 0 ? '+' : '') + x.toFixed(d);
}

/** 万 → 亿 */
function wanToYi(v) {
  const x = n(v, 0);
  return Math.abs(x) > 1e6 ? x / 1e8 : x / 1e4;
}

/** 2026-10-23 09:31:00 → 10-23 09:31 */
function dateTime(v) {
  if (!v) return '--';
  const s = String(v).replace('T', ' ');
  return s.length >= 16 ? s.slice(5, 16) : s;
}

/** 只取 HH:MM */
function hhmm(v) {
  if (!v) return '';
  const m = String(v).match(/(\d{2}):(\d{2})/);
  return m ? m[1] + ':' + m[2] : '';
}

/** 相对时间 */
function ago(v) {
  if (!v) return '';
  const t = new Date(String(v).replace(' ', 'T')).getTime();
  if (!isFinite(t)) return '';
  const diff = (Date.now() - t) / 1000;
  if (diff < 0) return '';
  if (diff < 60) return '刚刚';
  if (diff < 3600) return Math.floor(diff / 60) + '分钟前';
  if (diff < 86400) return Math.floor(diff / 3600) + '小时前';
  return Math.floor(diff / 86400) + '天前';
}

/* ---------------- 枚举 ---------------- */

const SIG_NAMES = {
  '1h_ma_long': 'K线做多',
  'volume_5m': '5分钟放量',
  'resonance_daily': '日线共振',
  long: 'K线做多',
  volume: '放量',
  resonance: '共振',
  /* 以下是本地规则引擎产出的类型（services/agent.js + pages/monitor.js） */
  flow_in: '资金流入',
  surge: '放量上攻',
  breakdown: '破位下跌',
  weak: '资金流出'
};

function sigName(t) {
  return SIG_NAMES[t] || t || '信号';
}

const SRC_NAMES = {
  wencai: '问财',
  hot: '热门',
  flow: '资金',
  custom: '自选',
  manual: '手动'
};

function srcName(s) {
  return SRC_NAMES[s] || s || '';
}

/** 6 位代码是否 ETF/LOF（5/15/16/18 开头），用于搜索结果打标签 */
function isEtfCode(code) {
  const c = String(code || '');
  return /^\d{6}$/.test(c) && /^(5|15|16|18)/.test(c);
}

/* ---------------- 视图模型 ---------------- */

/** 指数 / 通用行情 */
function quoteVM(q) {
  return {
    code: q.code || '',
    name: q.name || q.code || '',
    priceText: price(q.price),
    pctText: pct(q.change_percent, { sign: true }),
    changeText: has(q.change) ? (Number(q.change) > 0 ? '+' : '') + Number(q.change).toFixed(2) : '',
    cls: cls(q.change_percent),
    market: q.market || ''
  };
}

/** A 股 ETF 行 */
function etfVM(r) {
  return {
    code: String(r.code || ''),
    name: r.name || r.code || '',
    priceText: price(r.price),
    pctText: pct(r.change_percent, { sign: true }),
    cls: cls(r.change_percent),
    flowText: has(r.main_net_flow) ? money(r.main_net_flow) : '--',
    flowCls: cls(r.main_net_flow),
    flowRatioText: has(r.main_inflow_rate) ? pct(r.main_inflow_rate, { sign: true }) : '--',
    turnoverText: has(r.turnover_rate) ? pct(r.turnover_rate) : '--',
    vrText: has(r.volume_ratio) ? Number(r.volume_ratio).toFixed(2) : '--',
    wbText: has(r.wb_ratio) ? pct(r.wb_ratio, { sign: true }) : '--'
  };
}

/** 美股 ETF 行 */
function usEtfVM(r) {
  return {
    code: String(r.code || ''),
    name: r.name || r.code || '',
    priceText: price(r.price),
    pctText: pct(r.change_percent, { sign: true }),
    cls: cls(r.change_percent),
    category: r.category || '',
    amplitudeText: has(r.amplitude) ? pct(r.amplitude) : '--',
    timeText: hhmm(r.time)
  };
}

/** 热门资金榜行（个股/ETF 通用） */
function hotVM(r) {
  return {
    code: String(r.code || ''),
    name: r.name || r.code || '',
    priceText: price(r.price),
    pctText: pct(r.change_percent, { sign: true }),
    cls: cls(r.change_percent),
    flowText: has(r.main_net_flow) ? money(r.main_net_flow) : '--',
    flowCls: cls(r.main_net_flow),
    ratioText: has(r.main_flow_ratio) ? pct(r.main_flow_ratio, { sign: true }) : ''
  };
}

/** 机会榜条目 */
function oppVM(it) {
  const kind = it.kind || '';
  const side = it.side || 'buy';
  let tagCls = 'tag--accent';
  if (kind === 'bs') tagCls = side === 'buy' ? 'tag--up' : 'tag--down';
  else if (kind === 'kline') tagCls = 'tag--gold';
  else if (kind === 'volume') tagCls = side === 'buy' ? 'tag--violet' : 'tag--down';

  const conf = it.confluence || [];
  const conflict = it.conflict || [];

  return {
    code: String(it.code || ''),
    name: it.name || it.code || '',
    label: it.label || sigName(kind),
    tagCls: tagCls,
    detail: it.detail || '',
    dateText: it.date ? String(it.date).slice(5) : '',
    timeText: it.time || '',
    priceText: has(it.price) ? price(it.price) : '',
    scoreText: it.score ? String(it.score) : '',
    confluence: conf.join(' · '),
    conflict: conflict.join(' · '),
    side: side
  };
}

/** 监控池条目 */
function poolVM(s) {
  return {
    code: String(s.code || ''),
    name: s.name || s.code || '',
    asset: s.asset === 'etf' ? 'ETF' : '股票',
    assetCls: s.asset === 'etf' ? 'tag--gold' : 'tag--accent',
    score: s.score || 0,
    sourceText: (s.sources || []).map(srcName).filter(Boolean).join(' / ')
  };
}

/** 信号日志条目 */
function signalVM(s) {
  const type = s.signal_type || '';
  let tagCls = 'tag--accent';
  if (type === '1h_ma_long') tagCls = 'tag--gold';
  else if (type === 'volume_5m' || type === 'surge') tagCls = 'tag--violet';
  else if (type === 'resonance_daily' || type === 'flow_in') tagCls = 'tag--up';
  else if (type === 'breakdown' || type === 'weak') tagCls = 'tag--down';

  let detail = '';
  if (type === 'volume_5m') {
    const m = n(s.volume_multiple, 0);
    detail = m ? '量能 ' + m.toFixed(1) + ' 倍' : '';
  } else if (type === '1h_ma_long') {
    detail = s.ma_1h ? '站上 1h MA50（' + s.ma_1h + '）' : '';
  } else {
    // 本地规则引擎会把判定理由写在 detail / reason 里
    detail = s.detail || s.reason || '';
  }

  return {
    code: String(s.code || ''),
    name: s.name || s.code || '',
    typeText: sigName(type),
    tagCls: tagCls,
    detail: detail,
    priceText: has(s.price) ? price(s.price) : '',
    timeText: dateTime(s.created_at || s.signal_time),
    side: s.side || 'buy'
  };
}

/** 新闻条目 */
function newsVM(it) {
  return {
    title: it.title || '',
    content: it.content || '',
    source: it.source || '',
    timeText: it.time || '',
    url: it.url || ''
  };
}

/** AI 卡片 → 统一视图模型 */
function cardVM(card) {
  const type = card.type;
  const base = { type: type, title: card.title || '', note: card.note || '' };

  if (type === 'quotes') {
    base.rows = (card.rows || []).map(function (r) {
      return {
        code: String(r.code || ''),
        title: r.name || r.code || '',
        sub: r.code || '',
        right: price(r.price),
        rightSub: pct(r.change_pct, { sign: true }),
        cls: cls(r.change_pct)
      };
    });
    return base;
  }

  if (type === 'rank') {
    base.rows = (card.rows || []).map(function (r) {
      return {
        code: String(r.code || ''),
        title: r.name || r.code || '',
        sub: r.code || '',
        right: r.value_text || yi(r.value),
        rightSub: pct(r.change_pct, { sign: true }),
        cls: cls(r.value),
        bar: Math.round(Math.abs(n(r.ratio, 0)) * 100)
      };
    });
    base.valueLabel = card.value_label || '';
    return base;
  }

  if (type === 'signals') {
    base.rows = (card.rows || []).map(function (r) {
      return {
        code: String(r.code || ''),
        title: r.name || r.code || '',
        sub: (sigName(r.signal_type || r.type) + ' ' + (r.date || r.time || '')).trim(),
        right: has(r.price) ? price(r.price) : '',
        rightSub: '',
        cls: 'flat'
      };
    });
    return base;
  }

  if (type === 'news') {
    base.rows = (card.rows || []).map(function (r) {
      return {
        title: r.title || r.content || '',
        sub: (r.source || '') + ' ' + (r.time || ''),
        right: '',
        rightSub: '',
        cls: 'flat'
      };
    });
    return base;
  }

  if (type === 'metrics') {
    base.items = (card.items || []).map(function (it) {
      return {
        label: it.label || '',
        value: it.value === undefined || it.value === null ? '--' : String(it.value),
        unit: it.unit || '',
        trend: it.trend || 'flat',
        hint: it.hint || ''
      };
    });
    return base;
  }

  if (type === 'table') {
    base.columns = (card.columns || []).map(function (c) {
      return { key: c.key, label: c.label || c.key, align: c.align || 'left' };
    });
    base.tableRows = (card.rows || []).slice(0, 30).map(function (row) {
      return base.columns.map(function (c) {
        const v = row[c.key];
        return v === undefined || v === null || v === '' ? '--' : String(v);
      });
    });
    return base;
  }

  if (type === 'note') {
    base.text = card.text || '';
    return base;
  }

  // chart 等暂不渲染的卡片：只保留标题
  base.unsupported = true;
  return base;
}

module.exports = {
  has: has,
  n: n,
  cls: cls,
  pct: pct,
  price: price,
  money: money,
  yi: yi,
  wanToYi: wanToYi,
  dateTime: dateTime,
  hhmm: hhmm,
  ago: ago,
  sigName: sigName,
  srcName: srcName,
  isEtfCode: isEtfCode,
  quoteVM: quoteVM,
  etfVM: etfVM,
  usEtfVM: usEtfVM,
  hotVM: hotVM,
  oppVM: oppVM,
  poolVM: poolVM,
  signalVM: signalVM,
  newsVM: newsVM,
  cardVM: cardVM
};
