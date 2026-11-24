/* ==========================================================================
 * 游龙 Agent v3 · 资金流向
 *
 * 设计取舍：这一页只服务一个问题——「钱在往哪走」。
 * 因此顶部是一个巨大的主力净额 + 近 10 日柱状节奏，四档资金和累计放在下面，
 * 明细表默认折叠。旧版把 10 列表格放在首屏，手机上根本无法扫读。
 * ========================================================================== */

import { api, invalidate } from '../core/api.js';
import { esc } from '../core/dom.js';
import { icon } from '../core/icons.js';
import { signalSVG } from '../core/chart.js';
import { pct, price, cls, yi, has, dateTime } from '../core/format.js';
import { setHeroSub, setNavbarActions, switchTab } from '../core/router.js';
import { skeletonCards, emptyState, attachPullToRefresh, toast, sheet } from '../core/ui.js';
import { store, setContext } from '../core/store.js';
import { openSymbolDetail } from './detail.js';

const HOT = ['510300', '512880', '588000', '513050', '159915'];

/**
 * 「万」字段 → 亿。
 * 后端历史行是「万」，但实时行来自东财原始接口、单位是「元」
 * （实测 510300 实时小单 3272988 vs 历史 6401）。这里按数量级判一次，
 * 避免把 327 万元显示成 327 亿。
 */
const wanToYi = (v) => {
  const x = Number(v || 0);
  return Math.abs(x) > 1e6 ? x / 1e8 : x / 1e4;
};

/**
 * 清洗收盘价序列。
 *
 * 后端把「今日实时行」合进 history 时，close 是东财原始价（如 40.56），
 * 而历史行是复权后价格（4.107）——两者差 10 倍，直接画图会出现末尾垂直飙升。
 * 这里用相邻交易日做一致性校验：单日跳变 > 20% 视为口径不一致，回填前一日价格。
 * 后端修正 `_merge_realtime` 的单位后，本函数自然失效（不会再命中）。
 */
function cleanHistory(history = []) {
  const rows = history.map((r) => ({ ...r }));
  for (let i = rows.length - 2; i >= 0; i--) {
    const cur = Number(rows[i].close);
    const prev = Number(rows[i + 1].close);
    if (cur > 0 && prev > 0 && Math.abs(cur / prev - 1) > 0.2) {
      rows[i].close = prev;
      rows[i].close_fixed = true;
    }
  }
  return rows;
}

const state = {
  code: '',
  name: '',
  flow: null,
  loading: false,
  suggestions: [],
  showDetail: false,
  /** 回测结果缓存：{ code, record }，切换标的后失效 */
  bt: null,
};

let bodyEl = null;
let mounted = false;

export async function mount(body, tab) {
  bodyEl = body;
  setNavbarActions('money', `
    <button class="icon-btn" data-refresh aria-label="刷新">${icon('refresh')}</button>
  `);
  body.querySelector('[data-refresh]')?.addEventListener('click', () => load(state.code, true));

  body.innerHTML = `
    <div class="search-box mb-3">
      ${icon('search')}
      <input type="search" placeholder="搜索股票 / ETF 资金流" data-search enterkeyhint="search">
    </div>
    <div class="chip-row mb-3" data-hot>
      ${HOT.map((c) => `<button class="chip" data-hot-code="${c}">${c}</button>`).join('')}
    </div>
    <div data-flow>${skeletonCards(2)}</div>
  `;

  const input = body.querySelector('[data-search]');
  let timer = null;

  input.addEventListener('input', () => {
    clearTimeout(timer);
    const q = input.value.trim();
    if (!q) { searchSuggest(''); return; }   // 清空 → 回到热门列表，而不是关掉
    timer = setTimeout(() => searchSuggest(q), 260);
  });

  // 聚焦即下拉：不用先输入也能看到热门 ETF（q 为空时后端返回热门 30 个）
  input.addEventListener('focus', () => {
    if (!input.value.trim()) searchSuggest('');
  });

  input.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.isComposing) {
      const q = input.value.trim();
      if (/^\d{6}$/.test(q)) { closeSuggest(); load(q); }
      else if (q) { sessionStorage.setItem('yl_ask_once', q + ' 的资金流向'); switchTab('chat'); }
    }
  });

  body.querySelector('[data-hot]').addEventListener('click', (e) => {
    const btn = e.target.closest('[data-hot-code]');
    if (btn) load(btn.dataset.hotCode);
  });

  const scroll = body.closest('.scroll');
  if (scroll) attachPullToRefresh(scroll, () => load(state.code, true));

  mounted = true;

  // 首次进入：优先用户上次看的标的，其次第一只热门
  const last = localStorage.getItem('yl_ff_code') || HOT[0];
  await load(last);

  // 支持外部（tabbar / agent）指定标的
  bodyEl._focusCode && load(bodyEl._focusCode);
}

export async function onShow() {
  // 从首页 B/S 榜 / Agent 跳过来时，localStorage 里带着目标代码
  const pending = localStorage.getItem('yl_ff_code');
  if (pending && pending !== state.code) {
    await load(pending);
    return;
  }
  if (mounted && !state.flow) await load(state.code || HOT[0]);
}

/** Agent / 行情页跳转过来时定位标的 */
export function focusSymbol(code) {
  if (code) load(code);
}

async function searchSuggest(q) {
  try {
    const res = await api.get('/api/fund-flow/search', { q, limit: 8 });
    const items = res.data || res.items || [];
    renderSuggest(items);
  } catch (e) {
    console.warn(e);
  }
}

function renderSuggest(items) {
  const host = bodyEl.querySelector('[data-flow]');
  if (!items.length) return;
  const box = document.createElement('div');
  box.className = 'list';
  box.dataset.suggest = '1';
  box.innerHTML = items.map((s) => `
    <div class="cell" data-sug-code="${esc(s.code)}" data-sug-name="${esc(s.name || '')}">
      <div class="cell-main">
        <div class="cell-label">${esc(s.name || s.code)}</div>
        <div class="cell-desc">${esc(s.code)}${s.category ? ' · ' + esc(s.category) : ''}</div>
      </div>
      <div class="cell-chevron">${icon('chevronRight')}</div>
    </div>
  `).join('');

  closeSuggest();
  host.parentElement.insertBefore(box, host);

  box.addEventListener('click', (e) => {
    const row = e.target.closest('[data-sug-code]');
    if (!row) return;
    closeSuggest();
    bodyEl.querySelector('[data-search]').value = '';
    load(row.dataset.sugCode);
  });
}

function closeSuggest() {
  bodyEl?.querySelectorAll('[data-suggest]').forEach((n) => n.remove());
}

async function load(code, force = false) {
  if (!code || state.loading) return;
  state.loading = true;
  const host = bodyEl.querySelector('[data-flow]');
  host.innerHTML = skeletonCards(2);

  try {
    const res = await api.get('/api/fund-flow', { code, force: force ? 'true' : '' }, { timeout: 25000 });
    if (!res.success) throw new Error(res.msg || '暂无数据');
    state.flow = res;
    state.code = res.code || code;
    state.name = res.name || code;
    localStorage.setItem('yl_ff_code', state.code);
    setContext('money', state.code);
    render();
  } catch (e) {
    host.innerHTML = emptyState({
      iconName: 'money',
      title: '取不到资金流',
      desc: e.message + '。数据源在盘前或限速时可能暂时不可用。',
    });
    setHeroSub('money', `<span class="dim">${esc(code)}</span>`);
  } finally {
    state.loading = false;
  }
}

function render() {
  const raw = state.flow;
  // 收盘价做一次口径清洗（今日实时行与历史行单位不一致，详见 cleanHistory 注释）
  const d = { ...raw, history: cleanHistory(raw.history || []) };
  const today = d.today || {};
  const accum = d.accum || {};
  const history = d.history.slice(0, 12).reverse();  // 旧 → 新，便于画柱

  const main = Number(today.main_net_yi || 0);
  const ratio = Number(today.main_ratio || 0);

  setHeroSub('money', `
    <span>${esc(d.name || '')}</span>
    <span class="dot"></span>
    <span>${esc(d.updated_at || '')}</span>
    ${d.degraded ? '<span class="badge badge--gold">降级数据</span>' : ''}
  `);

  const host = bodyEl.querySelector('[data-flow]');
  // 四档资金用同一基准缩放，否则全是 0 时四条进度条都不可见
  const tiers = [
    ['超大单', wanToYi(today.super_net_wan), today.super_ratio],
    ['大单', Number(today.big_net_yi || 0), today.big_ratio],
    ['中单', wanToYi(today.mid_net_wan), today.mid_ratio],
    ['小单', wanToYi(today.small_net_wan), today.small_ratio],
  ];
  const maxTier = Math.max(...tiers.map((t) => Math.abs(t[1])), 0.01);

  host.innerHTML = `
    <div class="ff-hero">
      <div class="ff-target">
        <span class="ff-target-name">${esc(d.name || '')}</span>
        <span class="ff-target-code">${esc(d.code || '')}</span>
        <span class="badge ${d.is_etf ? 'badge--accent' : ''}">${d.is_etf ? 'ETF' : '个股'}</span>
        <button class="card-action" style="margin-left:auto" data-open-detail>详情 ${icon('chevronRight')}</button>
      </div>

      <div class="ff-main-label">今日主力净流入</div>
      <div class="row" style="align-items:baseline;gap:10px">
        <span class="bignum num ${cls(main)}">${yi(main)}<span class="bignum-unit">亿</span></span>
        <span class="ff-ratio ${cls(ratio)}">${pct(ratio, { sign: true })}</span>
      </div>
      ${main === 0 && (today.realtime || d.degraded) ? '<div class="form-hint" style="margin-top:2px">今日分时资金尚未更新，以下为最近一个交易日的累计口径</div>' : ''}

      ${history.length ? barsHtml(history) : ''}

      <div class="flow-tiers">
        ${tiers.map(([l, v, r]) => tierHtml(l, v, r, maxTier)).join('')}
      </div>

      <div class="accum-grid">
        ${[['3日', accum['3d']], ['5日', accum['5d']], ['20日', accum['20d']], ['60日', accum['60d']]]
          .map(([label, v]) => `
            <div class="accum-item">
              <div class="accum-label">${label}</div>
              <div class="accum-value num ${cls(v)}">${yi(v)}</div>
            </div>`).join('')}
      </div>
    </div>

    <div class="section-head">
      <div class="section-title">策略信号</div>
      <span class="caption dim" style="margin-left:auto">B 买 / S 卖</span>
    </div>
    ${strategyCard(d)}
    ${signalChartCard(d)}

    <div class="section-head">
      <div class="section-title">资金明细</div>
      <button class="section-more" data-toggle-detail>${state.showDetail ? '收起' : '展开'} ${icon('chevronRight')}</button>
    </div>
    <div data-detail class="${state.showDetail ? '' : 'hidden'}">
      ${detailList(d.history || [])}
    </div>
  `;

  host.querySelector('[data-toggle-detail]')?.addEventListener('click', (e) => {
    state.showDetail = !state.showDetail;
    host.querySelector('[data-detail]').classList.toggle('hidden', !state.showDetail);
    e.currentTarget.innerHTML = `${state.showDetail ? '收起' : '展开'} ${icon('chevronRight')}`;
  });

  host.querySelector('[data-open-detail]')?.addEventListener('click', () => {
    openSymbolDetail(state.code, state.name);
  });

  // 明细里带 B/S 的行 → 打开判定依据
  host.querySelectorAll('[data-sig-date]').forEach((row) => {
    const date = row.dataset.sigDate;
    if (!date) return;
    row.style.cursor = 'pointer';
    row.addEventListener('click', () => showSignalDetail(date));
  });

  // B/S 标记点击 → 判定依据（SVG 上直接挂事件，无需图表库）
  host.querySelectorAll('.sig-hit').forEach((g) => {
    const date = g.dataset.sigDate;
    if (!date) return;
    g.addEventListener('click', () => showSignalDetail(date));
  });

  // 回测要 3-6s，异步填充，不挡首屏
  loadBacktest(d.code, d);

  host.querySelector('[data-ai-strategy]')?.addEventListener('click', () => {
    const bt = state.bt && state.bt.code === d.code ? (state.bt.record?.summary || {}) : {};
    const q = bt.win_rate != null
      ? `分析 ${d.name}（${d.code}）的资金共振策略：回测 ${bt.trades} 笔、胜率 ${bt.win_rate}%、总收益 ${bt.total_return_pct}%、最大回撤 ${bt.max_drawdown_pct}%。这些 B/S 信号现在还可信吗？`
      : `分析 ${d.name}（${d.code}）最近的资金流向和 B/S 信号，值不值得关注？`;
    sessionStorage.setItem('yl_ask_once', q);
    switchTab('chat');
  });
}

/* ==========================================================================
 * 策略卡（B/S 次数立即出，回测指标异步填）
 * ========================================================================== */

function strategyCard(d) {
  const sig = d.signals || {};
  const b = Object.values(sig).filter((v) => String(v).includes('B')).length;
  const s = Object.values(sig).filter((v) => String(v).includes('S')).length;
  const ver = d.strategy_version || '';

  return `
    <div class="card">
      <div class="strategy-head">
        <div class="card-title">资金共振策略</div>
        <div class="strategy-bs">
          <span class="sig-mark sig-mark--b">B ${b}</span>
          <span class="sig-mark sig-mark--s">S ${s}</span>
        </div>
      </div>
      <div class="card-sub">主力净占比 ≥ 分位阈值 + 穿头 + 7 日动量，S 为情绪转弱或硬止损${ver ? ' · ' + esc(ver) : ''}</div>
      <div class="strategy-metrics" data-bt>
        ${Array.from({ length: 3 }, () => '<div class="strategy-metric"><div class="skeleton sk-line" style="width:70%"></div></div>').join('')}
      </div>
      <div class="mt-2" data-trades></div>
      <button class="btn btn--block mt-3" data-ai-strategy>
        ${icon('sparkles')} 让 AI 解读这段信号
      </button>
    </div>
  `;
}

function signalChartCard(d) {
  const sig = d.signals || {};
  const hist = (d.history || []).slice(0, 90);
  if (hist.length < 3) return '';
  const n = Object.keys(sig).length;
  return `
    <div class="card card--flush">
      <div class="card-head" style="padding:14px 16px 0">
        <div class="card-title">B/S 信号走势</div>
        <div class="card-sub" style="margin-left:auto">近 ${hist.length} 日 · 共 ${n} 个信号</div>
      </div>
      <div style="padding:0 6px">
        ${signalSVG({ rows: hist.slice().reverse(), signals: sig, height: 210 })}
      </div>
      <div class="chart-legend" style="padding:0 16px 12px">
        <span><i style="background:var(--up)"></i>主力净流入</span>
        <span><i style="background:var(--accent)"></i>收盘价</span>
        <span><i style="background:var(--gold)"></i>点 B/S 看依据</span>
      </div>
    </div>
  `;
}

/** 取回测统计：先读已保存的，没有就现算一次（结果按 code 缓存） */
async function loadBacktest(code, d) {
  const host = bodyEl?.querySelector('[data-bt]');
  if (!host || !code) return;

  if (state.bt && state.bt.code === code) {
    paintBacktest(state.bt.record);
    return;
  }

  let record = null;
  try {
    const r = await api.get(`/api/strategy-stats/${code}`, null, { timeout: 15000 });
    record = r.record;
  } catch (e) {
    try {
      const r = await api.post('/api/strategy-stats', { code }, { timeout: 70000 });
      record = r.record;
    } catch (e2) {
      host.innerHTML = '<div class="strategy-metric" style="grid-column:1/-1"><div class="label">回测暂不可用</div><div class="value" style="font-size:13px;color:var(--text-2)">数据不足或接口超时</div></div>';
      return;
    }
  }

  state.bt = { code, record };
  if (state.code === code) paintBacktest(record);
}

function paintBacktest(record) {
  const host = bodyEl?.querySelector('[data-bt]');
  const tHost = bodyEl?.querySelector('[data-trades]');
  if (!host) return;

  const s = record?.summary || {};
  if (!s.trades) {
    host.innerHTML = '<div class="strategy-metric" style="grid-column:1/-1"><div class="label">回测</div><div class="value" style="font-size:13px">区间内没有完整买卖信号</div></div>';
    return;
  }

  const m = (label, value, unit, trend) => `
    <div class="strategy-metric">
      <div class="label">${label}</div>
      <div class="value ${trend || cls(value)}">${value ?? '--'}<span class="unit">${unit || ''}</span></div>
    </div>`;

  host.innerHTML = [
    m('胜率', s.win_rate, '%', s.win_rate >= 50 ? 'up' : 'down'),
    m('总收益', s.total_return_pct > 0 ? '+' + s.total_return_pct : s.total_return_pct, '%'),
    m('年化', s.annual_return_pct > 0 ? '+' + s.annual_return_pct : s.annual_return_pct, '%'),
    m('最大回撤', s.max_drawdown_pct, '%', 'down'),
    m('交易', s.trades, '笔'),
    m('期末资金', Number(s.final_capital || 0).toLocaleString('zh-CN', { maximumFractionDigits: 0 }), ''),
  ].join('');

  if (tHost && (record.trades || []).length) {
    tHost.innerHTML = `
      <div class="caption dim" style="margin-bottom:2px">最近 ${Math.min(5, record.trades.length)} 笔（10 万本金 · 每笔 1 万）</div>
      ${record.trades.slice(-5).reverse().map((t) => `
        <div class="trade-row">
          <span class="trade-date">${esc(String(t.buy_date || '').slice(5))}</span>
          <span class="trade-arrow">→</span>
          <span class="trade-date">${esc(String(t.sell_date || '').slice(5))}</span>
          <span class="trade-reason">${esc(t.reason === 'hard_stop_loss' ? '止损' : t.reason === 'emotion_weak' ? '情绪转弱' : (t.reason || ''))}</span>
          <span class="trade-ret ${cls(t.return_pct)}">${t.return_pct > 0 ? '+' : ''}${t.return_pct}%</span>
        </div>
      `).join('')}
    `;
  }
}

function barsHtml(history) {
  const max = Math.max(...history.map((h) => Math.abs(Number(h.main_net_yi || 0))), 0.01);
  return `
    <div class="bars mt-3">
      ${history.map((h) => {
        const v = Number(h.main_net_yi || 0);
        const hgt = Math.max(Math.abs(v) / max * 44, 2);
        return `
          <div class="bar-col" title="${esc(h.date)} ${yi(v)}亿">
            <div class="bar ${v >= 0 ? 'bar--up' : 'bar--down'}" style="height:${hgt}px"></div>
          </div>`;
      }).join('')}
    </div>
    <div class="row-between caption dim" style="margin-top:2px">
      <span>${esc(String(history[0]?.date || '').slice(5))}</span>
      <span>近 ${history.length} 个交易日主力净额</span>
      <span>${esc(String(history[history.length - 1]?.date || '').slice(5))}</span>
    </div>
  `;
}

function tierHtml(label, value, ratio, maxAbs = 0) {
  const v = Number(value || 0);
  const r = Number(ratio || 0);
  const base = Number(maxAbs) || Math.abs(v) || 1;
  const w = Math.min(Math.abs(v) / base * 46, 46);   // 半幅最大 46%
  return `
    <div class="tier">
      <div class="tier-label">${label}</div>
      <div class="tier-track">
        <div class="tier-fill ${v >= 0 ? 'up' : 'down'}" style="width:${w}%"></div>
      </div>
      <div class="tier-value num ${cls(v)}">${yi(v)}亿</div>
    </div>
  `;
}

function detailList(history) {
  if (!history.length) return emptyState({ iconName: 'info', title: '暂无明细' });

  const d = state.flow || {};
  const sig = d.signals || {};
  const details = d.signal_details || {};

  return `
    <div class="list">
      ${history.slice(0, 30).map((h) => {
        const mark = String(sig[h.date] || '');
        const hasDetail = mark && details[h.date];
        const markCls = mark === 'BS' ? 'sig-mark--bs' : mark.includes('B') ? 'sig-mark--b' : 'sig-mark--s';
        return `
          <div class="quote-row" style="min-height:52px;grid-template-columns:minmax(0,1fr) auto 44px"
               data-sig-date="${hasDetail ? esc(h.date) : ''}">
            <div class="quote-id">
              <div class="quote-name" style="font-size:14px">${esc(String(h.date || '').slice(5))}</div>
              <div class="quote-code">收盘 ${price(h.close)}</div>
            </div>
            <div class="quote-num">
              <div class="quote-price num ${cls(h.main_net_yi)}" style="font-size:15px">${yi(h.main_net_yi)}亿</div>
              <div class="quote-chg ${cls(h.change_pct)}">${pct(h.change_pct, { sign: true })}</div>
            </div>
            <div style="text-align:right">
              ${mark ? `<span class="sig-mark ${markCls}">${mark === 'BS' ? 'B/S' : mark}</span>` : ''}
            </div>
          </div>
        `;
      }).join('')}
    </div>
    <div class="caption dim" style="padding:8px 2px">
      共 ${history.length} 个交易日，B/S 由「主力净占比 + 穿头 + 7 日动量」共振判定；点带标记的行看判定依据。
    </div>
  `;
}

/** B/S 信号详情弹层（阈值、动量、买入参考、卖出原因） */
function showSignalDetail(date) {
  const d = state.flow || {};
  const det = (d.signal_details || {})[date] || {};
  const mark = det.mark || (d.signals || {})[date] || '';

  const rows = [
    ['信号', mark === 'BS' ? 'B / S' : mark],
    ['主力净占比', has(det.main_ratio) ? pct(det.main_ratio, { sign: true }) : '--'],
    ['主力净流入', has(det.main_net_yi) ? `${yi(det.main_net_yi)} 亿` : '--'],
    ['收盘', has(det.close) ? price(det.close) : '--'],
    ['最高 / 前高', has(det.high) ? `${price(det.high)} / ${price(det.prev_high)}` : '--'],
    ['7 日动量', has(det.momentum7) ? pct(det.momentum7, { sign: true }) : '--'],
    ['买入参考', has(det.entry_ref) ? price(det.entry_ref) : '--'],
    ['触发阈值', has(det.threshold_pct) ? `${pct(det.threshold_pct)}（动态分位）` : '--'],
    ['卖出原因', det.reason === 'hard_stop_loss' ? '硬止损' : det.reason === 'emotion_weak' ? `情绪转弱（连续 ${det.weak_days || '-'} 日）` : '--'],
    ['策略版本', det.strategy_version || '--'],
  ].filter(([, v]) => v !== undefined);

  sheet({
    title: `策略信号 · ${date}`,
    html: `
      <div class="list" style="box-shadow:none;margin-bottom:12px">
        ${rows.map(([k, v]) => `
          <div class="cell" style="min-height:44px">
            <div class="cell-main"><div class="cell-label" style="font-size:14px">${esc(k)}</div></div>
            <div class="cell-value num">${esc(String(v))}</div>
          </div>
        `).join('')}
      </div>
      <div class="form-hint" style="padding:0 4px 8px">
        B = 当日满足买入三条件；S = 情绪转弱连续 N 日 或 相对最近买入硬止损。回测口径：10 万本金、每笔 1 万。
      </div>
    `,
  });
}
