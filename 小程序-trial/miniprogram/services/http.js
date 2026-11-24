/**
 * 网络层 —— 只做三件事
 *
 *   1. 把 wx.request 包成 Promise
 *   2. 多域名容错（东财对同一 IP 有间歇限速，单域名会偶发空响应）
 *   3. 把「网络失败」翻译成人能看懂的错误
 *
 * 这里不含任何业务逻辑，业务在 services/eastmoney.js 与 services/tencent.js。
 */

/**
 * 发一个 GET 请求
 *
 * @param {string} url       完整地址
 * @param {object} [opts]
 * @param {number} [opts.timeout]  毫秒，默认 12s
 * @param {boolean} [opts.text]    true = 按纯文本返回（腾讯行情是 GBK 文本，不走 JSON 解析）
 * @param {object} [opts.header]
 * @returns {Promise<any>} JSON 对象或字符串
 */
function get(url, opts) {
  const o = opts || {};
  return new Promise(function (resolve, reject) {
    wx.request({
      url: url,
      method: 'GET',
      timeout: o.timeout || 12000,
      dataType: o.text ? 'text' : 'json',
      responseType: 'text',
      header: o.header || {},
      success: function (res) {
        if (res.statusCode >= 400) {
          reject(new Error('接口返回 ' + res.statusCode));
          return;
        }
        if (o.text) {
          resolve(typeof res.data === 'string' ? res.data : JSON.stringify(res.data));
          return;
        }
        // dataType:json 时微信已解析；个别情况仍返回字符串，补一次解析
        if (typeof res.data === 'string') {
          try {
            resolve(JSON.parse(res.data));
          } catch (e) {
            reject(new Error('返回内容不是有效 JSON'));
          }
          return;
        }
        resolve(res.data);
      },
      fail: function (e) {
        const msg = (e && e.errMsg) || '';
        if (/timeout/i.test(msg)) {
          reject(new Error('请求超时'));
          return;
        }
        // 未配置 request 合法域名时，微信给的原文是 "url not in domain list"
        if (/domain/i.test(msg) || /not in/i.test(msg)) {
          reject(new Error('域名未加入小程序白名单：' + hostOf(url)));
          return;
        }
        reject(new Error('网络不可用：' + hostOf(url)));
      }
    });
  });
}

function hostOf(url) {
  const m = String(url).match(/^https?:\/\/([^/]+)/);
  return m ? m[1] : url;
}

/**
 * 依次尝试多个域名，第一个成功就返回
 *
 * 东财主域名被限速时会直接断连（不是 4xx），所以这里既捕获 Promise 失败，
 * 也把「返回体为空 / 没有 data 字段」视为失败，继续换下一个域名。
 *
 * @param {string[]} hosts  形如 ['https://push2.eastmoney.com', ...]
 * @param {function(string):string} build  传入 host 返回完整 url
 * @param {object} [opts]   同 get 的 opts，额外支持 opts.isOk(data) 判断有效性
 */
async function tryHosts(hosts, build, opts) {
  const o = opts || {};
  let lastErr = null;
  for (let i = 0; i < hosts.length; i++) {
    const url = build(hosts[i]);
    try {
      const data = await get(url, o);
      if (o.isOk && !o.isOk(data)) {
        lastErr = new Error('返回数据为空（' + hostOf(url) + '）');
        continue;
      }
      return data;
    } catch (e) {
      lastErr = e;
    }
  }
  throw lastErr || new Error('所有数据源都不可用');
}

module.exports = { get, tryHosts, hostOf };
