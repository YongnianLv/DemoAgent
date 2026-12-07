/**
 * 网络层 —— 对 wx.request 的统一封装
 *
 * 做的事：
 *   1. 拼接 baseURL（可在设置页动态改）
 *   2. 统一超时、错误文案（后端失败时会返回 {success:false,msg}，这里直接抛出 msg）
 *   3. 自动维护登录 Cookie（Flask session）：登录后把 Set-Cookie 里的 session
 *      存起来，后续请求手动带上，避免不同基础库对 cookie 的处理差异
 *   4. 401 自动跳登录页
 */
const { API_BASE, STORAGE } = require('../config/index');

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

function setCookieFromHeader(header) {
  if (!header) return;
  const raw = header['Set-Cookie'] || header['set-cookie'] || '';
  if (!raw) return;
  const m = String(raw).match(/session=[^;]+/);
  if (m) wx.setStorageSync(STORAGE.COOKIE, m[0]);
}

function clearCookie() {
  wx.removeStorageSync(STORAGE.COOKIE);
}

function gotoLogin() {
  const pages = getCurrentPages();
  const cur = pages.length ? pages[pages.length - 1].route : '';
  if (cur === 'pages/login/login') return;
  wx.reLaunch({ url: '/pages/login/login' });
}

/**
 * @param {string} path 以 / 开头的接口路径
 * @param {object} options { method, data, timeout, silent, noAuthRedirect }
 */
function request(path, options) {
  const opts = options || {};
  const method = (opts.method || 'GET').toUpperCase();
  const timeout = opts.timeout || 20000;

  return new Promise((resolve, reject) => {
    const header = { 'content-type': 'application/json' };
    const cookie = getCookie();
    if (cookie) header.Cookie = cookie;

    wx.request({
      url: getBase() + path,
      method,
      data: opts.data || {},
      header,
      timeout,
      success(res) {
        setCookieFromHeader(res.header);

        if (res.statusCode === 401) {
          clearCookie();
          if (!opts.noAuthRedirect) gotoLogin();
          const err = new Error('登录已过期，请重新登录');
          err.statusCode = 401;
          reject(err);
          return;
        }

        let body = res.data;
        if (typeof body === 'string') {
          try {
            body = JSON.parse(body);
          } catch (e) {
            body = { success: false, msg: '返回内容无法解析' };
          }
        }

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

        resolve(body || {});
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

function get(path, data, options) {
  return request(path, Object.assign({ method: 'GET', data }, options || {}));
}

function post(path, data, options) {
  return request(path, Object.assign({ method: 'POST', data }, options || {}));
}

function del(path, data, options) {
  return request(path, Object.assign({ method: 'DELETE', data }, options || {}));
}

module.exports = { request, get, post, del, getBase, setBase, clearCookie, getCookie };
