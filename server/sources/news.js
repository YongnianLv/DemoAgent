/* 财经快讯：财联社电报 + 华尔街见闻快讯 */

import crypto from 'node:crypto';
import { getJson } from '../lib/http.js';
import { cnDate, cnTime, cnNow, pad2, sleep } from '../lib/util.js';

const CLS_HEADERS = {
  Referer: 'https://www.cls.cn/telegraph',
  'User-Agent':
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 ' +
    '(KHTML, like Gecko) Chrome/120.0 Safari/537.36',
};

function formatCnTime(ts) {
  if (!ts) return '';
  const ms = Number(ts) * 1000;
  const d = cnNow(ms);
  return (
    `${d.getUTCFullYear()}-${pad2(d.getUTCMonth() + 1)}-${pad2(d.getUTCDate())} ` +
    `${pad2(d.getUTCHours())}:${pad2(d.getUTCMinutes())}:${pad2(d.getUTCSeconds())}`
  );
}

function signQuery(params) {
  const qs = Object.keys(params)
    .sort()
    .map((k) => `${k}=${params[k]}`)
    .join('&');
  return crypto.createHash('md5').update(crypto.createHash('sha1').update(qs).digest('hex')).digest('hex');
}

async function fetchCls(limit) {
  const params = {
    app: 'CailianpressWeb',
    category: '',
    last_time: '',
    os: 'web',
    refresh_type: '1',
    rn: String(Math.min(limit, 50)),
    sv: '8.4.6',
  };
  const qs = Object.keys(params)
    .sort()
    .map((k) => `${k}=${params[k]}`)
    .join('&');
  const sign = signQuery(params);
  const url = `https://www.cls.cn/nodeapi/updateTelegraphList?${qs}&sign=${sign}`;
  const json = await getJson(url, { headers: CLS_HEADERS, timeout: 9000 });
  const rows = json?.data?.roll_data || json?.data || [];
  return rows
    .map((r) => ({
      title: String(r.title || r.brief || '').trim(),
      url: r.shareurl || (r.id ? `https://www.cls.cn/detail/${r.id}` : ''),
      source: '财联社',
      time: formatCnTime(r.ctime || r.modified_time),
    }))
    .filter((r) => r.title);
}

async function fetchWscn(limit) {
  const url =
    'https://api-one.wallstcn.com/apiv1/content/lives?channel=global-channel' +
    `&client=pc&limit=${Math.min(limit, 50)}`;
  const json = await getJson(url, { timeout: 9000 });
  const items = json?.data?.items || [];
  return items
    .map((r) => ({
      title: String(r.title || r.content_text || '').replace(/\s+/g, ' ').trim(),
      url: r.uri || (r.id ? `https://wallstreetcn.com/livenews/${r.id}` : ''),
      source: '华尔街见闻',
      time: formatCnTime(r.display_time),
    }))
    .filter((r) => r.title);
}

/**
 * 合并快讯，按时间倒序
 * @param {number} limit
 */
export async function fetchNews(limit = 40) {
  const results = await Promise.allSettled([fetchCls(limit), fetchWscn(limit)]);
  const merged = [];
  results.forEach((r) => {
    if (r.status === 'fulfilled') merged.push(...r.value);
  });
  if (!merged.length) throw new Error('快讯源暂不可用');
  const seen = new Set();
  return merged
    .filter((n) => {
      const key = n.title.slice(0, 40);
      if (seen.has(key)) return false;
      seen.add(key);
      return true;
    })
    .sort((a, b) => String(b.time).localeCompare(String(a.time)))
    .slice(0, Math.min(limit, 80));
}

export { formatCnTime, cnDate, cnTime, sleep };
