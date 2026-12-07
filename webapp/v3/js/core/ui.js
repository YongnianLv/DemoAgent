/* ==========================================================================
 * 游龙 Agent v3 · 交互组件
 * toast / sheet / confirm / 空态 / 骨架屏 / 下拉刷新
 * 全部原生实现，不依赖任何库；移动端优先（44px 触控、手势关闭）。
 * ========================================================================== */

import { esc, el, haptic } from './dom.js';
import { icon } from './icons.js';

/* ---------- Toast ---------- */

let _toastTimer = null;

export function toast(message, { type = '', duration = 2000 } = {}) {
  const host = document.getElementById('toastHost');
  if (!host) return;
  host.innerHTML = '';
  const node = el('div', { class: `toast ${type === 'danger' ? 'toast--danger' : ''}` }, esc(message));
  host.appendChild(node);
  clearTimeout(_toastTimer);
  _toastTimer = setTimeout(() => {
    node.style.transition = 'opacity .2s, transform .2s';
    node.style.opacity = '0';
    node.style.transform = 'translateY(6px)';
    setTimeout(() => node.remove(), 220);
  }, duration);
}

/* ---------- 底部弹层 ---------- */

/**
 * 打开一个底部 sheet。
 * @param {object} opts
 * @param {string} opts.title    标题
 * @param {string} opts.html     内容 HTML（调用方负责转义）
 * @param {boolean} opts.dim     是否显示遮罩，默认 true
 * @param {Function} opts.onMount(panel, api) 挂载后回调
 * @returns {{ close: Function, panel: HTMLElement }}
 */
export function sheet({ title = '', html = '', onMount, dismissible = true } = {}) {
  const mask = el('div', { class: 'sheet-mask' });
  const panel = el('div', { class: 'sheet-panel' }, `
    <div class="sheet-grabber"></div>
    ${title ? `<div class="sheet-head"><div class="sheet-title">${esc(title)}</div></div>` : ''}
    <div class="sheet-body">${html}</div>
  `);
  mask.appendChild(panel);
  document.body.appendChild(mask);

  // 触发一次 reflow，保证 transition 生效
  void mask.offsetHeight;
  mask.classList.add('is-open');
  haptic(6);

  let closed = false;
  const close = (result) => {
    if (closed) return;
    closed = true;
    mask.classList.remove('is-open');
    setTimeout(() => mask.remove(), 320);
    api.onClose?.(result);
  };

  const api = { close, panel, onClose: null };

  if (dismissible) {
    mask.addEventListener('click', (e) => { if (e.target === mask) close(); });
  }

  // 下拉关闭：只从顶部 grabber 区域拖动
  let startY = 0, delta = 0, dragging = false;
  const onStart = (e) => {
    const touch = e.touches?.[0];
    if (!touch) return;
    const body = panel.querySelector('.sheet-body');
    // 内容已滚动时不允许拖动关闭，避免和内部滚动打架
    if (body && body.scrollTop > 0) return;
    startY = touch.clientY;
    delta = 0;
    dragging = true;
    panel.classList.add('is-dragging');
  };
  const onMove = (e) => {
    if (!dragging) return;
    const touch = e.touches?.[0];
    if (!touch) return;
    delta = Math.max(0, touch.clientY - startY);
    panel.style.transform = `translate3d(0, ${delta}px, 0)`;
  };
  const onEnd = () => {
    if (!dragging) return;
    dragging = false;
    panel.classList.remove('is-dragging');
    panel.style.transform = '';
    if (delta > 90) close();
  };

  panel.addEventListener('touchstart', onStart, { passive: true });
  panel.addEventListener('touchmove', onMove, { passive: true });
  panel.addEventListener('touchend', onEnd);

  if (onMount) onMount(panel, api);
  return api;
}

/* ---------- 确认框（替代原生 confirm） ---------- */

export function confirmDialog(message, { okText = '确定', cancelText = '取消', danger = false } = {}) {
  return new Promise((resolve) => {
    let settled = false;
    const s = sheet({
      html: `
        <div style="padding:4px 4px 8px;text-align:center">
          <div style="font-size:16px;font-weight:650;line-height:1.5;margin-bottom:18px">${esc(message)}</div>
        </div>
        <div class="col" style="gap:8px">
          <button class="btn ${danger ? 'btn--danger' : 'btn--primary'} btn--block" data-ok>${esc(okText)}</button>
          <button class="btn btn--block" data-cancel>${esc(cancelText)}</button>
        </div>
      `,
      onMount(panel, api) {
        api.onClose = () => { if (!settled) { settled = true; resolve(false); } };
        panel.querySelector('[data-ok]').addEventListener('click', () => {
          settled = true; resolve(true); api.close();
        });
        panel.querySelector('[data-cancel]').addEventListener('click', () => {
          settled = true; resolve(false); api.close();
        });
      },
    });
  });
}

/* ---------- 空态 ---------- */

export function emptyState({ iconName = 'info', title = '暂无数据', desc = '' } = {}) {
  return `
    <div class="empty">
      <div class="empty-icon">${icon(iconName)}</div>
      <div class="empty-title">${esc(title)}</div>
      ${desc ? `<div class="empty-desc">${esc(desc)}</div>` : ''}
    </div>
  `;
}

/* ---------- 骨架屏 ---------- */

export function skeletonRows(count = 5, height = 56) {
  return `<div class="list" style="padding:8px 12px">${
    Array.from({ length: count }, () => `<div class="skeleton" style="height:${height}px;margin-bottom:8px"></div>`).join('')
  }</div>`;
}

export function skeletonCards(count = 2) {
  return Array.from({ length: count }, () => '<div class="skeleton sk-card"></div>').join('');
}

/* ---------- 下拉刷新 ---------- */

/**
 * 给滚动容器挂下拉刷新。只在 scrollTop<=0 且下拉时触发，
 * 阈值 62px；满足阈值松手才刷新，避免误触。
 */
export function attachPullToRefresh(scrollEl, onRefresh) {
  let startY = 0;
  let pulling = false;
  let dist = 0;
  let busy = false;

  const indicator = el('div', { class: 'ptr' }, `
    <div class="ptr-spinner"></div><span>下拉刷新</span>
  `);
  scrollEl.parentElement?.appendChild(indicator);

  const setIndicator = (d) => {
    const p = Math.min(d / 62, 1);
    indicator.style.opacity = String(p);
    indicator.style.transform = `translateY(${Math.min(d * 0.4, 26)}px)`;
    const label = indicator.querySelector('span');
    if (label) label.textContent = d >= 62 ? '松开刷新' : '下拉刷新';
    const spinner = indicator.querySelector('.ptr-spinner');
    if (spinner) spinner.style.transform = `rotate(${d * 2.6}deg)`;
  };

  scrollEl.addEventListener('touchstart', (e) => {
    if (busy || scrollEl.scrollTop > 0) return;
    startY = e.touches[0].clientY;
    pulling = true;
    dist = 0;
  }, { passive: true });

  scrollEl.addEventListener('touchmove', (e) => {
    if (!pulling || busy) return;
    const d = e.touches[0].clientY - startY;
    if (d <= 0) { dist = 0; setIndicator(0); return; }
    if (scrollEl.scrollTop > 0) { pulling = false; setIndicator(0); return; }
    dist = d;
    setIndicator(d);
  }, { passive: true });

  scrollEl.addEventListener('touchend', async () => {
    if (!pulling || busy) return;
    pulling = false;
    if (dist < 62) { setIndicator(0); return; }

    busy = true;
    haptic(12);
    indicator.classList.add('is-spinning');
    indicator.style.opacity = '1';
    const label = indicator.querySelector('span');
    if (label) label.textContent = '刷新中…';

    try {
      await onRefresh();
    } catch (e) {
      toast(e.message || '刷新失败', { type: 'danger' });
    } finally {
      busy = false;
      indicator.classList.remove('is-spinning');
      setIndicator(0);
    }
  });
}

/* ---------- 复制 ---------- */

export async function copyText(text) {
  try {
    await navigator.clipboard.writeText(String(text));
    toast('已复制');
  } catch (e) {
    toast('复制失败', { type: 'danger' });
  }
}
