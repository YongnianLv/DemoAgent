/* ==========================================================================
 * 游龙 Agent v3 · 启动入口
 *
 * 启动顺序：
 *   1. 读 /api/config（版本、是否开启登录、交易时段）
 *   2. 需要登录 → 先登录，登录成功再挂载
 *   3. 注册 5 个 tab → 渲染标签栏 → 进入默认页
 *   4. 注册 Service Worker（离线外壳）
 *
 * 这一层不写业务逻辑：页面在 views/，交互在 core/，Agent 在 agentbridge.js。
 * ========================================================================== */

import { api, AUTH_EVENT, apiBase } from './core/api.js';
import { esc, $ } from './core/dom.js';
import { icon } from './core/icons.js';
import { store, setContext } from './core/store.js';
import { registerTab, renderTabbar, switchTab, currentTab } from './core/router.js';
import { toast } from './core/ui.js';

import * as home from './views/home.js';
import * as market from './views/market.js';
import * as money from './views/money.js';
import * as monitor from './views/monitor.js';
import * as chat from './views/chat.js';

const TABS = [
  { key: 'home', label: '今日', title: '今日', mod: home },
  { key: 'market', label: '行情', title: '行情', mod: market },
  { key: 'money', label: '资金', title: '资金流向', mod: money },
  { key: 'monitor', label: '监控', title: '监控', mod: monitor },
  { key: 'chat', label: 'AI', title: 'AI 助手', mod: chat, immersive: true },
];

let booted = false;

/* ==========================================================================
 * 启动
 * ========================================================================== */

async function boot() {
  try {
    const cfg = await api.get('/api/config', null, { timeout: 12000 });
    store.set({
      config: cfg,
      authEnabled: !!cfg.auth_enabled,
      user: cfg.user || null,
    });
  } catch (e) {
    // 配置接口都取不到 → 网络/服务问题，给出明确提示而不是白屏
    document.getElementById('viewport').innerHTML = `
      <div class="empty" style="height:100%">
        <div class="empty-icon">${icon('info')}</div>
        <div class="empty-title">连不上服务</div>
        <div class="empty-desc">${esc(e.message)}<br>请检查网络或稍后重试</div>
        <button class="btn btn--primary mt-3" onclick="location.reload()">重试</button>
      </div>`;
    return;
  }

  const { authEnabled, user } = store.state;
  if (authEnabled && !user?.username) {
    showLogin();
    return;
  }
  startApp();
}

function startApp() {
  if (booted) return;
  booted = true;

  hideLogin();

  // 注册 tab
  TABS.forEach(({ key, label, title, mod, immersive }) => {
    registerTab(key, {
      label,
      title,
      immersive,
      mount: (body, tab) => mod.mount?.(body, tab),
      onShow: () => mod.onShow?.(),
      onHide: () => mod.onHide?.(),
    });
  });

  renderTabbar(TABS.map(({ key, label }) => ({ key, label })));

  // 初始页：hash 优先（支持 PWA 快捷方式 / 深链）
  const hash = (location.hash || '').replace(/^#\/?/, '').split('?')[0];
  const initial = TABS.some((t) => t.key === hash) ? hash : 'home';
  switchTab(initial, { silent: true });

  // tab 切换时同步 hash（replace，不堆历史）
  store.on('change', ({ keys }) => {
    if (keys.includes('tab')) {
      const t = currentTab();
      if (t) {
        try { history.replaceState(null, '', '#/' + t); } catch (e) {}
      }
    }
  });

  registerSW();
  setupViewport();
}

/* ==========================================================================
 * 登录
 * ========================================================================== */

function showLogin() {
  const page = document.getElementById('loginPage');
  if (!page) return;
  page.classList.remove('hidden');
  setTimeout(() => document.getElementById('loginUser')?.focus(), 120);
  document.getElementById('tabbar')?.classList.add('hidden');
}

function hideLogin() {
  document.getElementById('loginPage')?.classList.add('hidden');
  document.getElementById('tabbar')?.classList.remove('hidden');
}

async function doLogin(e) {
  e?.preventDefault();
  const username = document.getElementById('loginUser').value.trim();
  const password = document.getElementById('loginPass').value;
  const err = document.getElementById('loginErr');
  const btn = document.getElementById('loginBtn');

  if (!username || !password) {
    err.textContent = '请输入用户名和密码';
    return;
  }

  btn.disabled = true;
  btn.textContent = '登录中…';
  err.textContent = '';

  try {
    const res = await fetch(apiBase() + '/api/auth/login', {
      method: 'POST',
      credentials: 'include',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username, password }),
    });
    const json = await res.json();
    if (!json.success) {
      err.textContent = json.msg || '登录失败';
      return;
    }
    store.set({ user: json.user });
    startApp();
    switchTab('home', { silent: true });
    toast('欢迎回来，' + (json.user?.username || ''));
  } catch (e2) {
    err.textContent = '网络异常：' + e2.message;
  } finally {
    btn.disabled = false;
    btn.textContent = '登录';
  }
}

/* ==========================================================================
 * 全局事件
 * ========================================================================== */

// 会话过期 → 回登录页
window.addEventListener(AUTH_EVENT, () => {
  store.set({ user: null });
  showLogin();
  document.getElementById('loginErr').textContent = '登录已过期，请重新登录';
});

// iOS 键盘：输入框获得焦点时把内容区滚到底，避免被键盘盖住
function setupViewport() {
  const vv = window.visualViewport;
  if (!vv) return;
  const onResize = () => {
    const shrink = window.innerHeight - vv.height;
    document.body.classList.toggle('kb-open', shrink > 140);
  };
  vv.addEventListener('resize', onResize);
  vv.addEventListener('scroll', onResize);
}

// PWA 被系统回收后再唤起：发个心跳让 Service Worker 保持活跃
document.addEventListener('visibilitychange', () => {
  if (document.visibilityState === 'visible' && navigator.serviceWorker?.controller) {
    navigator.serviceWorker.controller.postMessage({ type: 'yl-wake' });
  }
});

/* ==========================================================================
 * Service Worker
 * ========================================================================== */

async function registerSW() {
  if (!('serviceWorker' in navigator)) return;
  try {
    // 先清掉作用域覆盖不到当前页面的旧注册（历史遗留 / 作用域）
    const regs = await navigator.serviceWorker.getRegistrations();
    await Promise.all(regs.map((r) => {
      const scope = new URL(r.scope).pathname;
      return scope === '/' ? null : r.unregister();
    }));

    await navigator.serviceWorker.register('/sw.js', { scope: '/' });
  } catch (e) {
    console.warn('[sw] 注册失败', e);
  }
}

/* ==========================================================================
 * 绑定并启动
 * ========================================================================== */
document.getElementById('loginForm')?.addEventListener('submit', doLogin);

boot();
