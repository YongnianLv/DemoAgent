/**
 * 本地研判引擎（规则模式）
 *
 * 没有大模型也能出结论：把指数、资金榜、机会榜读出来，按固定规则组织成
 * 「一句话结论 + 要点 + 动作」，和原来后端 rule 模式的输出结构一致。
 *
 * 为什么不做大模型：小程序公开接口里没有免密钥的 LLM。WorkBuddy 云服务能提供，
 * 但需要单独开通（确认框被取消则视为不开通）。开通后只要在这里把
 * `chat()` 的 answer 换成一个 cloud.llm 调用即可，页面不用改。
 *
 * 三条产出，对应三个页面：
 *   dailyBrief()   首页「AI 研判」
 *   marketReview() 行情总结页
 *   chat()         AI 助手页
 */
const em = require('./eastmoney');
const tx = require('./tencent');
const { STORAGE } = require('../config/index');

/* ---------------- 通用 ---------------- */

function sign(v, digits) {
  const d = digits === undefined ? 2 : digits;
  const n = Number(v) || 0;
  return (n > 0 ? '+' : '') + n.toFixed(d);
}

function yiWan(v) {
  const n = Number(v) || 0;
  if (Math.abs(n) >= 1e8) return (n / 1e8).toFixed(2) + '亿';
  if (Math.abs(n) >= 1e4) return (n / 1e4).toFixed(0) + '万';
  return n.toFixed(0);
}

function nowText() {
  const d = new Date();
  const p = function (v) { return v < 10 ? '0' + v : '' + v; };
  return p(d.getMonth() + 1) + '-' + p(d.getDate()) + ' ' + p(d.getHours()) + ':' + p(d.getMinutes());
}

/** 并发取数据，单个失败不影响其它 */
function settle(p) {
  return p.then(function (v) { return { ok: true, v: v }; })
    .catch(function (e) { return { ok: false, e: e }; });
}

/** 读本地自选池 */
function readWatchlist() {
  try {
    const list = wx.getStorageSync(STORAGE.WATCHLIST);
    return Array.isArray(list) ? list : [];
  } catch (e) {
    return [];
  }
}

/* ---------------- 首页研判 ---------------- */

/**
 * 今日研判
 * @returns {Promise<object>} { phase_label, status, headline, points, actions, narrative, generated_at }
 */
async function dailyBrief() {
  const [ov, hot, opp] = await Promise.all([
    settle(tx.overview()),
    settle(em.hotMoney(6)),
    settle(em.opportunities())
  ]);

  const indexes = ov.ok ? (ov.v.data || []) : [];
  const stocks = hot.ok ? (hot.v.stocks || []) : [];
  const items = opp.ok ? (opp.v.items || []) : [];

  const phase = em.sessionLabel();
  const a = indexes.filter(function (x) { return x.market === 'A股'; });
  const avg = a.length
    ? a.reduce(function (s, x) { return s + (Number(x.change_percent) || 0); }, 0) / a.length
    : 0;

  const points = [];
  const actions = [];

  if (a.length) {
    const lead = a.slice().sort(function (x, y) { return y.change_percent - x.change_percent; })[0];
    points.push('A股 ' + a.length + ' 大指数平均 ' + sign(avg) + '%，' + lead.name + ' 最强（' + sign(lead.change_percent) + '%）');
  }

  const hk = indexes.filter(function (x) { return x.market === '港股'; });
  if (hk.length) {
    points.push('港股 ' + hk.map(function (x) { return x.name + ' ' + sign(x.change_percent) + '%'; }).join('，'));
  }

  const us = indexes.filter(function (x) { return x.market === '美股'; });
  if (us.length) {
    points.push('美股隔夜 ' + us.map(function (x) { return sign(x.change_percent) + '%'; }).join(' / ') + '（' + us.length + ' 大指数）');
  }

  if (stocks.length) {
    const top = stocks[0];
    points.push('主力资金最猛：' + top.name + '（' + top.code + '）净流入 ' + yiWan(top.main_net_flow));
  }

  if (items.length) {
    points.push('涨幅与主力资金同向的标的 ' + items.length + ' 个，最强 ' + items[0].name + ' ' + sign(items[0].change_percent) + '%');
  }

  // 动作建议：只用可解释的阈值，不做预测
  if (avg >= 1) {
    actions.push('指数普涨，资金共振标的可优先看，别追已经涨停的');
  } else if (avg <= -1) {
    actions.push('指数普跌，先看主力是否还在流入，别接下跌中的资金流出标的');
  } else {
    actions.push('指数震荡，按个股资金流强弱做区分，别整体加仓');
  }
  if (items.length) {
    actions.push('重点关注 ' + items.slice(0, 3).map(function (x) { return x.name; }).join('、') + ' 的资金持续性');
  }
  if (!ov.ok) {
    actions.push('指数行情没拿到（' + (ov.e && ov.e.message) + '），结论只覆盖资金维度');
  }

  const headline = a.length
    ? ('A股平均 ' + sign(avg) + '%，' + (avg > 0.3 ? '情绪偏多' : avg < -0.3 ? '情绪偏空' : '多空拉锯') +
       (items.length ? '，' + items.length + ' 个标的资金同向' : ''))
    : '行情数据暂不可用，稍后重试';

  return {
    phase_label: phase,
    status: 'ready',
    headline: headline,
    points: points.slice(0, 5),
    actions: actions.slice(0, 4),
    narrative: points.join('；') + '。',
    generated_at: nowText()
  };
}

/* ---------------- 行情总结 ---------------- */

const REVIEW_STYLE = {
  professional: { title: '每日行情总结', join: '\n\n', prefix: '' },
  vivid: { title: '今天市场发生了什么', join: '\n\n', prefix: '先说结论：' },
  concise: { title: '今日要点', join: '\n', prefix: '' }
};

/**
 * 每日行情总结（本地生成）
 * @param {string} style professional | vivid | concise
 */
async function marketReview(style) {
  const s = REVIEW_STYLE[style] || REVIEW_STYLE.professional;

  const [ov, hot, opp, newsRes] = await Promise.all([
    settle(tx.overview()),
    settle(em.hotMoney(8)),
    settle(em.opportunities()),
    settle(em.news(8))
  ]);

  const indexes = ov.ok ? (ov.v.data || []) : [];
  const stocks = hot.ok ? (hot.v.stocks || []) : [];
  const etfs = hot.ok ? (hot.v.etfs || []) : [];
  const items = opp.ok ? (opp.v.items || []) : [];
  const newsList = newsRes.ok ? (newsRes.v.data || []) : [];

  const paras = [];
  const a = indexes.filter(function (x) { return x.market === 'A股'; });

  if (a.length) {
    const avg = a.reduce(function (s2, x) { return s2 + (Number(x.change_percent) || 0); }, 0) / a.length;
    paras.push('一、指数\n' + a.map(function (x) {
      return x.name + ' ' + x.price.toFixed(2) + '（' + sign(x.change_percent) + '%）';
    }).join('，') + '。平均 ' + sign(avg) + '%。');
  } else {
    paras.push('一、指数\n指数行情未取到，本次总结只覆盖资金与快讯。');
  }

  const hkUs = indexes.filter(function (x) { return x.market === '港股' || x.market === '美股'; });
  if (hkUs.length) {
    paras.push('二、外围\n' + hkUs.map(function (x) {
      return x.name + ' ' + sign(x.change_percent) + '%';
    }).join('，') + '。');
  }

  if (stocks.length) {
    paras.push('三、主力资金\n个股净流入前三：' + stocks.slice(0, 3).map(function (x) {
      return x.name + '（' + yiWan(x.main_net_flow) + '）';
    }).join('、') + '。' + (etfs.length ? 'ETF 净流入居前：' + etfs.slice(0, 2).map(function (x) {
      return x.name + '（' + yiWan(x.main_net_flow) + '）';
    }).join('、') + '。' : ''));
  } else {
    paras.push('三、主力资金\n资金榜未取到，暂不评述。');
  }

  if (items.length) {
    paras.push('四、资金共振\n涨幅与主力资金同向的标的 ' + items.length + ' 个，居前：' +
      items.slice(0, 5).map(function (x) { return x.name + ' ' + sign(x.change_percent) + '%'; }).join('、') +
      '。这类标的的资金持续性比涨幅本身更值得跟。');
  }

  if (newsList.length) {
    paras.push('五、快讯\n' + newsList.slice(0, 4).map(function (n) {
      return '· ' + (n.title || '').slice(0, 42);
    }).join('\n'));
  }

  return {
    title: s.title,
    article: s.prefix + paras.join(s.join),
    source: '本地规则引擎 · 数据：东方财富 / 腾讯行情',
    updated_at: nowText(),
    llm_ok: false
  };
}

/* ---------------- AI 助手 ---------------- */

/** 问句里出现这些词就认为想看的维度 */
function intentOf(q) {
  const t = String(q || '');
  // 带 6 位代码的问句优先按「看这只标的」处理：
  // 「帮我看下 510300 的资金」里同时含「资金」，不能判成泛资金榜
  if (/\d{6}/.test(t)) return 'symbol';
  if (/(自选|我的|监控池|关注)/.test(t)) return 'watchlist';
  if (/(复盘|总结|回顾)/.test(t)) return 'review';
  if (/(最强|龙头|涨幅|谁涨|领涨)/.test(t)) return 'strong';
  if (/(资金|流入|流出|主力|净额)/.test(t)) return 'flow';
  if (/(大盘|指数|市场|行情|怎么样|环境)/.test(t)) return 'index';
  return 'general';
}

/** 从问句里抠 6 位代码 */
function codeOf(q) {
  const m = String(q || '').match(/(\d{6})/);
  return m ? m[1] : '';
}

/**
 * 回答问题
 *
 * @param {string} question
 * @param {object} [context] { symbol }
 * @returns {Promise<{answer, cards, actions, llm_used}>}
 */
async function chat(question, context) {
  const q = String(question || '').trim();
  const ctx = context || {};
  const intent = intentOf(q);

  try {
    if (intent === 'watchlist') return await answerWatchlist();
    if (intent === 'review') return await answerReview();
    if (intent === 'strong') return await answerStrong();
    if (intent === 'flow') return await answerFlow();
    if (intent === 'symbol') return await answerSymbol(codeOf(q));
    if (intent === 'index') return await answerIndex();
    return await answerGeneral();
  } catch (e) {
    return {
      answer: '取数失败：' + ((e && e.message) || '未知错误') +
        '\n\n可以先去「设置 → 数据源诊断」看哪一路不通；如果是域名白名单问题，需要在微信后台把接口域名加进去。',
      cards: [],
      actions: [],
      llm_used: false
    };
  }
}

async function answerIndex() {
  const ov = await tx.overview();
  const a = ov.data.filter(function (x) { return x.market === 'A股'; });
  const avg = a.length ? a.reduce(function (s, x) { return s + x.change_percent; }, 0) / a.length : 0;

  const answer = '当前 A 股 ' + a.length + ' 大指数平均 ' + sign(avg) + '%。' +
    (avg > 0.3 ? '整体偏多，资金共振的标的可以跟。' :
      avg < -0.3 ? '整体偏空，先看主力有没有在逆势流入。' : '多空拉锯，按个股资金强弱区分。');

  return {
    answer: answer,
    cards: [{
      type: 'metrics',
      title: '指数快照',
      items: ov.data.map(function (x) {
        return {
          label: x.name,
          value: x.price.toFixed(2),
          unit: '',
          trend: x.change_percent > 0 ? 'up' : x.change_percent < 0 ? 'down' : 'flat',
          hint: sign(x.change_percent) + '%'
        };
      })
    }],
    actions: [{ label: '看行情页', action: { type: 'navigate', page: 'market' } }],
    llm_used: false
  };
}

async function answerStrong() {
  const opp = await em.opportunities();
  const list = opp.groups.surge || [];
  if (!list.length) {
    return { answer: '今天还没有涨幅超过 5% 的标的（或数据未更新）。', cards: [], actions: [], llm_used: false };
  }
  const top = list.slice(0, 8);
  return {
    answer: '今天最强势的有 ' + top.length + ' 个（涨幅 ≥5%）：' +
      top.slice(0, 4).map(function (x) { return x.name + ' ' + sign(x.change_percent) + '%'; }).join('、') +
      '。涨得强不等于能追，重点看主力资金是不是还在流入。',
    cards: [{
      type: 'rank',
      title: '今日强势',
      value_label: '涨幅',
      rows: top.map(function (x) {
        return {
          code: x.code,
          name: x.name,
          value: x.change_percent,
          value_text: sign(x.change_percent) + '%',
          change_pct: x.change_percent,
          ratio: 0
        };
      })
    }],
    actions: [{ label: '资金榜', action: { type: 'navigate', page: 'money' } }],
    llm_used: false
  };
}

async function answerFlow() {
  const hot = await em.hotMoney(8);
  const stocks = hot.stocks || [];
  const etfs = hot.etfs || [];
  if (!stocks.length && !etfs.length) {
    return { answer: '资金榜暂时没取到数据，稍后再试。', cards: [], actions: [], llm_used: false };
  }
  const rows = stocks.slice(0, 6).map(function (x) { return x; });
  const answer = '主力资金净流入最多的是 ' + (rows[0] ? rows[0].name + '（' + yiWan(rows[0].main_net_flow) + '）' : '—') +
    (etfs.length ? '；ETF 里 ' + etfs[0].name + ' 净流入 ' + yiWan(etfs[0].main_net_flow) : '') +
    '。资金榜是结果不是原因，配合涨幅一起看更稳。';

  return {
    answer: answer,
    cards: [{
      type: 'rank',
      title: '个股主力净流入',
      value_label: '净流入',
      rows: rows.map(function (x) {
        return {
          code: x.code,
          name: x.name,
          value: x.main_net_flow,
          value_text: yiWan(x.main_net_flow),
          change_pct: x.change_percent,
          ratio: Math.abs(x.main_flow_ratio) / 100
        };
      })
    }],
    actions: [{ label: '打开资金页', action: { type: 'navigate', page: 'money' } }],
    llm_used: false
  };
}

async function answerWatchlist() {
  const pool = readWatchlist();
  if (!pool.length) {
    return {
      answer: '你的自选池还是空的。在监控页点「添加」输入 6 位代码就能加，也可以从任意标的详情页加进来。',
      cards: [],
      actions: [{ label: '去加自选', action: { type: 'navigate', page: 'monitor' } }],
      llm_used: false
    };
  }
  const quotes = await tx.fetchQuotes(pool.map(function (s) { return tencentSymbol(s.code); }));
  const rows = pool.map(function (s) {
    const q = quotes[tencentSymbol(s.code).toLowerCase()] || {};
    return {
      code: s.code,
      name: s.name || s.code,
      price: q.price || 0,
      change_pct: q.change_percent || 0
    };
  });
  const up = rows.filter(function (r) { return r.change_pct > 0; }).length;

  return {
    answer: '自选池 ' + pool.length + ' 个标的，' + up + ' 个上涨、' + (pool.length - up) + ' 个下跌。' +
      (up > pool.length / 2 ? '整体偏强。' : '整体偏弱，注意别在下跌里加仓。'),
    cards: [{ type: 'quotes', title: '我的自选', rows: rows }],
    actions: [{ label: '打开监控', action: { type: 'navigate', page: 'monitor' } }],
    llm_used: false
  };
}

async function answerSymbol(code) {
  if (!code) {
    return { answer: '没识别出代码。直接发 6 位数字，比如 510300 或 600519。', cards: [], actions: [], llm_used: false };
  }
  const flow = await em.fundFlow(code);
  const t = flow.today || {};
  const acc = flow.accum || {};

  return {
    answer: flow.name + '（' + flow.code + '）最新交易日 ' + t.date + '：收盘 ' + t.close +
      '，涨跌 ' + sign(t.change_pct) + '%，主力净额 ' + sign(t.main_net_yi) + ' 亿。' +
      '3 日累计 ' + sign(acc['3d']) + ' 亿，5 日 ' + sign(acc['5d']) + ' 亿。' +
      (t.main_net_yi > 0 ? '主力在流入。' : '主力在流出。'),
    cards: [{
      type: 'metrics',
      title: flow.name + ' 资金四档（亿元）',
      items: [
        { label: '主力', value: sign(t.main_net_yi), trend: t.main_net_yi > 0 ? 'up' : 'down', hint: '占比 ' + sign(t.main_ratio) + '%' },
        { label: '超大单', value: sign(Number(t.super_net_wan) / 1e4), trend: t.super_net_wan > 0 ? 'up' : 'down', hint: '' },
        { label: '大单', value: sign(t.big_net_yi), trend: t.big_net_yi > 0 ? 'up' : 'down', hint: '' },
        { label: '中单', value: sign(Number(t.mid_net_wan) / 1e4), trend: t.mid_net_wan > 0 ? 'up' : 'down', hint: '' },
        { label: '小单', value: sign(Number(t.small_net_wan) / 1e4), trend: t.small_net_wan > 0 ? 'up' : 'down', hint: '' }
      ]
    }],
    actions: [{ label: '看详情', action: { type: 'open_symbol', code: flow.code } }],
    llm_used: false
  };
}

async function answerReview() {
  const r = await marketReview('concise');
  return {
    answer: r.article,
    cards: [],
    actions: [{ label: '完整总结', action: { type: 'navigate', page: 'review' } }],
    llm_used: false
  };
}

async function answerGeneral() {
  const b = await dailyBrief();
  return {
    answer: b.headline + '\n\n' + b.points.map(function (p) { return '· ' + p; }).join('\n') +
      '\n\n可以问我：大盘怎么样 / 哪些ETF资金流入 / 今天谁最强 / 某只标的的资金（发 6 位代码）。',
    cards: [],
    actions: [{ label: '看资金榜', action: { type: 'navigate', page: 'money' } }],
    llm_used: false
  };
}

/** 6 位代码 → 腾讯行情符号（行情监控用） */
function tencentSymbol(code) {
  const c = String(code || '');
  if (c.length < 6) return c;
  const h = c.charAt(0);
  if (h === '6' || h === '5' || h === '9') return 'sh' + c;
  if (h === '4' || h === '8') return 'bj' + c;
  return 'sz' + c;
}

module.exports = {
  dailyBrief,
  marketReview,
  chat,
  tencentSymbol
};
