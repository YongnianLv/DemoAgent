/* 行情类接口：大盘、ETF、美股 ETF、主力资金、快讯、资金流 */

import { cached, cnDate, cnTime, sessionInfo } from '../lib/util.js';
import { fetchMarketOverview } from '../sources/indexes.js';
import { fetchEtfData, fetchUsEtfData } from '../sources/etf.js';
import { fetchHotMoney } from '../sources/hotMoney.js';
import { fetchNews } from '../sources/news.js';
import { fetchFundFlow, searchSymbols } from '../sources/fundFlow.js';

function stamp() {
  return `${cnDate()} ${cnTime()}`;
}

export async function marketOverview(query) {
  const force = String(query.get('refresh') || '') === 'true';
  const data = await cached('market:overview', 30000, () => fetchMarketOverview(), force);
  return { success: true, data: data.data, updated_at: stamp(), session: sessionInfo() };
}

export async function etfData(query) {
  const limit = Number(query.get('limit') || 80);
  const sort = query.get('sort') || 'main_net_flow';
  const asc = String(query.get('asc') || '') === 'true';
  const search = (query.get('search') || '').trim();
  const key = `market:etf:${limit}:${sort}:${asc}:${search}`;
  const data = await cached(key, 60000, () => fetchEtfData({ limit, sort, asc, search }), false);
  return { success: true, data: data.data, flow_ready: data.flow_ready, updated_at: stamp() };
}

export async function usEtfData(query) {
  const search = (query.get('search') || '').trim();
  const sort = query.get('sort') || 'change_percent';
  const key = `market:us:${search}:${sort}`;
  const data = await cached(key, 20000, () => fetchUsEtfData({ search, sort }), false);
  return { success: true, data: data.data, updated_at: stamp() };
}

export async function hotMoney(query) {
  const top = Number(query.get('top') || 8);
  const data = await cached(`market:hot:${top}`, 60000, () => fetchHotMoney(top), false);
  return { success: true, stocks: data.stocks, etfs: data.etfs, updated_at: stamp() };
}

export async function news(query) {
  const limit = Number(query.get('limit') || 40);
  const items = await cached(`market:news:${limit}`, 60000, () => fetchNews(limit), false);
  return { success: true, data: items, updated_at: stamp() };
}

export async function fundFlow(query) {
  const code = String(query.get('code') || '').trim();
  if (!code) return { success: false, msg: '缺少代码' };
  const force = String(query.get('force') || '') === 'true';
  const key = `fund:${code}`;
  const data = await cached(key, 30000, () => fetchFundFlow(code), force);
  return data;
}

export async function fundFlowSearch(query) {
  const q = String(query.get('q') || '').trim();
  if (!q) return { success: true, data: [] };
  const limit = Number(query.get('limit') || 8);
  const rows = await searchSymbols(q, limit);
  return { success: true, data: rows };
}
