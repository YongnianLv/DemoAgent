/**
 * 本地仓储 —— 自选池 / 信号日志
 *
 * 全部写 wx.storage，不经过任何服务器。这样小程序不需要账号、不需要数据库，
 * 换手机就没了 —— 这是有意为之的取舍，换来的是「打开就能用、不依赖自建后端」。
 *
 * 数据形状：
 *   WATCHLIST  [{ code: '510300', name: '沪深300ETF', asset: 'etf', added_at: 1690000000000 }]
 *   SIGNALS    [{ id, code, name, signal_type, price, detail, created_at }]
 */
const { STORAGE } = require('../config/index');
const fmt = require('../utils/format');

/** 信号日志最多保留条数 */
const MAX_SIGNALS = 40;
/** 自选池上限，防止一次渲染太多行 */
const MAX_WATCH = 50;

function readRaw(key, fallback) {
  try {
    const v = wx.getStorageSync(key);
    return Array.isArray(v) ? v : fallback;
  } catch (e) {
    return fallback;
  }
}

function writeRaw(key, value) {
  try {
    wx.setStorageSync(key, value);
    return true;
  } catch (e) {
    return false;
  }
}

/* ---------------- 自选池 ---------------- */

/** 读自选池（新加的在前） */
function listWatch() {
  return readRaw(STORAGE.WATCHLIST, []);
}

/** 是否已在池里 */
function hasWatch(code) {
  const c = String(code || '');
  return listWatch().some(function (s) { return s.code === c; });
}

/**
 * 加入自选
 * @returns {{ok: boolean, msg: string}}
 */
function addWatch(code, name) {
  const c = String(code || '').trim();
  if (!/^\d{6}$/.test(c)) return { ok: false, msg: '只支持 6 位 A 股 / ETF 代码' };
  const list = listWatch();
  if (list.some(function (s) { return s.code === c; })) {
    return { ok: false, msg: '已经在自选里了' };
  }
  if (list.length >= MAX_WATCH) {
    return { ok: false, msg: '自选最多 ' + MAX_WATCH + ' 个，先移掉几个' };
  }
  list.unshift({
    code: c,
    name: name || c,
    asset: fmt.isEtfCode(c) ? 'etf' : 'stock',
    added_at: Date.now()
  });
  writeRaw(STORAGE.WATCHLIST, list);
  return { ok: true, msg: '已加入自选' };
}

/** 移出自选 */
function removeWatch(code) {
  const c = String(code || '');
  const list = listWatch().filter(function (s) { return s.code !== c; });
  writeRaw(STORAGE.WATCHLIST, list);
  return { ok: true, msg: '已移除' };
}

/* ---------------- 信号日志 ---------------- */

/** 读信号日志（新→旧） */
function listSignals() {
  return readRaw(STORAGE.SIGNALS, []);
}

/**
 * 追加一批信号
 *
 * 同一天同一标的同一类型不重复记 —— 否则每次刷新都会刷出一堆一样的行。
 * @param {Array} items [{code,name,signal_type,price,detail}]
 * @returns {number} 实际新增条数
 */
function appendSignals(items) {
  if (!items || !items.length) return 0;
  const old = listSignals();
  const day = new Date().toISOString().slice(0, 10);
  const seen = {};
  old.forEach(function (s) {
    if (String(s.created_at || '').slice(0, 10) === day) {
      seen[s.code + '|' + s.signal_type] = true;
    }
  });

  const fresh = [];
  items.forEach(function (it) {
    const key = it.code + '|' + it.signal_type;
    if (seen[key]) return;
    seen[key] = true;
    fresh.push({
      id: key + '|' + Date.now(),
      code: it.code,
      name: it.name,
      signal_type: it.signal_type,
      price: it.price,
      detail: it.detail || '',
      created_at: new Date().toISOString().replace('T', ' ').slice(0, 19)
    });
  });

  if (!fresh.length) return 0;
  writeRaw(STORAGE.SIGNALS, fresh.concat(old).slice(0, MAX_SIGNALS));
  return fresh.length;
}

/** 清空信号日志 */
function clearSignals() {
  writeRaw(STORAGE.SIGNALS, []);
}

/** 清空全部本地数据（设置页用） */
function clearAll() {
  [STORAGE.WATCHLIST, STORAGE.SIGNALS, STORAGE.CHAT_LOG, STORAGE.SESSION_ID].forEach(function (k) {
    try {
      wx.removeStorageSync(k);
    } catch (e) {}
  });
}

module.exports = {
  listWatch,
  hasWatch,
  addWatch,
  removeWatch,
  listSignals,
  appendSignals,
  clearSignals,
  clearAll,
  MAX_WATCH
};
