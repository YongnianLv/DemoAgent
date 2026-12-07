/**
 * 云函数 proxy —— 只做一件事：替小程序去请求后端
 *
 * 为什么需要它：
 *   微信要求 wx.request 只能打「已备案的 https 域名」。这个项目的后端是
 *   cloudflared 隧道地址（域名不受自己控制、还在变），永远过不了白名单。
 *   云函数跑在腾讯云侧，没有这条限制，所以让它当转发站。
 *
 * 设计要点：
 *   1. target 由前端传（event.base），换隧道地址不用重新部署云函数
 *   2. 零依赖，只用 Node 内置 http/https —— 不用在云开发里装 npm 包
 *   3. 原样回传 statusCode / body / set-cookie，让前端拿到的结果与直连一致
 *
 * 入参：{ base, path, method, data, cookie, timeout }
 * 出参：{ ok:true, statusCode, header, data } | { ok:false, statusCode, error }
 */
const http = require('http');
const https = require('https');
const { URL } = require('url');

/** 云函数自身默认超时，前端可传更小的值 */
const DEFAULT_TIMEOUT = 25000;
const MAX_TIMEOUT = 55000;

function toQuery(data) {
  const parts = [];
  Object.keys(data || {}).forEach(function (k) {
    const v = data[k];
    if (v === undefined || v === null) return;
    if (Array.isArray(v)) {
      v.forEach(function (item) {
        parts.push(encodeURIComponent(k) + '=' + encodeURIComponent(item === null ? '' : item));
      });
    } else {
      parts.push(encodeURIComponent(k) + '=' + encodeURIComponent(v));
    }
  });
  return parts.join('&');
}

function forward(target, method, body, headers, timeout) {
  return new Promise(function (resolve, reject) {
    let u;
    try {
      u = new URL(target);
    } catch (e) {
      reject(new Error('目标地址不合法：' + target));
      return;
    }

    const lib = u.protocol === 'https:' ? https : http;
    const req = lib.request(
      {
        protocol: u.protocol,
        hostname: u.hostname,
        port: u.port || (u.protocol === 'https:' ? 443 : 80),
        path: u.pathname + (u.search || ''),
        method: method,
        headers: headers,
        timeout: timeout
      },
      function (res) {
        const chunks = [];
        res.on('data', function (c) {
          chunks.push(c);
        });
        res.on('end', function () {
          resolve({
            statusCode: res.statusCode,
            headers: res.headers,
            raw: Buffer.concat(chunks).toString('utf8')
          });
        });
      }
    );

    req.on('timeout', function () {
      req.destroy(new Error('后端响应超时（' + timeout + 'ms）'));
    });
    req.on('error', function (e) {
      reject(e);
    });

    if (body && body.length) req.write(body);
    req.end();
  });
}

exports.main = async function (event) {
  const ev = event || {};
  const base = String(ev.base || '').replace(/\/+$/, '');

  if (!/^https?:\/\//i.test(base)) {
    return { ok: false, statusCode: 0, error: 'base 不是合法的 http/https 地址：' + base };
  }

  const path = ev.path || '/';
  const method = String(ev.method || 'GET').toUpperCase();
  const data = ev.data || {};
  const timeout = Math.min(Number(ev.timeout) || DEFAULT_TIMEOUT, MAX_TIMEOUT);

  let target = base + path;
  const headers = { accept: 'application/json' };
  let body = null;

  if (ev.cookie) headers.cookie = String(ev.cookie);

  if (method === 'GET' || method === 'HEAD') {
    const qs = toQuery(data);
    if (qs) target += (target.indexOf('?') >= 0 ? '&' : '?') + qs;
  } else {
    body = Buffer.from(JSON.stringify(data));
    headers['content-type'] = 'application/json';
    headers['content-length'] = body.length;
  }

  let res;
  try {
    res = await forward(target, method, body, headers, timeout);
  } catch (e) {
    return { ok: false, statusCode: 0, error: '连不上后端：' + ((e && e.message) || e) };
  }

  let parsed = res.raw;
  if (res.raw) {
    try {
      parsed = JSON.parse(res.raw);
    } catch (e) {
      parsed = res.raw;
    }
  } else {
    parsed = {};
  }

  let setCookie = res.headers['set-cookie'];
  if (Array.isArray(setCookie)) setCookie = setCookie.join('; ');

  return {
    ok: true,
    statusCode: res.statusCode || 200,
    header: { 'set-cookie': setCookie || '' },
    data: parsed
  };
};
