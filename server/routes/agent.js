/* Agent 接口：规则版研判 / 对话 / 流式对话 */

import { cached, cnDate, cnTime, sessionInfo, sleep } from '../lib/util.js';
import { fetchMarketOverview } from '../sources/indexes.js';
import { fetchHotMoney } from '../sources/hotMoney.js';
import { fetchEtfData } from '../sources/etf.js';
import { fetchNews } from '../sources/news.js';
import { fetchFundFlow } from '../sources/fundFlow.js';
import { getLastScan, getSignals, getPool, addManual } from '../store.js';

const DISCLAIMER = '以上为公开数据的整理与规则统计，不构成投资建议。';

async function loadContext() {
  const [overview, hot, etf, news] = await Promise.all([
    fetchMarketOverview().catch(() => ({ data: [], a_share: [], global: [] })),
    fetchHotMoney(5).catch(() => ({ stocks: [], etfs: [] })),
    fetchEtfData({ limit: 20, sort: 'change_percent' }).catch(() => ({ data: [] })),
    fetchNews(10).catch(() => []),
  ]);
  return { overview, hot, etf, news };
}

function pctText(v) {
  const n = Number(v);
  if (!Number.isFinite(n)) return '--';
  return `${n >= 0 ? '+' : ''}${n.toFixed(2)}%`;
}

function buildBrief(ctx) {
  const idx = (ctx.overview.data || []).filter((q) => q.price > 0);
  const a = idx.filter((q) => String(q.code).startsWith('sh') || String(q.code).startsWith('sz') || String(q.code).startsWith('bj'));
  const leader = a[0] || idx[0];
  const ups = a.filter((q) => Number(q.change_percent) > 0).length;
  const stocks = ctx.hot.stocks || [];
  const etfs = ctx.hot.etfs || [];
  const flowLeader = stocks[0] || etfs[0];
  const mover = [...(ctx.etf.data || [])].sort((x, y) => Number(y.change_percent) - Number(x.change_percent))[0];
  const info = sessionInfo();

  const headline = leader
    ? `${leader.name} ${pctText(leader.change_percent)}，${ups >= Math.ceil(a.length / 2) ? '主要指数多数走强' : '指数分化'}${
        flowLeader ? `，主力最集中于 ${flowLeader.name}` : ''
      }`
    : '今日行情速览';

  const points = [];
  if (leader) {
    points.push(`${leader.name} ${Number(leader.price).toFixed(2)}（${pctText(leader.change_percent)}）`);
  }
  if (flowLeader) {
    points.push(
      `主力资金榜首：${flowLeader.name}，净流入 ${(Number(flowLeader.main_net_flow || 0) / 1e8).toFixed(2)} 亿（${Number(
        flowLeader.change_percent || 0,
      ).toFixed(2)}%）`,
    );
  }
  if (mover) {
    points.push(`ETF 涨幅领先：${mover.name}（${pctText(mover.change_percent)}）`);
  }
  points.push(
    ups >= Math.ceil(a.length / 2)
      ? `A 股主要指数 ${ups}/${a.length} 上涨，情绪偏暖，优先跟踪资金持续流入方向`
      : `A 股主要指数仅 ${ups}/${a.length} 上涨，情绪偏谨慎，注意控制仓位`,
  );

  const actions = [
    '在「资金流向」查看 ETF / 个股的主力净流入与历史变化',
    '把关注的标的加入监控池，盘中扫描 K 线与量能信号',
  ];

  const narrative =
    `${leader ? `${leader.name} 当前 ${Number(leader.price).toFixed(2)} 点（${pctText(leader.change_percent)}）。` : ''}` +
    `${flowLeader ? `主力资金层面，${flowLeader.name} 以 ${(Number(flowLeader.main_net_flow || 0) / 1e8).toFixed(2)} 亿元净流入居前。` : ''}` +
    `${mover ? `ETF 市场中 ${mover.name} 表现最强，涨幅 ${pctText(mover.change_percent)}。` : ''}` +
    `当前处于${info.label}，短线可结合资金净占比与量能变化观察持续性。${DISCLAIMER}`;

  const preNews =
    info.phase === 'pre'
      ? (ctx.news || []).slice(0, 5).map((n) => ({ time: n.time, title: n.title }))
      : [];

  return {
    success: true,
    status: 'ready',
    phase: info.phase,
    phase_label: info.label,
    headline,
    points: points.slice(0, 4),
    actions,
    narrative,
    generated_at: `${cnDate()} ${cnTime()}`,
    date: cnDate(),
    scanned: stocks.length + etfs.length,
    llm_used: false,
    news: preNews,
  };
}

export async function dailyBrief() {
  const ctx = await cached('agent:brief-context', 45000, loadContext, false);
  return buildBrief(ctx);
}

function findCode(question, context) {
  if (context && context.symbol) return String(context.symbol);
  const match = String(question || '').match(/\b(\d{6})\b/);
  return match ? match[1] : '';
}

async function answer(question, context) {
  const q = String(question || '');
  const code = findCode(q, context);

  if (code && /加入|添加|监控|关注/.test(q)) {
    const pool = await addManual(code, '');
    const row = (pool.stocks || []).find((r) => r.code === code);
    return `已把 **${row?.name || code}（${code}）** 加入监控池，当前监控池共 ${pool.count || 0} 只。可在「监控」页点扫描，获取 K 线与量能信号。`;
  }

  if (code) {
    try {
      const flow = await fetchFundFlow(code);
      const t = flow.today || {};
      const accum = flow.accum || {};
      const sentiment = Number(t.main_net_yi) >= 0 ? '净流入' : '净流出';
      return (
        `**${flow.name}（${flow.code}）** 资金面速览\n\n` +
        `- 最新价：${Number(t.close || 0).toFixed(3)}（${pctText(t.change_pct)}）\n` +
        `- 今日主力${sentiment}：${Number(t.main_net_yi || 0).toFixed(2)} 亿元，净占比 ${Number(t.main_ratio || 0).toFixed(2)}%\n` +
        `- 近 3 日累计：${Number(accum['3d'] || 0).toFixed(2)} 亿；近 5 日：${Number(accum['5d'] || 0).toFixed(2)} 亿\n` +
        `- 超大单 ${Number(t.super_net_wan || 0).toFixed(0)} 万，大单 ${Number(t.big_net_yi || 0).toFixed(2)} 亿\n\n` +
        `${DISCLAIMER}`
      );
    } catch {
      /* 回落到通用回答 */
    }
  }

  const ctx = await cached('agent:brief-context', 45000, loadContext, false);

  if (/新闻|消息|快讯|隔夜/.test(q)) {
    const rows = (ctx.news || []).slice(0, 6);
    if (!rows.length) return `暂时没有取到快讯，稍后可在「财经快讯」页刷新。`;
    return `**最新快讯**\n\n${rows.map((n) => `- ${String(n.time).slice(5, 16)} ${n.title}`).join('\n')}\n\n${DISCLAIMER}`;
  }

  if (/机会|信号|买点|扫描|推荐/.test(q)) {
    const last = getLastScan();
    const signals = getSignals(6);
    if (signals.length) {
      return (
        `**近期信号（${last?.scanned || 0} 只已扫）**\n\n` +
        signals.map((s) => `- ${s.name || s.code}：${s.signal_type === 'long' ? 'K线做多' : '5分钟放量'} ${s.note || ''}`).join('\n') +
        `\n\n${DISCLAIMER}`
      );
    }
    const etf = [...(ctx.etf.data || [])].sort((a, b) => Number(b.change_percent) - Number(a.change_percent)).slice(0, 5);
    return (
      `**ETF 强势观察名单**\n\n` +
      etf.map((r) => `- ${r.name}（${r.code}）${pctText(r.change_percent)}`).join('\n') +
      `\n\n可在监控页点「扫描」获取 K 线与量能信号。\n\n${DISCLAIMER}`
    );
  }

  if (/资金|主力|流入|流出/.test(q)) {
    const stocks = (ctx.hot.stocks || []).slice(0, 5);
    return (
      `**今日主力资金榜**\n\n` +
      stocks
        .map(
          (s) =>
            `- ${s.name}（${s.code}）：净流入 ${(Number(s.main_net_flow || 0) / 1e8).toFixed(2)} 亿，净占比 ${Number(
              s.main_ratio || 0,
            ).toFixed(1)}%`,
        )
        .join('\n') +
      `\n\n${DISCLAIMER}`
    );
  }

  if (/ETF/i.test(q)) {
    const etf = [...(ctx.etf.data || [])].sort((a, b) => Number(b.change_percent) - Number(a.change_percent)).slice(0, 6);
    return `**ETF 涨幅榜**\n\n${etf.map((r) => `- ${r.name}（${r.code}）${pctText(r.change_percent)}`).join('\n')}\n\n${DISCLAIMER}`;
  }

  const idx = (ctx.overview.data || []).filter((r) => r.price > 0).slice(0, 6);
  const stocks = (ctx.hot.stocks || []).slice(0, 3);
  return (
    `**今日大盘**\n\n` +
    idx.map((r) => `- ${r.name} ${Number(r.price).toFixed(2)}（${pctText(r.change_percent)}）`).join('\n') +
    `\n\n**主力资金**\n\n` +
    stocks
      .map((s) => `- ${s.name}：${(Number(s.main_net_flow || 0) / 1e8).toFixed(2)} 亿`)
      .join('\n') +
    `\n\n可以问我「今日机会」「某只 ETF 的资金面」「最新快讯」等。\n\n${DISCLAIMER}`
  );
}

export async function chat(body) {
  const question = String(body?.question || '').trim();
  if (!question) return { success: false, msg: '问题不能为空' };
  const text = await answer(question, body?.context || {});
  return { success: true, answer: text, cards: [], actions: [], llm_used: false };
}

/** SSE 流式对话 */
export async function chatStream(req, res, body) {
  const question = String(body?.question || '').trim();
  res.writeHead(200, {
    'Content-Type': 'text/event-stream; charset=utf-8',
    'Cache-Control': 'no-cache, no-transform',
    Connection: 'keep-alive',
    'X-Accel-Buffering': 'no',
  });
  const send = (payload) => {
    res.write(`data: ${typeof payload === 'string' ? payload : JSON.stringify(payload)}\n\n`);
  };
  try {
    if (!question) {
      send({ type: 'error', msg: '问题不能为空' });
      res.end();
      return;
    }
    send({ type: 'status', text: '正在读取行情数据…' });
    const text = await answer(question, body?.context || {});
    const chunks = text.match(/[\s\S]{1,24}/g) || [text];
    for (const chunk of chunks) {
      send({ type: 'delta', text: chunk });
      await sleep(12);
    }
    send({ type: 'done', answer: text, llm_used: false });
    send('[DONE]');
  } catch (error) {
    send({ type: 'error', msg: error?.message || '处理失败' });
  } finally {
    res.end();
  }
}

export async function reset() {
  return { success: true };
}

export async function briefReset() {
  return dailyBrief();
}

/** 供调试：当前监控池规模 */
export async function poolInfo() {
  const pool = await getPool(false).catch(() => ({ count: 0 }));
  return { success: true, count: pool.count || 0 };
}
