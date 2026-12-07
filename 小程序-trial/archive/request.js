/**
 * 网络层 —— 对两条通道的统一封装
 *
 * 通道一 cloud（默认）：wx.cloud.callFunction → 云函数 proxy → 后端
 *   为什么要有它：微信要求 wx.request 只能打「已备案 https 域名」，
 *   而这个项目的后端是 cloudflared 隧道 + 本机 8777，两者都不可能在
 *   小程序后台过白名单校验。云函数跑在腾讯云侧，不受该限制，
 *   所以把它当成一个只做转发的中转站。
 *
 * 通道二 direct：wx.request 直连，开发者工具勾「不校验合法域名」时能用。
 *
 * 两条通道对上层完全一致：都返回后端 JSON，都抛同样的 Error。
 * 云函数没部署时自动退回 direct 一次，并把 cloudBroken 标出来（设置页可见），
 * 避免体验版打开就整页黑。
 */
const { API_BASE, CLOUD, STORAGE } = require('../config/index');

/* ---------------- 地址与登录态 ---------------- */

function getBase() {
  return (wx.getStorageSync(STORAGE.API_BASE) || API_BASE || '').replace(/\/+$/, '');
}

function setBase(url) {
  const v = String(url || '').trim().replace(/\/+$/, '');
  if (v) wx.setStorageSync(STORAGE.API_BASE, v);
  else wx.removeStorageSync(STORAGE.API_BASE);
}

function getCookie() {
  return wx.getStorageSync(STORAGE.COOKIE) || '';
}

function clearCookie() {
  wx.removeStorageSync(STORAGE.COOKIE);
}

/** header 可能是对象或字符串，键大小写不定，统一抓 session=xxx */
function setCookieFromHeader(header) {
  if (!header) return;
  let raw = '';
  if (typeof header === 'string') {
    raw = header;
  } else {
    raw = header['Set-Cookie'] || header['set-cookie'] || header['SET-COOKIE'] || '';
    if (Array.isArray(raw)) raw = raw.join('; ');
  }
  if (!raw) return;
  const m = String(raw).match(/session=[^;]+/);
  if (m) wx.setStorageSync(STORAGE.COOKIE, m[0]);
}

/* ---------------- 通道选择 ---------------- */

function getMode() {
  const saved = wx.getStorageSync(STORAGE.MODE);
  if (saved === 'cloud' || saved === 'direct') return saved;
  return CLOUD.ENABLED ? 'cloud' : 'direct';
}

function setMode(mode) {
  if (mode === 'cloud' || mode === 'direct') wx.setStorageSync(STORAGE.MODE, mode);
  else wx.removeStorageSync(STORAGE.MODE);
}

function cloudAvailable() {
  return !!(CLOUD.ENABLED && wx.cloud && wx.cloud.callFunction);
}

/** 云开发是否已 init 成功（app.js 里做的）。没成功就别拿云函数去试，省一次失败往返 */
function cloudReady() {
  try {
    const app = getApp();
    return !!(app && app.globalData && app.globalData.cloudReady);
  } catch (e) {
    return false;
  }
}

function cloudBroken() {
  try {
    const app = getApp();
    return !!(app && app.globalData && app.globalData.cloudBroken);
  } catch (e) {
    return false;
  }
}

function markCloudBroken(reason) {
  try {
    const app = getApp();
    if (app && app.globalData) {
      app.globalData.cloudBroken = true;
      app.globalData.cloudBrokenReason = String(reason || '');
    }
  } catch (e) {}
}

/* ---------------- 通道一：云函数中转 ---------------- */

function callProxy(payload) {
  return new Promise((resolve, reject) => {
    wx.cloud.callFunction({
      name: CLOUD.PROXY_FN,
      data: payload,
      success(res) {
        resolve((res && res.result) || {});
      },
      fail(e) {
        reject(new Error((e && e.errMsg) || '云函数调用失败'));
      }
    });
  });
}

/** 判断是不是「云函数根本不存在 / 没部署」这类可以回退的错误 */
function isCloudMissing(err) {
  const m = ((err && err.message) || '').toLowerCase();
  return (
    m.indexOf('function not found') >= 0 ||
    m.indexOf('functionname') >= 0 ||
    m.indexOf('not exist') >= 0 ||
    m.indexOf('-501000') >= 0 ||
    m.indexOf('resource not found') >= 0
  );
}

async function viaCloud(path, method, data, timeout) {
  const out = await callProxy({
    base: getBase(),
    path: path,
    method: method,
    data: data || {},
    cookie: getCookie(),
    timeout: Math.min(timeout || 20000, 50000)
  });

  if (!out || out.ok !== true) {
    const err = new Error((out && out.error) || '中转请求失败');
    err.statusCode = (out && out.statusCode) || 0;
    err.via = 'cloud';
    throw err;
  }

  setCookieFromHeader(out.header);

  const body = parseBody(out.data);
  const status = out.statusCode || 200;

  if (status === 401) {
    clearCookie();
    const err = new Error('登录已过期，请重新登录');
    err.statusCode = 401;
    throw err;
  }
  if (status >= 400) {
    const err = new Error((body && body.msg) || ('请求失败（' + status + '）'));
    err.statusCode = status;
    err.body = body;
    throw err;
  }
  if (body && body.success === false) {
    const err = new Error(body.msg || '服务返回失败');
    err.body = body;
    throw err;
  }
  return body;
}

/* ---------------- 通道二：直连 ---------------- */

function viaDirect(path, method, data, timeout) {
  return new Promise((resolve, reject) => {
    const header = { 'content-type': 'application/json' };
    const cookie = getCookie();
    if (cookie) header.Cookie = cookie;

    wx.request({
      url: getBase() + path,
      method: method,
      data: data || {},
      header: header,
      timeout: timeout || 20000,
      success(res) {
        setCookieFromHeader(res.header);

        if (res.statusCode === 401) {
          clearCookie();
          const err = new Error('登录已过期，请重新登录');
          err.statusCode = 401;
          reject(err);
          return;
        }

        const body = parseBody(res.data);

        if (res.statusCode >= 400) {
          const err = new Error((body && body.msg) || ('请求失败（' + res.statusCode + '）'));
          err.statusCode = res.statusCode;
          err.body = body;
          reject(err);
          return;
        }
        if (body && body.success === false) {
          const err = new Error(body.msg || '服务返回失败');
          err.body = body;
          reject(err);
          return;
        }
        resolve(body);
      },
      fail(e) {
        const msg = /timeout/i.test(e.errMsg || '')
          ? '请求超时，服务可能较慢，请重试'
          : '连不上服务：' + getBase() + '\n请在「设置」里检查服务器地址，或确认后端已启动';
        const err = new Error(msg);
        err.raw = e;
        reject(err);
      }
    });
  });
}

/* ---------------- 公共 ---------------- */

function parseBody(raw) {
  if (raw === null || raw === undefined) return {};
  if (typeof raw !== 'string') return raw;
  try {
    return JSON.parse(raw);
  } catch (e) {
    return { success: false, msg: '返回内容无法解析' };
  }
}

/** 401 统一跳登录（调用方可用 noAuthRedirect 关掉） */
function gotoLoginIfNeeded(err, noAuthRedirect) {
  if (!err || err.statusCode !== 401 || noAuthRedirect) return;
  const pages = getCurrentPages();
  const cur = pages.length ? pages[pages.length - 1].route : '';
  if (cur === 'pages/login/login') return;
  wx.reLaunch({ url: '/pages/login/login' });
}

/**
 * 统一入口
 * @param {string} path 以 / 开头的接口路径
 * @param {object} options { method, data, timeout, noAuthRedirect }
 */
async function request(path, options) {
  const opts = options || {};
  const method = (opts.method || 'GET').toUpperCase();
  const data = opts.data || {};
  const timeout = opts.timeout || 20000;
  const mode = getMode();

  let firstErr = null;

  if (mode === 'cloud' && cloudAvailable() && cloudReady() && !cloudBroken()) {
    try {
      return await viaCloud(path, method, data, timeout);
    } catch (e) {
      // 后端返回的业务错误（带 statusCode）直接抛，回退只会掩盖真实原因
      if (e.statusCode) {
        gotoLoginIfNeeded(e, opts.noAuthRedirect);
        throw e;
      }
      // 云函数本身不通 → 标记后本次退回直连
      firstErr = e;
      markCloudBroken(e.message);
    }
  }

  try {
    return await viaDirect(path, method, data, timeout);
  } catch (e) {
    gotoLoginIfNeeded(e, opts.noAuthRedirect);
    if (firstErr) {
      e.message = e.message + '\n（中转通道也失败：' + firstErr.message + '）';
    }
    throw e;
  }
}

function get(path, data, options) {
  return request(path, Object.assign({ method: 'GET', data }, options || {}));
}

function post(path, data, options) {
  return request(path, Object.assign({ method: 'POST', data }, options || {}));
}

function del(path, data, options) {
  return request(path, Object.assign({ method: 'DELETE', data }, options || {}));
}

/** 设置页「测试连接」用：只走指定通道，不自动回退 */
async function probe(mode, timeout) {
  const t = timeout || 15000;
  if (mode === 'cloud') {
    if (!cloudAvailable()) throw new Error('当前环境不支持云开发（需真实 AppID，测试号不行）');
    if (!cloudReady()) {
      let reason = '';
      try {
        const app = getApp();
        reason = (app && app.globalData && app.globalData.cloudInitError) || '';
      } catch (e) {}
      throw new Error('云开发未初始化' + (reason ? '：' + reason : '，请检查环境 ID'));
    }
    return viaCloud('/api/config', 'GET', {}, t);
  }
  return viaDirect('/api/config', 'GET', {}, t);
}

module.exports = {
  request,
  get,
  post,
  del,
  probe,
  getBase,
  setBase,
  getCookie,
  clearCookie,
  getMode,
  setMode,
  cloudAvailable,
  cloudReady,
  cloudBroken
};
