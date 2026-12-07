/* ==========================================================================
 * 游龙 Agent v3 · 行情
 * 三段：A股 ETF / 美股 ETF / 全球指数。
 * 列表用「行卡片」而不是宽表格 —— 手机上一屏能看 8 条，且点击区域完整。
 * ========================================================================== */

import { api, cachedGet, invalidate } from '../core/api.js';
import { esc } from '../core/dom.js';
import { icon } from '../core/icons.js';
import { pct, price, cls, yi, has, compact } from '../core/format.js';
import { setHeroSub, setNavbarActions, switchTab } from '../core/router.js';
import { skeletonRows, emptyState, attachPullToRefresh, toast } from '../core/ui.js';
import { openSymbolDetail } from './detail.js';
import { store } from '../core/store.js';

const TABS = [
  { key: 'a', label: 'A股 ETF' },
  { key: 'us', label: '美股 ETF' },
  { key: 'index', label: '指数' },
];

const SORTS = {
  a: [
    { key: 'main_net_flow', label: '主力净流入' },
    { key: 'change_percent', label: '涨跌幅' },
    { key: 'turnover_rate', label: '换手率' },
    { key: 'volume_ratio', label: '量比' },
  ],
  us: [
    { key: 'change_percent', label: '涨跌幅' },
    { key: 'price', label: '价格' },
  ],
  index: [],
};

const state = {
  tab: 'a',
  sort: 'main_net_flow',
  search: '',
  rows: [],
  flowReady: true,
  loading: false,
  error: '',
};

let bodyEl = null;
let mounted = false;
let searchTimer = null;

export async function mount(body) {
  bodyEl = body;
  setNavbarActions('market', `
    <button class="icon-btn" data-ask aria-label="问 AI">${icon('sparkles')}</button>
  `);
  body.querySelector('[data-ask]')?.addEventListener('click', () => switchTab('chat'));

  body.innerHTML = `
    <div class="market-toolbar">
      <div class="seg" data-seg>
        ${TABS.map((t) => `<button class="seg-item ${t.key === state.tab ? 'is-active' : ''}" data-tab="${t.key}">${t.label}</button>`).join('')}
      </div>
      <div class="search-box">
        ${icon('search')}
        <input type="search" placeholder="搜索代码或名称，也可直接问 AI" data-search enterkeyhint="search">
      </div>
      <div class="sort-bar" data-sortbar></div>
    </div>
    <div data-list>${skeletonRows(6)}</div>
  `;

  body.querySelector('[data-seg]').addEventListener('click', (e) => {
    const btn = e.target.closest('[data-tab]');
    if (!btn || btn.dataset.tab === state.tab) return;
    state.tab = btn.dataset.tab;
    state.search = '';
    body.querySelector('[data-search]').value = '';
    state.sort = SORTS[state.tab][0]?.key || '';
    body.querySelectorAll('[data-tab]').forEach((b) => b.classList.toggle('is-active', b.dataset.tab === state.tab));
    load(true);
  });

  const input = body.querySelector('[data-search]');
  input.addEventListener('input', () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
      state.search = input.value.trim();
      load(true);
    }, 320);
  });
  input.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.isComposing) {
      // 回车且像自然语言 → 交给 AI
      const v = input.value.trim();
      if (v && !/^[0-9a-zA-Z.\s]+$/.test(v)) {
        sessionStorage.setItem('yl_ask_once', v);
        switchTab('chat');
      } else {
        state.search = v;
        load(true);
      }
    }
  });

  const scroll = body.closest('.scroll');
  if (scroll) attachPullToRefresh(scroll, () => load(true));

  mounted = true;
  await load();
}

export async function onShow() {
  if (mounted && !state.rows.length) await load();
}

export function focusSymbol(code) {
  if (!code) return;
  openSymbolDetail(code, '');
}

async function load(force = false) {
  if (!bodyEl || state.loading) return;
  state.loading = true;
  state.error = '';
  renderSort();
  const listEl = bodyEl.querySelector('[data-list]');
  if (!force) listEl.innerHTML = skeletonRows(6);

  try {
    if (state.tab === 'index') {
      const res = await cachedGet('market:index', '/api/market-overview', null, { ttl: 20000, force });
      state.rows = (res?.data || []).filter((q) => has(q.price));
    } else if (state.tab === 'us') {
      const res = await cachedGet(
        'market:us:' + state.search,
        '/api/us-etf-data',
        { search: state.search, sort: state.sort },
        { ttl: 20000, force },
      );
      if (res.success === false) throw new Error(res.msg || '美股 ETF 取数失败');
      state.rows = res.data || [];
    } else {
      const res = await cachedGet(
        'market:a:' + state.search + ':' + state.sort,
        '/api/etf-data',
        { limit: 80, sort: state.sort, asc: 'false', search: state.search },
        { ttl: 20000, force },
      );
      if (res.success === false) throw new Error(res.msg || 'ETF 取数失败');
      state.rows = res.data || [];
      state.flowReady = res.flow_ready !== false;
    }
    render();
  } catch (e) {
    state.error = e.message;
    listEl.innerHTML = emptyState({ iconName: 'info', title: '取数失败', desc: e.message });
    setHeroSub('market', `<span class="muted">数据暂不可用</span>`);
  } finally {
    state.loading = false;
  }
}

function renderSort() {
  const bar = bodyEl?.querySelector('[data-sortbar]');
  if (!bar) return;
  const sorts = SORTS[state.tab] || [];
  if (!sorts.length) {
    bar.innerHTML = '<span class="dim">全球主要指数</span>';
    return;
  }
  bar.innerHTML = sorts.map((s) => `
    <button class="sort-btn ${state.sort === s.key ? 'is-active' : ''}" data-sort="${s.key}">
      ${s.label}${state.sort === s.key ? icon('chevronRight') : ''}
    </button>
  `).join('');

  bar.querySelectorAll('[data-sort]').forEach((btn) => {
    btn.addEventListener('click', () => {
      state.sort = btn.dataset.sort;
      load(true);
    });
  });
}

function render() {
  const listEl = bodyEl.querySelector('[data-list]');
  if (!state.rows.length) {
    listEl.innerHTML = emptyState({
      iconName: 'search',
      title: '没有找到',
      desc: state.search ? `没有匹配「${state.search}」的标的` : '数据源暂时为空，稍后下拉刷新',
    });
    return;
  }

  setHeroSub('market', `<span>${state.tab === 'index' ? '全球指数' : state.tab === 'us' ? '美股 ETF' : 'A股 ETF'}</span>
    <span class="dot"></span><span>${state.rows.length} 条</span>`);

  const isIndex = state.tab === 'index';
  listEl.innerHTML = `
    ${!isIndex && state.tab === 'a' && !state.flowReady
      ? `<div class="card card--tight" style="font-size:12px;color:var(--text-2)">资金流数据待开盘后更新，当前按涨跌幅排序更准确。</div>`
      : ''}
    <div class="list">
      ${state.rows.map((r) => isIndex ? indexRow(r) : quoteRow(r)).join('')}
    </div>
    <div class="center dim small" style="padding:12px 0 4px">已经到底了</div>
  `;

  listEl.querySelectorAll('[data-code]').forEach((row) => {
    row.addEventListener('click', () => openSymbolDetail(row.dataset.code, row.dataset.name));
  });
}

function quoteRow(r) {
  const flow = Number(r.main_net_flow_wan || 0);
  const sub = state.tab === 'us'
    ? (r.category || '')
    : `主力 ${flow === 0 ? '--' : yi(flow / 1e4) + '亿'} · 换手 ${has(r.turnover_rate) ? Number(r.turnover_rate).toFixed(2) + '%' : '--'}`;

  return `
    <div class="quote-row" data-code="${esc(r.code)}" data-name="${esc(r.name)}">
      <div class="quote-id">
        <div class="quote-name">${esc(r.name || r.code)}</div>
        <div class="quote-code">${esc(r.code || '')}</div>
        <div class="quote-sub">${esc(sub)}</div>
      </div>
      <div class="quote-num">
        <div class="quote-price num ${cls(r.change_percent)}">${price(r.price)}</div>
        <div class="quote-chg ${cls(r.change_percent)}">${pct(r.change_percent, { sign: true })}</div>
      </div>
      <div class="cell-chevron">${icon('chevronRight')}</div>
    </div>
  `;
}

function indexRow(q) {
  return `
    <div class="quote-row quote-row--links" data-code="${esc(q.code)}" data-name="${esc(q.name)}">
      <div class="quote-id">
        <div class="quote-name">${esc(q.name || q.code)}</div>
        <div class="quote-code">${esc(q.code || '')}</div>
      </div>
      <div class="quote-num">
        <div class="quote-price num ${cls(q.change_percent)}">${price(q.price)}</div>
        <div class="quote-chg ${cls(q.change_percent)}">${pct(q.change_percent, { sign: true })}</div>
      </div>
    </div>
  `;
}
