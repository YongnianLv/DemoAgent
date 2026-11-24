/* A 股 ETF / 美股 ETF 行情：东方财富 clist + 腾讯兜底 */

import { getJson, emJson } from '../lib/http.js';
import { num, round, cached } from '../lib/util.js';
import { fetchQuotes, isEtfCode } from './quotes.js';

const EM_HEADERS = { Referer: 'https://quote.eastmoney.com/' };

const SORT_FIELD = {
  main_net_flow: 'f62',
  change_percent: 'f3',
  turnover_rate: 'f8',
  volume_ratio: 'f10',
  price: 'f2',
  amount: 'f6',
};

const ETF_FS = 'b:MK0021,b:MK0022,b:MK0023,b:MK0024';

/** 常用宽基 / 主题 ETF，用于监控池与信号扫描 */
export const CORE_ETFS = [
  ['510300', '沪深300ETF'],
  ['510500', '中证500ETF'],
  ['159915', '创业板ETF'],
  ['512100', '中证1000ETF'],
  ['588000', '科创50ETF'],
  ['159949', '创业板50ETF'],
  ['513100', '纳指ETF'],
  ['513500', '标普500ETF'],
  ['518880', '黄金ETF'],
  ['512880', '证券ETF'],
  ['512690', '酒ETF'],
  ['512480', '半导体ETF'],
  ['515030', '新能源车ETF'],
  ['512170', '医疗ETF'],
  ['512800', '银行ETF'],
  ['159920', '恒生ETF'],
];

/** 美股 ETF 常用清单（腾讯美股行情） */
export const US_ETFS = [
  ['SPY', 'SPY', '标普500ETF'],
  ['QQQ', 'QQQ', '纳指100ETF'],
  ['DIA', 'DIA', '道指ETF'],
  ['IWM', 'IWM', '罗素2000ETF'],
  ['VOO', 'VOO', '先锋标普500'],
  ['IVV', 'IVV', '安硕标普500'],
  ['VTI', 'VTI', '全市场ETF'],
  ['SMH', 'SMH', '半导体ETF'],
  ['SOXX', 'SOXX', '半导体指数ETF'],
  ['XLK', 'XLK', '科技板块ETF'],
  ['XLF', 'XLF', '金融板块ETF'],
  ['XLE', 'XLE', '能源板块ETF'],
  ['XLV', 'XLV', '医疗板块ETF'],
  ['XLY', 'XLY', '可选消费ETF'],
  ['XLP', 'XLP', '必需消费ETF'],
  ['XLU', 'XLU', '公用事业ETF'],
  ['XLRE', 'XLRE', '房地产ETF'],
  ['GLD', 'GLD', '黄金ETF'],
  ['SLV', 'SLV', '白银ETF'],
  ['TLT', 'TLT', '20年美债ETF'],
  ['IEF', 'IEF', '7-10年美债ETF'],
  ['HYG', 'HYG', '高收益债ETF'],
  ['LQD', 'LQD', '投资级公司债'],
  ['EEM', 'EEM', '新兴市场ETF'],
  ['VEA', 'VEA', '发达市场ETF'],
  ['KWEB', 'KWEB', '中概互联ETF'],
  ['FXI', 'FXI', '中国大盘ETF'],
  ['ARKK', 'ARKK', 'ARK创新ETF'],
  ['TQQQ', 'TQQQ', '三倍做多纳指'],
  ['SQQQ', 'SQQQ', '三倍做空纳指'],
  ['USO', 'USO', '原油ETF'],
  ['GDX', 'GDX', '金矿ETF'],
  ['XBI', 'XBI', '生物科技ETF'],
];

function rowFromEm(r) {
  const mainFlow = num(r.f62);
  return {
    code: String(r.f12 ?? ''),
    name: String(r.f14 ?? ''),
    price: num(r.f2),
    change_percent: round(num(r.f3), 2),
    amount: num(r.f6),
    amount_yi: round(num(r.f6) / 1e8, 2),
    turnover_rate: round(num(r.f8), 2),
    volume_ratio: round(num(r.f10), 2),
    main_net_flow: mainFlow,
    main_net_flow_wan: round(mainFlow / 1e4, 2),
    main_net_yi: round(mainFlow / 1e8, 2),
    main_ratio: round(num(r.f184), 2),
  };
}

const FIELDS = 'f2,f3,f6,f8,f10,f12,f14,f20,f21,f62,f184';

async function fetchEtfClist({ limit = 80, sort = 'main_net_flow', asc = false } = {}) {
  const fid = SORT_FIELD[sort] || 'f62';
  const po = asc ? 0 : 1;
  const pz = Math.min(Math.max(Number(limit) || 80, 1), 200);
  const path =
    '/api/qt/clist/get?pn=1&np=1&fltt=2&invt=2' +
    `&fid=${fid}&po=${po}&pz=${pz}&fs=${encodeURIComponent(ETF_FS)}&fields=${FIELDS}`;
  const json = await emJson(path, {
    headers: EM_HEADERS,
    timeout: 8000,
  });
  const rows = json?.data?.diff || [];
  return rows.map(rowFromEm).filter((r) => r.code && r.price > 0);
}

/** 带进程内缓存的 ETF 榜单，多个接口共享同一份数据 */
export async function getEtfRank(opts = {}) {
  const limit = opts.limit || 80;
  const sort = opts.sort || 'main_net_flow';
  const asc = Boolean(opts.asc);
  return cached(`etf:rank:${limit}:${sort}:${asc}`, 60000, () =>
    fetchEtfClist({ limit, sort, asc }).catch(() => []),
  );
}

/** 搜索：东财 suggest → ulist 补行情 */
export async function searchEtf(keyword, limit = 20) {
  const q = String(keyword || '').trim();
  if (!q) return [];
  const suggestUrl =
    'https://searchapi.eastmoney.com/api/suggest/get?type=14&token=D43BF722C8E33BDC906FB84D85E326E8' +
    `&count=${Math.min(limit, 30)}&input=${encodeURIComponent(q)}`;
  const json = await getJson(suggestUrl, { timeout: 8000 });
  const items = json?.QuotationCodeTable?.Data || [];
  const picked = items
    .filter((it) => it && it.Code && (isEtfCode(it.Code) || /ETF|LOF/i.test(it.Name || '')))
    .slice(0, Math.min(limit, 20));
  if (!picked.length) return [];
  const secids = picked.map((it) => it.QuoteID || it.MktNum + '.' + it.Code).filter(Boolean);
  const path =
    '/api/qt/ulist.np/get?fltt=2&invt=2' +
    `&fields=${FIELDS}&secids=${encodeURIComponent(secids.join(','))}`;
  const listJson = await emJson(path, {
    headers: EM_HEADERS,
    timeout: 8000,
  }).catch(() => null);
  const rows = (listJson?.data?.diff || []).map(rowFromEm);
  if (rows.length) return rows;
  return picked.map((it) => ({ code: it.Code, name: it.Name, price: 0, change_percent: 0 }));
}

export async function fetchEtfData({ limit = 80, sort = 'main_net_flow', asc = false, search = '' } = {}) {
  if (search) {
    const rows = await searchEtf(search, 20);
    return { data: rows, flow_ready: true };
  }
  let rows = await getEtfRank({ limit, sort, asc });
  if (!rows.length) {
    // 兜底：腾讯行情补价格
    const quotes = await fetchQuotes(CORE_ETFS.map(([c]) => c)).catch(() => new Map());
    rows = [...quotes.values()].map((q) => ({
      code: q.code,
      name: q.name,
      price: q.price,
      change_percent: q.change_percent,
      amount: q.amount * 1e4,
      amount_yi: round((q.amount * 1e4) / 1e8, 2),
      turnover_rate: q.turnover_rate,
      volume_ratio: q.volume_ratio,
      main_net_flow: 0,
      main_net_flow_wan: 0,
      main_ratio: 0,
    }));
  }
  return { data: rows, flow_ready: rows.some((r) => r.main_net_flow !== 0) };
}

/** 美股 ETF 行情（腾讯） */
export async function fetchUsEtfData({ search = '', sort = 'change_percent' } = {}) {
  const keyword = String(search || '').trim().toLowerCase();
  const list = US_ETFS.filter(([, code, name]) =>
    !keyword || code.toLowerCase().includes(keyword) || name.toLowerCase().includes(keyword),
  );
  const quotes = await fetchQuotes(list.map(([symbol]) => symbol)).catch(() => new Map());
  let data = list
    .map(([symbol, code, name]) => {
      const q = quotes.get(symbol);
      if (!q || !q.price) return null;
      return {
        code,
        name,
        category: name,
        price: q.price,
        change_percent: q.change_percent,
        amount: q.amount,
        volume: q.volume,
      };
    })
    .filter(Boolean);
  if (sort === 'price') data.sort((a, b) => b.price - a.price);
  else data.sort((a, b) => b.change_percent - a.change_percent);
  return { data };
}

/** 东财热门 ETF（供监控池使用） */
export async function fetchTopEtfs(limit = 8) {
  return (await getEtfRank({ limit: 80, sort: 'main_net_flow' })).slice(0, limit);
}
