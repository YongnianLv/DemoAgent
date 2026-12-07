/**
 * 腾讯行情数据层
 *
 * 用途只有两个，都是东财不方便给的：
 *   1. 全球指数（A 股 + 港股 + 美股 + 亚太，一次拿全）
 *   2. 美股 ETF（东财没有现成的美股 ETF 板块清单）
 *
 * 编码坑：qt.gtimg.cn 返回 **GBK** 文本，小程序只能按 UTF-8 解，中文名必然乱码。
 * 但数值、代码、波浪号都是 ASCII，字节完全一致，所以这里只取数字，
 * 名称一律用本地清单（config.INDEXES / config.US_ETFS），不依赖接口给的名称。
 */
const { TENCENT_QUOTE, INDEXES, US_ETFS } = require('../config/index');
const { get } = require('./http');

/** 腾讯单次建议不超过 60 只，这里都远小于该值 */

function num(v) {
  const x = Number(String(v || '').trim());
  return isFinite(x) ? x : 0;
}

/**
 * 解析一条腾讯行情
 *
 * 字段位置（与后端 data_sources/quotes.py 一致，改动需同步）：
 *   1 名称  2 代码  3 现价  4 昨收  5 今开
 *   30 时间  31 涨跌  32 涨跌幅  33 最高  34 最低
 *   36 成交量(手)  37 成交额(万)  38 换手率  43 振幅
 *   49 量比  58 委比
 */
function parseOne(raw) {
  if (!raw || raw.indexOf('~') < 0) return null;
  const p = raw.split('~');
  if (p.length < 50) return null;
  return {
    code: String(p[2] || '').trim(),
    name: String(p[1] || '').trim(),
    price: num(p[3]),
    prev_close: num(p[4]),
    open: num(p[5]),
    change: num(p[31]),
    change_percent: num(p[32]),
    high: num(p[33]),
    low: num(p[34]),
    volume_hand: num(p[36]),
    amount_wan: num(p[37]),
    turnover_rate: num(p[38]),
    amplitude: num(p[43]),
    volume_ratio: num(p[49]),
    time: String(p[30] || '').trim()
  };
}

/**
 * 批量取腾讯行情
 *
 * @param {string[]} symbols 已经是腾讯格式，如 ['sh000001', 'usSPY']
 * @returns {Promise<Object>} { 'sh000001': quote, ... }，键统一小写
 */
async function fetchQuotes(symbols) {
  if (!symbols.length) return {};
  const url = TENCENT_QUOTE + '/q=' + symbols.join(',');

  const text = await get(url, {
    timeout: 12000,
    text: true,
    header: { Referer: 'https://gu.qq.com/' }
  });

  const out = {};
  String(text || '').split(';').forEach(function (line) {
    const s = line.trim();
    if (!s || s.indexOf('=') < 0) return;
    const eq = s.indexOf('=');
    const key = s.slice(0, eq).replace(/^v_/, '').trim().toLowerCase();
    const raw = s.slice(eq + 1).replace(/^"|"$/g, '');
    const q = parseOne(raw);
    if (!q) return;
    out[key] = q;
    // 美股代码常带交易所后缀（SPY.AM），同时登记无后缀 key，方便按请求码对齐
    const base = key.split('.')[0];
    if (base !== key && !out[base]) out[base] = q;
  });
  return out;
}

/** 指数所属市场，用于分组展示 */
function marketOfIndex(code) {
  if (code.indexOf('sh') === 0 || code.indexOf('sz') === 0) return 'A股';
  if (code.indexOf('hk') === 0) return '港股';
  if (code.indexOf('us') === 0) return '美股';
  if (code.indexOf('kr') === 0) return '亚太';
  return '';
}

/**
 * 全球指数概览
 * 返回 { data: [{code, name, price, change, change_percent, market}] }
 */
async function overview() {
  const symbols = INDEXES.map(function (it) { return it.code; });
  const quotes = await fetchQuotes(symbols);

  const data = [];
  INDEXES.forEach(function (it) {
    const q = quotes[it.code.toLowerCase()];
    if (!q || !q.price) return;
    data.push({
      code: it.code,
      // 名称用本地表：接口返回的是 GBK，不可信
      name: it.name,
      price: q.price,
      change: q.change,
      change_percent: q.change_percent,
      market: marketOfIndex(it.code)
    });
  });

  if (!data.length) throw new Error('指数行情为空');
  return { success: true, data: data, updated_at: new Date().toTimeString().slice(0, 5) };
}

/**
 * 美股 ETF 列表
 *
 * 名称 / 分类取本地清单，价格涨跌取腾讯。缺数据的标的直接跳过，
 * 不拿 0 占位 —— 0 会被渲染成「0.00 -0.00%」，比空行更像出错。
 */
async function usEtfList(p) {
  const o = p || {};
  const keyword = String(o.search || '').trim().toLowerCase();

  const wanted = US_ETFS.filter(function (it) {
    if (!keyword) return true;
    return it.code.toLowerCase().indexOf(keyword) >= 0 ||
      it.name.toLowerCase().indexOf(keyword) >= 0;
  });

  const symbols = wanted.map(function (it) { return 'us' + it.code; });
  const quotes = await fetchQuotes(symbols);

  let data = [];
  wanted.forEach(function (it) {
    const q = quotes[('us' + it.code).toLowerCase()];
    if (!q || !q.price) return;
    data.push({
      code: it.code,
      name: it.name,
      category: it.category,
      price: q.price,
      change: q.change,
      change_percent: q.change_percent,
      prev_close: q.prev_close,
      open: q.open,
      high: q.high,
      low: q.low,
      volume_hand: q.volume_hand,
      amount_wan: q.amount_wan,
      amplitude: q.amplitude,
      volume_ratio: q.volume_ratio,
      time: q.time
    });
  });

  if (o.sort && data.length && data[0][o.sort] !== undefined) {
    const key = o.sort;
    data.sort(function (a, b) {
      return o.asc ? a[key] - b[key] : b[key] - a[key];
    });
  }

  return { success: true, total: data.length, data: data };
}

module.exports = { fetchQuotes, overview, usEtfList, marketOfIndex };
