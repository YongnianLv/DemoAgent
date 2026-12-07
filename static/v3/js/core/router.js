/* ==========================================================================
 * 游龙 Agent v3 · 路由
 * 两种导航：
 *   1) Tab（5 个主页面）—— 切换时保留各自滚动位置与已渲染内容；
 *   2) Page（二级页）—— 从右滑入，支持边缘右滑返回 / 系统返回键。
 *
 * 设计约束：Tab 不重建 DOM。每个 tab 模块只 mount 一次，之后靠 onShow 增量刷新，
 * 这是移动端「切回来还在原位」的原生手感来源。
 * ========================================================================== */

import { $, el, haptic } from './dom.js';
import { store, setContext } from './store.js';
import { icon } from './icons.js';

const _tabs = new Map();          // key -> { conf, node, scrollEl, bodyEl, inited }
const _stack = [];                // 二级页栈
let _current = null;

/* ==========================================================================
 * Tab 注册与切换
 * ========================================================================== */

/**
 * @param {string} key
 * @param {object} conf { label, icon, title, immersive, mount(bodyEl, ctx), onShow(), onHide() }
 */
export function registerTab(key, conf) {
  _tabs.set(key, { conf, node: null, scrollEl: null, bodyEl: null, inited: false });
}

function buildTab(key) {
  const t = _tabs.get(key);
  if (!t) return null;

  const node = el('section', {
    class: 'tabview' + (t.conf.immersive ? ' tabview--immersive' : ''),
    dataset: { tab: key },
  }, `
    <header class="navbar">
      <div class="navbar-title">${t.conf.label}</div>
      <div class="navbar-spacer"></div>
      <div class="navbar-actions"></div>
    </header>
    <div class="scroll" data-scroll>
      <div class="hero">
        <h1 class="hero-title">${t.conf.title || t.conf.label}</h1>
        <div class="hero-sub" data-hero-sub></div>
      </div>
      <div data-body></div>
    </div>
  `);

  t.node = node;
  t.scrollEl = node.querySelector('[data-scroll]');
  t.bodyEl = node.querySelector('[data-body]');

  // 滚动时：导航栏出小标题 + 阴影边界
  const navbar = node.querySelector('.navbar');
  let ticking = false;
  t.scrollEl.addEventListener('scroll', () => {
    if (ticking) return;
    ticking = true;
    requestAnimationFrame(() => {
      navbar.classList.toggle('is-scrolled', t.scrollEl.scrollTop > 28);
      ticking = false;
    });
  }, { passive: true });

  $('#viewport').appendChild(node);
  return t;
}

/** 供页面模块更新大标题下的副标题（如「交易日 10-23 周五」） */
export function setHeroSub(key, html) {
  const t = _tabs.get(key);
  const node = t?.node?.querySelector('[data-hero-sub]');
  if (node) node.innerHTML = html;
}

/** 供页面模块往导航栏右侧塞按钮 */
export function setNavbarActions(key, html) {
  const t = _tabs.get(key);
  const node = t?.node?.querySelector('.navbar-actions');
  if (node) node.innerHTML = html;
}

export async function switchTab(key, { silent = false } = {}) {
  if (!_tabs.has(key)) return;
  if (_current === key && !silent) return;

  // 离开当前 tab
  if (_current) {
    const prev = _tabs.get(_current);
    prev?.node?.classList.remove('is-active');
    try { prev?.conf.onHide?.(); } catch (e) { console.error(e); }
  }

  let t = _tabs.get(key);
  if (!t.node) t = buildTab(key);
  if (!t) return;

  t.node.classList.add('is-active');
  _current = key;
  store.set({ tab: key });
  setContext(key, '');
  try { document.querySelector(`.tabbar-item[data-tab="${key}"]`)?.classList.add('is-active'); } catch (e) {}
  document.querySelectorAll('.tabbar-item').forEach((b) => {
    b.classList.toggle('is-active', b.dataset.tab === key);
  });

  if (!t.inited) {
    t.inited = true;
    try { await t.conf.mount?.(t.bodyEl, t); } catch (e) {
      console.error('[tab mount]', key, e);
      t.bodyEl.innerHTML = `<div class="empty"><div class="empty-title">页面加载失败</div><div class="empty-desc">${e.message}</div></div>`;
    }
  } else {
    try { t.conf.onShow?.(); } catch (e) { console.error(e); }
  }

  if (!silent) haptic(5);
}

export function currentTab() {
  return _current;
}

/* ==========================================================================
 * 二级页（push / pop）
 * ========================================================================== */

/**
 * 打开一个二级页。
 * @param {object} opts
 * @param {string} opts.name    唯一标识（可用于埋点/复用判断）
 * @param {string} opts.title   导航标题
 * @param {Function} opts.render(container, params) 渲染内容
 * @param {object} opts.params  传给 render 的参数
 * @param {string} opts.right   右上角按钮 HTML（可选）
 */
export function openPage({ name, title, render, params = {}, right = '' }) {
  const page = el('section', { class: 'sheetpage', dataset: { page: name } }, `
    <header class="subnav">
      <button class="subnav-btn" data-back>${icon('chevronLeft')}<span>返回</span></button>
      <div class="subnav-title">${title}</div>
      <div class="subnav-right" style="min-width:44px;text-align:right">${right}</div>
    </header>
    <div class="scroll" data-page-body style="padding-bottom:calc(20px + var(--safe-bottom))"></div>
  `);

  const body = page.querySelector('[data-page-body]');
  $('#pagestack').appendChild(page);

  const entry = { name, title, node: page, params };
  _stack.push(entry);

  // 先渲染，再动画进入（避免看到空白页滑入）
  Promise.resolve()
    .then(() => render?.(body, params, entry))
    .catch((e) => {
      console.error('[page render]', e);
      body.innerHTML = `<div class="empty"><div class="empty-title">加载失败</div><div class="empty-desc">${e.message}</div></div>`;
    })
    .finally(() => {
      requestAnimationFrame(() => page.classList.add('is-active'));
    });

  page.querySelector('[data-back]').addEventListener('click', () => back());
  bindEdgeSwipe(page);

  try { history.pushState({ ylPage: name }, ''); } catch (e) {}
  haptic(5);
  return entry;
}

export function back() {
  const top = _stack.pop();
  if (!top) return;
  top.node.classList.remove('is-active');
  setTimeout(() => top.node.remove(), 420);
  try { history.back(); } catch (e) {}
}

/** 系统返回键 / 浏览器后退 */
window.addEventListener('popstate', () => {
  const top = _stack.pop();
  if (!top) return;
  top.node.classList.remove('is-active');
  setTimeout(() => top.node.remove(), 420);
});

/** 边缘右滑返回（从屏幕左侧 22px 内起手） */
function bindEdgeSwipe(page) {
  let startX = 0, startY = 0, dx = 0, active = false, locked = false;

  page.addEventListener('touchstart', (e) => {
    const t = e.touches[0];
    if (!t || t.clientX > 22) return;
    startX = t.clientX;
    startY = t.clientY;
    dx = 0;
    active = true;
    locked = false;
  }, { passive: true });

  page.addEventListener('touchmove', (e) => {
    if (!active) return;
    const t = e.touches[0];
    if (!t) return;
    dx = t.clientX - startX;
    const dy = Math.abs(t.clientY - startY);

    if (!locked) {
      if (Math.abs(dx) < 6) return;
      // 竖向意图更强 → 放弃手势，交给页面滚动
      if (dy > Math.abs(dx) * 1.2) { active = false; return; }
      locked = true;
      page.classList.add('is-dragging');
    }
    if (dx <= 0) return;
    page.style.transform = `translate3d(${dx}px, 0, 0)`;
  }, { passive: true });

  page.addEventListener('touchend', () => {
    if (!active) return;
    active = false;
    if (!locked) return;
    page.classList.remove('is-dragging');
    page.style.transform = '';
    if (dx > window.innerWidth * 0.32) {
      haptic(8);
      back();
    }
  });
}

/* ==========================================================================
 * 标签栏
 * ========================================================================== */

const TAB_ICONS = {
  home: 'home', market: 'market', money: 'money', monitor: 'monitor', chat: 'sparkles',
};

export function renderTabbar(items) {
  const bar = $('#tabbar');
  if (!bar) return;
  bar.innerHTML = items.map(({ key, label }) => `
    <button class="tabbar-item" data-tab="${key}" aria-label="${label}">
      ${key === 'chat'
        ? `<span class="tabbar-icon-wrap">${icon(TAB_ICONS[key] || 'home')}</span>`
        : icon(TAB_ICONS[key] || 'home')}
      <span>${label}</span>
    </button>
  `).join('');

  bar.addEventListener('click', (e) => {
    const btn = e.target.closest('.tabbar-item');
    if (!btn) return;
    switchTab(btn.dataset.tab);
  });
}
