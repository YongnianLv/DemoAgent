/* ==========================================================================
 * 游龙 Agent v3 · 监控
 * 两段：监控池（谁在盯）/ 信号（谁触发了）。
 * 扫描是这一页的核心动作 —— 做成右下角 FAB，单手可及。
 * ========================================================================== */

import { api, invalidate } from '../core/api.js';
import { esc } from '../core/dom.js';
import { icon } from '../core/icons.js';
import { pct, price, cls, has, dateTime, sigName, srcName } from '../core/format.js';
import { setHeroSub, setNavbarActions, switchTab } from '../core/router.js';
import { skeletonRows, emptyState, attachPullToRefresh, toast, confirmDialog } from '../core/ui.js';
import { openSymbolDetail } from './detail.js';
import { store } from '../core/store.js';

const state = {
  tab: 'pool',
  pool: null,
  signals: [],
  loading: false,
  scanning: false,
};

let bodyEl = null;
let mounted = false;

export async function mount(body) {
  bodyEl = body;
  setNavbarActions('monitor', `
    <button class="icon-btn" data-refresh aria-label="刷新">${icon('refresh')}</button>
  `);
  body.querySelector('[data-refresh]')?.addEventListener('click', () => load(true));

  body.innerHTML = `
    <div class="seg mb-3" data-seg style="margin-bottom:12px">
      <button class="seg-item is-active" data-tab="pool">监控池</button>
      <button class="seg-item" data-tab="sig">信号</button>
    </div>
    <div data-list>${skeletonRows(6)}</div>
    <button class="fab" data-scan>${icon('scan')} 扫描</button>
  `;

  body.querySelector('[data-seg]').addEventListener('click', (e) => {
    const btn = e.target.closest('[data-tab]');
    if (!btn || btn.dataset.tab === state.tab) return;
    state.tab = btn.dataset.tab;
    body.querySelectorAll('[data-tab]').forEach((b) => b.classList.toggle('is-active', b.dataset.tab === state.tab));
    render();
  });

  body.querySelector('[data-scan]').addEventListener('click', scan);

  const scroll = body.closest('.scroll');
  if (scroll) attachPullToRefresh(scroll, () => load(true));

  mounted = true;
  await load();
}

export async function onShow() {
  if (mounted) load();
}

async function load(force = false) {
  if (!bodyEl) return;
  state.loading = true;
  try {
    const [pool, sig] = await Promise.allSettled([
      api.get('/api/watchlist', force ? { refresh: 'true' } : null, { timeout: 30000 }),
      api.get('/api/signals', { limit: 40 }),
    ]);
    if (pool.status === 'fulfilled') state.pool = pool.value?.data || pool.value;
    if (sig.status === 'fulfilled') state.signals = sig.value?.data || [];
    render();
  } catch (e) {
    bodyEl.querySelector('[data-list]').innerHTML = emptyState({ iconName: 'info', title: '加载失败', desc: e.message });
  } finally {
    state.loading = false;
  }
}

function render() {
  const host = bodyEl.querySelector('[data-list]');
  const poolStocks = state.pool?.stocks || [];

  setHeroSub('monitor', `
    <span>池 ${poolStocks.length} 只</span>
    <span class="dot"></span>
    <span>信号 ${state.signals.length} 条</span>
  `);

  if (state.tab === 'pool') {
    if (!poolStocks.length) {
      host.innerHTML = emptyState({
        iconName: 'monitor',
        title: '监控池是空的',
        desc: '点右下角扫描，或对 AI 说「把 510300 加入监控」',
      });
      return;
    }
    host.innerHTML = `
      <div class="list">
        ${poolStocks.map((s) => {
          const score = Math.max(0, Math.min(100, Number(s.score || 0)));
          const sources = (s.sources || []).map(srcName);
          return `
            <div class="pool-row" data-code="${esc(s.code)}" data-name="${esc(s.name || '')}">
              <div class="pool-score ${score >= 6 ? 'is-hot' : ''}">${score}</div>
              <div class="cell-main">
                <div class="quote-name">${esc(s.name || s.code)}</div>
                <div class="quote-code">${esc(s.code)}${s.asset === 'etf' ? ' · ETF' : ''}</div>
              </div>
              <div class="pool-tags">
                ${sources.map((x) => `<span class="badge">${esc(x)}</span>`).join('')}
              </div>
              <div class="cell-chevron">${icon('chevronRight')}</div>
            </div>`;
        }).join('')}
      </div>
      <div class="center dim small" style="padding:10px 0 4px">
        共 ${poolStocks.length} 只 · 更新于 ${esc(state.pool?.updated_at || '--')}
      </div>
    `;
  } else {
    if (!state.signals.length) {
      host.innerHTML = emptyState({
        iconName: 'zap',
        title: '还没有信号',
        desc: '扫描一次监控池，或等盘中自动扫描触发',
      });
      return;
    }
    host.innerHTML = `
      <div class="list">
        ${state.signals.map((s) => `
          <div class="sig-row" data-code="${esc(s.code)}" data-name="${esc(s.name || '')}">
            <div class="sig-time">${esc(dateTime(s.created_at).slice(5))}</div>
            <div class="grow">
              <div class="row" style="gap:6px">
                <span class="quote-name">${esc(s.name || s.code)}</span>
                <span class="badge badge--up">${esc(sigName(s.signal_type))}</span>
              </div>
              <div class="quote-code">${esc(s.code)}${has(s.price) ? ' · ' + price(s.price) : ''}</div>
              ${s.note ? `<div class="small muted mt-1">${esc(s.note)}</div>` : ''}
            </div>
            <div class="cell-chevron">${icon('chevronRight')}</div>
          </div>
        `).join('')}
      </div>
    `;
  }

  host.querySelectorAll('[data-code]').forEach((row) => {
    row.addEventListener('click', () => openSymbolDetail(row.dataset.code, row.dataset.name));
  });
}

async function scan() {
  if (state.scanning) return;
  state.scanning = true;
  const btn = bodyEl.querySelector('[data-scan]');
  btn.disabled = true;
  btn.innerHTML = `<span class="ptr-spinner" style="width:14px;height:14px;border-width:2px"></span> 扫描中`;

  try {
    const res = await api.post('/api/scan', {}, { timeout: 90000 });
    const n = res.count ?? (res.data || []).length ?? 0;
    toast(n > 0 ? `扫描完成，触发 ${n} 条信号` : '扫描完成，本轮没有信号');
    invalidate('home:signals');
    await load();
    if (n > 0) {
      state.tab = 'sig';
      bodyEl.querySelectorAll('[data-tab]').forEach((b) => b.classList.toggle('is-active', b.dataset.tab === 'sig'));
      render();
    }
  } catch (e) {
    toast(e.message || '扫描失败', { type: 'danger' });
  } finally {
    state.scanning = false;
    btn.disabled = false;
    btn.innerHTML = `${icon('scan')} 扫描`;
  }
}
