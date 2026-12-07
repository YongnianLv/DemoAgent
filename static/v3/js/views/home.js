/* ==========================================================================
 * 游龙 Agent v3 · 今日（首页）
 *
 * 信息优先级（自上而下 = 用户关心程度）：
 *   ① AI 研判：盘前早报 / 盘中机会 / 盘后复盘（系统自己算，打开就有）
 *   ② 今日机会：B/S 买点 + K线做多 + 5分钟放量，三类信号同榜
 *   ③ 大盘：3 秒判断环境
 *   ④ 涨幅榜：涨得最好的 ETF 有没有主力资金跟进（资金方向）
 *   ⑤ 主力资金 / 监控信号 / 功能入口
 *
 * 两条性能约束：
 *   · 首屏不等 LLM：研判卡先用规则结论渲染，模型正文后台生成后再补。
 *   · 分块渲染：谁先回来谁先画，公网冷启动时不会整页卡在骨架屏。
 * ========================================================================== */

import { api, cachedGet } from '../core/api.js';
import { esc } from '../core/dom.js';
import { icon } from '../core/icons.js';
import { pct, price, cls, yi, has, dateTime, sigName } from '../core/format.js';
import { setHeroSub, setNavbarActions, openPage, switchTab } from '../core/router.js';
import { skeletonCards, emptyState, attachPullToRefresh, toast, sheet } from '../core/ui.js';
import { bindCardInteractions } from '../agentbridge.js';
import { store } from '../core/store.js';

let bodyEl = null;
/** 分块渲染的数据源：每个字段由独立的请求填充 */
let data = { overview: null, hot: null, pool: null, signals: null, opp: null, brief: null };
let loading = false;
let oppTimer = null;
let briefTimer = null;
let briefTries = 0;

/** 机会榜筛选：all / buy / sell；expanded 控制展开条数 */
let oppFilter = 'all';
let oppExpanded = false;

export async function mount(body) {
  bodyEl = body;
  bindCardInteractions(body);
  setNavbarActions('home', `
    <button class="icon-btn" data-refresh aria-label="刷新">${icon('refresh')}</button>
  `);
  body.querySelector('[data-refresh]')?.addEventListener('click', () => load(true));

  setHomeHero();
  render();

  const scroll = body.closest('.scroll');
  if (scroll) attachPullToRefresh(scroll, () => load(true));

  await load();
}

/** 大标题副行：日期 + 交易状态 */
function setHomeHero() {
  const cfg = store.get('config') || {};
  const now = new Date();
  const timeStr = `${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')} 周${'日一二三四五六'[now.getDay()]}`;
  setHeroSub('home', `
    <span>${timeStr}</span>
    <span class="dot ${cfg.trading_session ? 'dot--live' : ''}"></span>
    <span>${cfg.trading_session ? '交易中' : '休市'}</span>
  `);
}

export async function onShow() {
  if (!data) return;
  load(false);
}

async function load(force = false) {
  if (loading) return;
  loading = true;

  render();

  const jobs = [
    loadOpp(force),
    loadBrief(force),

    cachedGet('home:overview', '/api/market-overview', null, { ttl: 30000, force })
      .then((v) => { data.overview = v?.data || []; })
      .catch(() => { data.overview = []; })
      .finally(() => { paint('brief'); paint('index'); }),

    cachedGet('home:hot', '/api/hot-money', { top: 6 }, { ttl: 45000, force })
      .then((v) => { data.hot = v?.data || v || {}; })
      .catch(() => { data.hot = {}; })
      .finally(() => { paint('money'); }),

    cachedGet('home:pool', '/api/watchlist', null, { ttl: 60000, force })
      .then((v) => { data.pool = v?.data || v || {}; })
      .catch(() => { data.pool = {}; })
      .finally(() => paint('signal')),

    cachedGet('home:signals', '/api/signals', { limit: 4 }, { ttl: 30000, force })
      .then((v) => { data.signals = v?.data || []; })
      .catch(() => { data.signals = []; })
      .finally(() => paint('signal')),
  ];

  await Promise.allSettled(jobs);
  loading = false;
}

/** 建立分区容器（之后各接口回来只替换自己那一块） */
function render() {
  if (!bodyEl) return;
  bodyEl.innerHTML = `
    <div data-sec="brief"></div>
    <div data-sec="opp"></div>
    <div data-sec="index"></div>
    <div data-sec="movers"></div>
    <div data-sec="money"></div>
    <div data-sec="signal"></div>
    <div data-sec="entry">${entrySection()}</div>
  `;
  ['brief', 'opp', 'index', 'movers', 'money', 'signal', 'entry'].forEach(paint);
}

/**
 * 每日机会：首次扫描要 20-40 秒，服务端返回 warming，
 * 这里 6 秒后自动再取一次，用户不用手动刷新。
 */
async function loadOpp(force = false) {
  try {
    const v = await cachedGet('home:opp', '/api/opportunities', { days: 3, limit: 40 },
      { ttl: 120000, force });
    data.opp = v || { items: [] };
  } catch (e) {
    data.opp = { items: [], groups: {}, counts: {} };
  }
  paint('opp');
  paint('movers');
  clearTimeout(oppTimer);
  if (data.opp?.warming) {
    oppTimer = setTimeout(() => loadOpp(true), 6000);
  }
}

/**
 * 时段研判：盘前/盘中/盘后各一份。没生成完就 5 秒后追一次，
 * 最多追 6 次（约 30 秒），之后交给下次进页面时刷新。
 */
async function loadBrief(force = false) {
  try {
    const v = await cachedGet('home:brief', '/api/agent/daily-brief', null,
      { ttl: 60000, force });
    data.brief = v || null;
  } catch (e) {
    data.brief = null;
  }
  paint('brief');

  clearTimeout(briefTimer);
  const st = data.brief?.status;
  // 首次生成要等机会榜扫描 + 模型，可能 40-60 秒，这里最多追 12 次（约 1 分钟）
  if ((st === 'generating' || st === 'refreshing') && briefTries < 12) {
    briefTries += 1;
    briefTimer = setTimeout(() => loadBrief(true), 5000);
  } else if (st === 'ready' || st === 'stale') {
    briefTries = 0;
  }
}

const SEC_HINT = '<div class="skeleton sk-card mb-3"></div>';

function paint(name) {
  const node = bodyEl?.querySelector(`[data-sec="${name}"]`);
  if (!node) return;

  const idx = (data.overview || []).filter((q) => has(q.price)).slice(0, 8);
  const hot = data.hot || {};
  const stocks = hot.stocks || [];
  const etfs = hot.etfs || [];
  const signals = data.signals || [];
  const pool = data.pool || {};

  if (name === 'entry') {
    bindNode(node);
    return;
  }

  let html = '';
  if (name === 'brief') {
    if (data.brief === null && data.overview === null) html = SEC_HINT;
    else html = briefSection(data.brief, idx, stocks);
  } else if (name === 'opp') {
    html = oppSection(data.opp);
  } else if (name === 'movers') {
    html = moversSection(data.opp?.movers);
  } else if (name === 'index') {
    html = idx.length ? indexSection(idx) : (data.overview === null ? SEC_HINT : '');
  } else if (name === 'money') {
    html = (stocks.length || etfs.length) ? moneySection(stocks, etfs) : (data.hot === null ? SEC_HINT : '');
  } else if (name === 'signal') {
    html = (data.signals === null && data.pool === null) ? SEC_HINT : signalSection(signals, pool);
  }

  node.innerHTML = html;
  bindNode(node);
}

/** 绑定某个区块内的交互（每次重绘都要重绑，避免监听器叠加） */
function bindNode(node) {
  // AI 解读今日行情
  node.querySelector('[data-ask-ai]')?.addEventListener('click', () => {
    const idx = (data.overview || []).filter((q) => has(q.price)).slice(0, 8);
    const stocks = (data.hot || {}).stocks || [];
    sessionStorage.setItem('yl_ask_once', briefQuestion(idx, stocks));
    switchTab('chat');
  });

  // 研判卡：展开全文
  node.querySelector('[data-brief-more]')?.addEventListener('click', () => {
    const b = data.brief || {};
    const body = (b.narrative || '').trim();
    sheet({
      title: `${b.phase_label || 'AI'}研判 · ${b.generated_at || ''}`,
      html: `
        <div class="brief-sheet">
          <div class="brief-sheet-head">${esc(b.headline || '')}</div>
          ${(b.points || []).length ? `<ul class="brief-sheet-list">${b.points.map((p) => `<li>${esc(p)}</li>`).join('')}</ul>` : ''}
          ${body ? `<div class="brief-sheet-body">${miniMd(body)}</div>` : ''}
          ${(b.actions || []).length ? `<div class="brief-sheet-actions"><div class="caption">下一步</div>${b.actions.map((a) => `<div class="brief-action">· ${esc(a)}</div>`).join('')}</div>` : ''}
          <div class="caption" style="margin-top:12px;color:var(--text-3)">
            ${esc(b.date || '')} ${esc(b.generated_at || '')} · ${b.llm_used ? 'AI 生成' : '规则生成'} · 覆盖 ${b.scanned || 0} 只
          </div>
        </div>`,
    });
  });

  // 让 AI 扫一遍今天的三类机会
  node.querySelector('[data-ask-bs]')?.addEventListener('click', () => {
    sessionStorage.setItem('yl_ask_once',
      '用 bs_opportunities 扫一遍今天的机会（资金共振 B/S、K线做多、5分钟放量），' +
      '挑最值得关注的 2-3 个，告诉我理由、触发条件和风险');
    switchTab('chat');
  });

  // 机会行：跳到资金页定位
  // 用 data-opp-code 而不是 data-code：agentbridge 在 body 上挂了全局委托，同名会被先截走。
  node.querySelectorAll('.bs-row[data-opp-code]').forEach((row) => {
    row.addEventListener('click', (e) => {
      e.stopPropagation();
      const code = row.dataset.oppCode;
      if (!code) return;
      localStorage.setItem('yl_ff_code', code);
      switchTab('money');
    });
  });

  // 涨幅榜行：同样跳资金页
  node.querySelectorAll('.mover-row').forEach((row) => {
    row.addEventListener('click', (e) => {
      e.stopPropagation();
      const code = row.dataset.moverCode;
      if (!code) return;
      localStorage.setItem('yl_ff_code', code);
      switchTab('money');
    });
  });

  // 机会筛选与展开
  node.querySelectorAll('[data-opp-filter]').forEach((btn) => {
    btn.addEventListener('click', () => {
      oppFilter = btn.dataset.oppFilter;
      paint('opp');
    });
  });
  node.querySelector('[data-opp-expand]')?.addEventListener('click', () => {
    oppExpanded = !oppExpanded;
    paint('opp');
  });

  node.querySelectorAll('[data-goto]').forEach((el) => {
    el.addEventListener('click', () => {
      const page = el.dataset.goto;
      if (['market', 'money', 'monitor', 'chat'].includes(page)) switchTab(page);
      else openSecondary(page);
    });
  });
}

/* ==========================================================================
 * ① AI 研判（盘前 / 盘中 / 盘后）
 * ========================================================================== */

/** 极简 Markdown：只处理加粗和换行（模型最常用的两种格式），其余内容一律转义。
 *  另外兜底清掉行首的列表符号/编号 —— 提示词已要求纯段落，但模型偶有违反，
 *  不清理的话用户在「展开全文」里会看到裸露的 "- " 和 "1)"。
 */
function miniMd(text) {
  return esc(text || '')
    .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
    .replace(/^#{1,4}\s*/gm, '')
    .replace(/^[ \t]*[-*·][ \t]+/gm, '· ')
    .replace(/^[ \t]*\d+[.)][ \t]+/gm, '')
    .replace(/\n/g, '<br>');
}

/** 规则兜底：模型没算完时也要有内容 */
function briefFallback(idx, stocks) {
  const leader = idx[0];
  const ups = idx.filter((q) => Number(q.change_percent) > 0).length;
  const flowLeader = stocks[0];

  let title;
  if (leader) {
    title = `${leader.name} ${Number(leader.change_percent) >= 0 ? '涨' : '跌'} ${Math.abs(Number(leader.change_percent)).toFixed(2)}%，${ups >= idx.length / 2 ? '多数指数走强' : '指数分化'}`;
  } else if (flowLeader) {
    title = `主力资金净流入最多：${flowLeader.name} ${yi(Number(flowLeader.main_net_flow || 0) / 1e8)} 亿`;
  } else {
    title = '今日行情';
  }

  const points = [];
  if (leader) points.push(`${leader.name} ${price(leader.price)}（${pct(leader.change_percent, { sign: true })}）`);
  if (flowLeader) points.push(`主力最集中：${flowLeader.name}，净流入 ${yi(Number(flowLeader.main_net_flow || 0) / 1e8)} 亿`);
  if (idx.length) points.push(ups >= idx.length / 2 ? '情绪偏暖，可关注资金持续流入方向' : '情绪偏谨慎，优先看防御性品种');

  return { title, points };
}

function briefSection(brief, idx, stocks) {
  const hasBrief = brief && (brief.headline || (brief.points || []).length);
  const fallback = briefFallback(idx, stocks);

  const phase = brief?.phase_label || '';
  const phaseCls = brief?.phase === 'pre' ? 'brief-phase--pre'
    : brief?.phase === 'post' ? 'brief-phase--post' : 'brief-phase--live';
  const pending = !hasBrief || brief?.status === 'generating';

  const title = hasBrief ? brief.headline : fallback.title;
  const points = hasBrief && (brief.points || []).length ? brief.points : fallback.points;
  const canMore = hasBrief && (brief.narrative || (brief.actions || []).length);

  // 盘前把最新快讯直接摊开：用户一打开就知道隔夜发生了什么，不用再点进快讯页
  const news = (brief?.phase === 'pre' ? (brief.news || []) : []).slice(0, 3);

  return `
    <div class="brief">
      <div class="brief-inner">
        <div class="brief-head">
          <span class="spark">${icon('sparkles')}</span>
          <span>${phase ? phase + '研判' : 'AI 速览'}</span>
          ${phase ? `<span class="brief-phase ${phaseCls}">${esc(phase)}</span>` : ''}
          ${pending ? '<span class="brief-dot">生成中</span>' : ''}
          <span class="brief-time">${esc(brief?.generated_at || '')}</span>
        </div>
        <div class="brief-title">${esc(title)}</div>
        ${points.length ? `<div class="brief-points">${points.slice(0, 3).map((p) => `<div class="brief-point">· ${esc(p)}</div>`).join('')}</div>` : ''}
        ${news.length ? `
          <div class="brief-news">
            ${news.map((n) => `
              <div class="brief-news-item" data-goto="news">
                <span class="brief-news-time">${esc(String(n.time || '').slice(-5))}</span>
                <span class="brief-news-title">${esc(n.title || n.content || '')}</span>
              </div>`).join('')}
          </div>` : ''}
        <div class="brief-foot">
          ${canMore
            ? `<button class="btn btn--sm btn--primary" data-brief-more>展开全文</button>`
            : `<button class="btn btn--sm btn--primary" data-ask-ai>让 AI 解读</button>`}
          <button class="brief-cta" data-goto="chat">直接提问 ${icon('chevronRight')}</button>
        </div>
      </div>
    </div>
  `;
}

/* ==========================================================================
 * ② 今日机会（B/S + K线做多 + 5分钟放量）
 * 这是产品的核心：每天一屏看完「谁出了买点、谁趋势成立、谁在放量」。
 * ========================================================================== */

function oppSection(opp) {
  if (opp === null) return SEC_HINT;

  const all = opp.items || [];
  const counts = opp.counts || {};
  const total = all.length;

  if (opp.warming && !total) {
    return `
      <div class="card bs-card">
        <div class="bs-head">
          <div class="card-title">今日机会</div>
          <div class="bs-counts"><span class="badge badge--accent">扫描中</span></div>
        </div>
        <div class="bs-empty">正在扫描资金共振、K线与量能信号，约 20 秒…</div>
      </div>`;
  }

  const buys = all.filter((r) => r.side === 'buy');
  const sells = all.filter((r) => r.side === 'sell');
  const klineAll = all.filter((r) => r.kind === 'kline');
  const volumeAll = all.filter((r) => r.kind === 'volume');

  let list = all;
  if (oppFilter === 'buy') list = buys;
  else if (oppFilter === 'sell') list = sells;
  else if (oppFilter === 'kline') list = klineAll;
  else if (oppFilter === 'volume') list = volumeAll;

  const shown = list.slice(0, oppExpanded ? 10 : 4);

  const chip = (key, label, n) => `
    <button class="opp-chip ${oppFilter === key ? 'is-active' : ''}" data-opp-filter="${key}">
      ${label}${n !== undefined ? `<span class="opp-chip-n">${n}</span>` : ''}
    </button>`;

  return `
    <div class="card bs-card">
      <div class="bs-head">
        <div class="card-title">今日机会</div>
        <div class="bs-counts">
          <span class="sig-mark sig-mark--b">B ${counts.bs_buy || 0}</span>
          <span class="sig-mark sig-mark--k">K ${counts.kline || 0}</span>
          <span class="sig-mark sig-mark--v">量 ${counts.volume || 0}</span>
          <span class="sig-mark sig-mark--s">S ${counts.bs_sell || 0}</span>
        </div>
      </div>

      <div class="opp-filter">
        ${chip('all', '全部', total)}
        ${chip('buy', '多头', buys.length)}
        ${chip('kline', 'K线', counts.kline || 0)}
        ${chip('volume', '放量', counts.volume || 0)}
        ${chip('sell', '空头', sells.length)}
      </div>

      ${shown.length ? shown.map(oppRow).join('') : `<div class="bs-empty">${
        oppFilter === 'sell' ? '近期没有卖点信号'
          : oppFilter === 'kline' ? '当前没有 K线做多信号'
          : oppFilter === 'volume' ? '当前没有放量信号'
          : '当前没有多头信号，等下一次扫描'
      }</div>`}

      ${list.length > 4 ? `
        <button class="opp-more" data-opp-expand>
          ${oppExpanded ? '收起' : `查看全部 ${list.length} 条`}
        </button>` : ''}

      <div class="caption" style="padding:7px var(--sp-4) 0;color:var(--text-3)">
        已扫 ${opp.scanned || 0} 只
        · 行情 ${esc(opp.asof || String(opp.updated_at || '').slice(11) || '--')}
        ${opp.bs_date ? ` · 日线信号 ${esc(String(opp.bs_date).slice(5))}` : ''}
        ${opp.session_label ? ' · ' + esc(opp.session_label) : ''}
      </div>
      <div class="bs-foot">
        <button class="btn btn--block btn--sm" data-ask-bs>${icon('sparkles')} 让 AI 找今天的机会</button>
      </div>
    </div>
  `;
}

function oppRow(r) {
  const kind = r.kind || 'bs';
  const markStr = String(r.mark || '');

  let mark = 'B';
  let markCls = 'sig-mark--b';
  if (kind === 'bs') {
    mark = markStr === 'BS' ? 'B/S' : (markStr || 'B');
    markCls = markStr.includes('B') ? (markStr === 'BS' ? 'sig-mark--bs' : 'sig-mark--b') : 'sig-mark--s';
  } else if (kind === 'kline') {
    mark = 'K';
    markCls = 'sig-mark--k';
  } else {
    mark = '量';
    markCls = r.side === 'buy' ? 'sig-mark--v' : 'sig-mark--vd';
  }

  const tags = [
    ...(r.confluence || []).map((s) => `<span class="bs-tag">共振 ${esc(s)}</span>`),
    ...(r.conflict || []).map((s) => `<span class="bs-tag bs-tag--warn">与${esc(s)}分歧</span>`),
  ].join('');

  const right = kind === 'bs'
    ? `<div class="bs-ratio num ${cls(r.main_ratio)}">${pct(r.main_ratio, { sign: true })}</div>
       <div class="bs-ratio-label">净占比</div>`
    : `<div class="bs-ratio num">${price(r.price)}</div>
       <div class="bs-ratio-label">${esc(r.time || (kind === 'kline' ? 'K线' : '放量'))}</div>`;

  return `
    <div class="bs-row" data-opp-code="${esc(r.code)}" data-opp-name="${esc(r.name || '')}">
      <span class="sig-mark ${markCls}">${mark}</span>
      <div style="min-width:0">
        <div class="bs-name">${esc(r.name || r.code)}</div>
        <div class="bs-sub">
          <span>信号 ${esc(String(r.date || '').slice(5))}${r.time ? ' ' + esc(r.time) : ''}</span>
          <span>·</span>
          <span>${esc(r.code || '')}</span>
          <span class="opp-detail">${esc(r.detail || '')}</span>
          ${has(r.today_ratio)
            ? `<span class="opp-today ${cls(r.today_ratio)}">今日主力 ${pct(r.today_ratio, { sign: true })}</span>`
            : ''}
          ${tags}
        </div>
      </div>
      <div>${right}</div>
    </div>
  `;
}

/* ==========================================================================
 * ③ 涨幅榜（资金方向）
 * 单看涨幅没用：涨得多但主力净流出，是背离。
 * ========================================================================== */

function moversSection(movers) {
  const rows = (movers?.gainers || []).filter((r) => has(r.change_pct)).slice(0, 5);
  if (!rows.length) return '';

  return `
    <div class="section-head">
      <div class="section-title">ETF 涨幅榜</div>
      <span class="section-sub">资金方向</span>
      <button class="section-more" data-goto="market">行情 ${icon('chevronRight')}</button>
    </div>
    <div class="list">
      ${rows.map((r, i) => `
        <div class="quote-row quote-row--rank mover-row" data-mover-code="${esc(r.code)}" style="min-height:54px">
          <div class="rank-no">${i + 1}</div>
          <div class="quote-id">
            <div class="quote-name">${esc(r.name || r.code)}</div>
            <div class="quote-code">${esc(r.code || '')}</div>
          </div>
          <div class="quote-num">
            <div class="quote-price num ${cls(r.change_pct)}" style="font-size:16px">${pct(r.change_pct, { sign: true })}</div>
            <div class="quote-chg-label ${cls(r.main_net_yi)}">
              主力 ${r.main_net_yi === null || r.main_net_yi === undefined ? '--' : yi(r.main_net_yi) + '亿'}
            </div>
          </div>
        </div>
      `).join('')}
    </div>
    ${movers.flow_text ? `
      <div class="flow-hint ${Number(movers.flow_yi) >= 0 ? 'up' : 'down'}">
        ${icon('info')} ${esc(movers.flow_text)}
      </div>` : ''}
  `;
}

/* ---------- ④ AI 速览的提问模板 ---------- */

function briefQuestion(idx, stocks) {
  const sh = idx.find((q) => String(q.code).includes('000001'));
  const chg = sh && has(sh.change_percent) ? sh.change_percent : null;
  const lead = stocks[0]?.name;
  return `用三句话总结今天 A 股：大盘${chg === null ? '' : (chg >= 0 ? '涨' : '跌') + Math.abs(chg).toFixed(2) + '%'}，` +
    `${lead ? '主力资金最集中在' + lead + '，' : ''}我现在最该关注什么？`;
}

/* ---------- ⑤ 指数 ---------- */

function indexSection(idx) {
  if (!idx.length) return '';
  return `
    <div class="section-head">
      <div class="section-title">大盘</div>
      <button class="section-more" data-goto="market">全部 ${icon('chevronRight')}</button>
    </div>
    <div class="index-scroll">
      ${idx.map((q) => `
        <div class="index-card" data-code="${esc(q.code)}" data-name="${esc(q.name)}">
          <div class="index-name">${esc(q.name || q.code)}</div>
          <div class="index-price num ${cls(q.change_percent)}">${price(q.price)}</div>
          <div class="index-chg ${cls(q.change_percent)}">${pct(q.change_percent, { sign: true })}</div>
        </div>
      `).join('')}
    </div>
  `;
}

/* ---------- ⑥ 主力资金 ---------- */

function moneySection(stocks, etfs) {
  const rows = [...stocks.slice(0, 4), ...etfs.slice(0, 2)];
  if (!rows.length) return '';
  return `
    <div class="section-head">
      <div class="section-title">主力资金</div>
      <button class="section-more" data-goto="money">资金流向 ${icon('chevronRight')}</button>
    </div>
    <div class="list">
      ${rows.map((s, i) => {
        const flow = Number(s.main_net_flow || 0) / 1e8;
        return `
          <div class="quote-row quote-row--rank" data-code="${esc(s.code)}" data-name="${esc(s.name)}" style="min-height:54px">
            <div style="font-size:12px;color:var(--text-3);text-align:center">${i + 1}</div>
            <div class="quote-id">
              <div class="quote-name">${esc(s.name || s.code)}</div>
              <div class="quote-code">${esc(s.code || '')}</div>
            </div>
            <div class="quote-num">
              <div class="quote-price num ${cls(flow)}" style="font-size:15px">${yi(flow)}亿</div>
              <div class="quote-chg ${cls(s.change_percent)}">${pct(s.change_percent, { sign: true })}</div>
            </div>
          </div>`;
      }).join('')}
    </div>
  `;
}

/* ---------- ⑦ 信号 ---------- */

function signalSection(signals, pool) {
  const count = pool?.count || (pool?.stocks || []).length || 0;
  return `
    <div class="section-head">
      <div class="section-title">监控</div>
      <button class="section-more" data-goto="monitor">监控池 ${count} 只 ${icon('chevronRight')}</button>
    </div>
    ${signals.length ? `
      <div class="list" style="padding:8px 0">
        <div class="timeline" style="padding:4px 16px 0 34px">
          ${signals.slice(0, 3).map((s) => `
            <div class="tl-item tl-item--up">
              <div class="row" style="gap:6px">
                <span style="font-size:14px;font-weight:600">${esc(s.name || s.code || '')}</span>
                <span class="badge badge--up">${esc(sigName(s.signal_type))}</span>
                <span class="small dim" style="margin-left:auto">${esc(dateTime(s.created_at).slice(5))}</span>
              </div>
              <div class="small muted mt-1">${esc(s.code || '')}${s.price ? ' · ' + price(s.price) : ''}</div>
            </div>
          `).join('')}
        </div>
      </div>
    ` : `<div class="list"><div class="empty" style="padding:24px">
        <div class="empty-desc">暂无触发信号，去监控页扫一次</div>
      </div></div>`}
  `;
}

/* ---------- ⑧ 入口 ---------- */

function entrySection() {
  const entries = [
    { page: 'momentum', icon: 'trendUp', label: '动量轮动' },
    { page: 'datacenter', icon: 'datacenter', label: '数据中心' },
    { page: 'news', icon: 'news', label: '财经快讯' },
    { page: 'backtest', icon: 'backtest', label: '策略回测' },
    { page: 'settings', icon: 'settings', label: '设置' },
  ];
  return `
    <div class="section-head"><div class="section-title">更多</div></div>
    <div class="entry-grid">
      ${entries.map((e) => `
        <button class="entry" data-goto="${e.page}">
          <span class="entry-icon">${icon(e.icon)}</span>
          <span class="entry-label">${e.label}</span>
        </button>
      `).join('')}
    </div>
  `;
}

async function openSecondary(page) {
  const mod = await import(`./${page}.js`).catch((e) => {
    console.error(e);
    toast('该页面暂未开放');
    return null;
  });
  mod?.open?.();
}

/** 供 Agent 动作跳转时定位 */
export function focusSymbol(code) {
  if (code) switchTab('money');
}
