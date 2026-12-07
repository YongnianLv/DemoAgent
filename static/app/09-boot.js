/* ==========================================================================
 * 游龙 Agent · 前端模块 09 · 初始化与状态同步（底部标签栏 / 底部面板 / 软键盘）
 * 由 static/index.html 的内联脚本按域拆分而来；加载顺序敏感，请勿调整顺序。
 * ========================================================================== */
/* 启动路由：必须放在**最后加载**的模块里。
 * 它调用的 loadOverview/loadEtf/loadDatacenter/loadMonitor/resizeCharts 等分散在
 * 03..08 各模块 —— 单文件时靠函数提升跨段可见，拆成多个 <script> 后提升只在
 * 文件内生效；而复用 setTimeout(0) 也不够：`<script src>` 下载期间事件循环是活的，
 * 定时器可能在后续模块尚未执行时就触发（实测报 loadOverview is not defined）。
 */
/* ---------- 启动：解析 hash，兼容旧 ?page= 深链 ---------- */
(function initRouter() {
  function boot() {
    let page = _pageFromHash();
    if (!page) {
      // 兼容 PWA 快捷方式 /?page=xxx
      try {
        const qp = new URLSearchParams(location.search).get("page");
        if (qp && PAGES.includes(qp)) page = qp;
      } catch (e) {}
    }
    page = page || "overview";
    // 用 replaceState 落地初始记录，避免多出一条空白历史
    try { history.replaceState({ ytPage: page }, "", "#/" + page); } catch (e) {}
    _suppressRoute = true;
    _activatePage(page, { force: true });
    _suppressRoute = false;
  }
  // 延后到脚本执行完毕：onMonitorPage 等变量在脚本后段才声明，
  // 立即执行会命中 let 的暂时性死区（TDZ）而报 ReferenceError。
  setTimeout(boot, 0);
})();

/* ---------- 初始化 ---------- */
async function initApp() {
  try {
    const cfg = await api("/api/config");
    $("llmBadge").textContent = cfg.llm_enabled ? "⚡ AI 模型已连接" : "规则模式（未配置 Key）";
    $("llmBadge").style.color = cfg.llm_enabled ? "var(--down)" : "var(--gold)";
    $("footInfo").textContent = "服务正常 · v" + cfg.version;
    if (!cfg.llm_enabled) $("llmBadge").title = "在 .env 中配置 ARK_API_KEY 可启用大模型增强";
  } catch (e) {
    $("footInfo").textContent = "后端未连接";
  }
  loadOverview();
  checkNewSignals();
  if ($("chatList").children.length === 0) {
    addMsg("ai", "你好，我是游龙 Agent 👋\n我可以：\n· 查全球大盘（A股 / 港股 / 美股 / 韩股）\n· 查 ETF 行情 / 个股报价 / 主力资金\n· 读财经快讯、生成 AI 简报\n· 管理监控池（股票 + ETF）、扫描 K 线与放量信号\n直接在下方输入问题即可，比如「恒生科技现在怎么样？」");
  }
}
/* 启动时静默比对当日信号数与上次已读数，有未读则顶部提示。
   用于补齐 iOS 上系统桌面通知不可用的场景（应用内降级提醒，桌面端同样受益）。 */
async function checkNewSignals() {
  try {
    const seen = +(localStorage.getItem("yt_seen_sig") || 0);
    const d = new Date();
    const today = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
    const sg = await api(`/api/signals?limit=100&date=${today}`);
    const cnt = (sg.data || []).length;
    if (cnt > seen) showToast(`🔔 今日有 ${cnt - seen} 条新监控信号，进入「监控信号」查看`);
  } catch (e) { /* 静默失败，不影响主流程 */ }
}
// 先检查认证，通过后再加载应用
checkAuth().then(ok => { if (ok) initApp(); });

/* PWA：注册 Service Worker（支持安装到桌面/手机，仅 HTTPS 或 localhost 生效） */

/* ==================== yl-app-化：底部标签栏 + 交互下沉 ==================== */
const TAB_LS_KEY = "yl_tabbar_v1";
const TAB_MIN = 3, TAB_MAX = 5;
const TAB_DEFAULT = ["overview", "etf", "datacenter", "fundflow", "monitor"];
const TAB_MODULES = [
  { key: "overview",   label: "市场概览",     short: "概览", icon: "grid"  },
  { key: "etf",        label: "ETF 行情",     short: "ETF",  icon: "trend" },
  { key: "datacenter", label: "数据中心",     short: "数据", icon: "stack" },
  { key: "fundflow",   label: "资金流向",     short: "资金", icon: "bars"  },
  { key: "monitor",    label: "监控信号",     short: "监控", icon: "radar" },
  { key: "ai",         label: "AI 投研助手",  short: "AI",   icon: "chat"  },
  { key: "usetf",      label: "美股 ETF",     short: "美股", icon: "globe" },
  { key: "backtest",   label: "策略回测·统计", short: "回测", icon: "chart" },
  { key: "news",       label: "财经简报",     short: "资讯", icon: "news"  },
  { key: "settings",   label: "设置",         short: "设置", icon: "gear"  }
];
const TAB_ICONS = {
  grid:  '<path d="M4 4h6.5v6.5H4z"/><path d="M13.5 4H20v6.5h-6.5z"/><path d="M4 13.5h6.5V20H4z"/><path d="M13.5 13.5H20V20h-6.5z"/>',
  trend: '<path d="M3.5 16.5l5-5.5 3.5 3L20 6"/><path d="M15.5 6H20v4.5"/>',
  stack: '<path d="M12 3.5l8 4-8 4-8-4z"/><path d="M4 12.5l8 4 8-4"/><path d="M4 16.5l8 4 8-4"/>',
  bars:  '<path d="M5.5 20V11"/><path d="M10.5 20V5"/><path d="M15.5 20V13.5"/><path d="M20.5 20V8"/>',
  radar: '<circle cx="12" cy="12" r="8.5"/><circle cx="12" cy="12" r="3.5"/><path d="M12 12l5.5-4.5"/>',
  chat:  '<path d="M4 5.5h16v10H9l-5 4z"/>',
  globe: '<circle cx="12" cy="12" r="8.5"/><path d="M3.5 12h17"/><path d="M12 3.5c2.6 2.8 2.6 14.2 0 17"/>',
  chart: '<path d="M4 4v16h16"/><path d="M7.5 16l3.5-4.5 3 2.5 4-6"/>',
  news:  '<path d="M5.5 4.5h10l3 3v12h-13z"/><path d="M8.5 9.5h7"/><path d="M8.5 13h7"/><path d="M8.5 16.5h4"/>',
  gear:  '<path d="M4 8h8"/><path d="M16 8h4"/><path d="M4 16h4"/><path d="M12 16h8"/><circle cx="14" cy="8" r="2.2"/><circle cx="10" cy="16" r="2.2"/>',
  // 侧边栏专用：线性「旗帜」表示美股（替代 🇺🇸 emoji，跨平台渲染一致）
  flag:  '<path d="M6 21V4"/><path d="M6 5h11l-2.2 3.2L17 11.4H6"/>'
};

function _navItemOf(page) { return document.querySelector('.nav-item[data-page="' + page + '"]'); }

/* 侧边栏图标注入：与底部标签栏共用 TAB_ICONS，单一来源避免两处不同步。
   usetf 用 flag 图标（替换原来的 🇺🇸 emoji）。 */
(function injectNavIcons() {
  const map = {};
  TAB_MODULES.forEach(m => { map[m.key] = m.icon; });
  map.usetf = "flag";
  document.querySelectorAll(".nav-item").forEach(item => {
    const span = item.querySelector(".icon");
    if (!span) return;
    const key = map[item.dataset.page] || "grid";
    span.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" ' +
      'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + (TAB_ICONS[key] || TAB_ICONS.grid) + '</svg>';
  });
})();
function _moduleAvailable(key) {
  const el = _navItemOf(key);
  return !!el && el.style.display !== "none";
}
function _availableModules() { return TAB_MODULES.filter(m => _moduleAvailable(m.key)); }

function getTabKeys() {
  let keys = null;
  try { keys = JSON.parse(localStorage.getItem(TAB_LS_KEY) || "null"); } catch (e) {}
  const avail = _availableModules().map(m => m.key);
  if (!Array.isArray(keys)) keys = TAB_DEFAULT.slice();
  keys = keys.filter(k => avail.indexOf(k) >= 0);
  if (keys.length < TAB_MIN) {
    // 按默认顺序优先补齐，再按全量顺序兜底
    const pool = TAB_DEFAULT.filter(k => avail.indexOf(k) >= 0).concat(avail);
    for (let i = 0; i < pool.length && keys.length < TAB_MIN; i++) {
      if (keys.indexOf(pool[i]) < 0) keys.push(pool[i]);
    }
  }
  if (keys.length > TAB_MAX) keys = keys.slice(0, TAB_MAX);
  return keys;
}
function setTabKeys(keys) {
  try { localStorage.setItem(TAB_LS_KEY, JSON.stringify(keys)); } catch (e) {}
  renderTabbar();
}
function renderTabbar() {
  const bar = $("tabbar");
  if (!bar) return;
  bar.innerHTML = getTabKeys().map(k => {
    const m = TAB_MODULES.filter(x => x.key === k)[0] || { key: k, label: k, short: k, icon: "grid" };
    return '<button class="tabbar-item" data-page="' + m.key + '" aria-label="' + m.label + '">' +
      '<svg class="tb-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" ' +
      'stroke-linecap="round" stroke-linejoin="round">' + (TAB_ICONS[m.icon] || TAB_ICONS.grid) + '</svg>' +
      '<span class="tb-label">' + m.short + '</span><i class="tb-dot"></i></button>';
  }).join("");
  bar.querySelectorAll(".tabbar-item").forEach(btn => {
    btn.addEventListener("click", () => {
      const item = _navItemOf(btn.dataset.page);
      if (item) item.click();   // 复用既有页面切换 / 取数 / 重绘逻辑
    });
  });
  syncTabbar();
}
function syncTabbar() {
  const bar = $("tabbar");
  if (!bar) return;
  const act = document.querySelector(".nav-item.active");
  const page = act && act.dataset ? act.dataset.page : null;
  bar.querySelectorAll(".tabbar-item").forEach(b => b.classList.toggle("active", b.dataset.page === page));
  const dot = bar.querySelector('.tabbar-item[data-page="monitor"] .tb-dot');
  const src = $("monitorDot");
  if (dot && src) dot.classList.toggle("show", src.classList.contains("show"));
}

/* ---------- 通用底部面板 ---------- */
let _sheetReturnFocus = null;   // 打开面板前聚焦的元素，关闭后归还
function _openSheet(mask, onClosed) {
  document.body.appendChild(mask);
  // 无障碍：贴 dialog 语义 + 记录/归还焦点（键盘与读屏用户）
  mask.setAttribute("role", "dialog");
  mask.setAttribute("aria-modal", "true");
  _sheetReturnFocus = document.activeElement;
  requestAnimationFrame(() => mask.classList.add("show"));
  setTimeout(() => {
    try {
      const f = mask.querySelector(_FOCUSABLE);
      if (f) f.focus();
    } catch (e) {}
  }, 60);
  const close = (val) => {
    if (mask._closing) return;
    mask._closing = true;
    mask.classList.remove("show");
    // 出栈：浮层已销毁，历史记录由调用方（UI 关闭路径）负责 pop
    if (mask._overlayId) { _unregisterOverlay(mask._overlayId); mask._overlayId = 0; }
    setTimeout(() => {
      mask.remove();
      try {
        if (_sheetReturnFocus && document.contains(_sheetReturnFocus)) _sheetReturnFocus.focus();
      } catch (e) {}
      _sheetReturnFocus = null;
      if (onClosed) onClosed(val);
    }, 220);
  };
  mask._close = close;
  // UI 主动关闭的统一包装：先 pop 掉压入的历史记录，再关面板
  mask._closeByUI = (val) => {
    const id = mask._overlayId;
    if (id) {
      mask._overlayId = 0;
      _unregisterOverlay(id);
      _consumeOwnOverlayRecord();
    }
    close(val);
  };
  mask.addEventListener("click", (e) => { if (e.target === mask) mask._closeByUI(null); });
  // 压栈：返回键先关面板。关闭回调直接调 close（记录已被 popstate 消费）
  mask._overlayId = _pushOverlay(() => close(null));
  return close;
}
function _sheetSkeleton(title, bodyHTML) {
  const mask = document.createElement("div");
  mask.className = "sheet-mask";
  mask.setAttribute("role", "dialog");
  mask.setAttribute("aria-modal", "true");
  if (title) mask.setAttribute("aria-label", title);
  mask.innerHTML = '<div class="sheet"><div class="sheet-grip"></div>' +
    (title ? '<div class="sheet-title">' + title + '</div>' : "") + bodyHTML + '</div>';
  return mask;
}

/* 替代阻塞式 confirm() 的底部动作面板（返回 Promise<boolean>） */
function uiConfirm(message, opts) {
  opts = opts || {};
  return new Promise((resolve) => {
    const mask = _sheetSkeleton("",
      '<div class="sheet-msg">' + String(message) + '</div>' +
      '<div class="sheet-actions">' +
      '<button class="sheet-btn" data-act="cancel">' + (opts.cancelText || "取消") + '</button>' +
      '<button class="sheet-btn ' + (opts.danger ? "danger" : "primary") + '" data-act="ok">' +
      (opts.okText || "确定") + '</button></div>');
    let settled = false;
    _openSheet(mask, (val) => { if (!settled) { settled = true; resolve(val === true); } });
    mask.querySelector('[data-act="cancel"]').addEventListener("click", () => mask._closeByUI(false));
    mask.querySelector('[data-act="ok"]').addEventListener("click", () => mask._closeByUI(true));
  });
}

/* alert() 全量重定向到 Toast：一处改动覆盖全部 19 个调用点 */
window.alert = function (msg) {
  try { showToast(String(msg == null ? "" : msg)); } catch (e) {}
};

/* ---------- 底部标签配置面板 ---------- */
function openTabConfig() {
  const mods = _availableModules();
  let keys = getTabKeys();
  const mask = _sheetSkeleton("底部标签（3–5 个）",
    '<div class="sheet-list">' + mods.map(m =>
      '<label class="sheet-row" data-key="' + m.key + '">' +
      '<input type="checkbox"' + (keys.indexOf(m.key) >= 0 ? " checked" : "") + '>' +
      '<span class="sheet-row-label">' + m.label + '</span>' +
      (keys.indexOf(m.key) >= 0 ? '<span class="sheet-row-tag">已固定</span>' : "") +
      '</label>').join("") + '</div>' +
    '<div class="sheet-hint" id="tabCfgHint"></div>' +
    '<div class="sheet-actions">' +
    '<button class="sheet-btn" data-act="reset">恢复默认</button>' +
    '<button class="sheet-btn primary" data-act="ok">完成</button></div>');

  mask.querySelectorAll(".sheet-row").forEach(row => {
    const cb = row.querySelector("input");
    cb.addEventListener("change", () => {
      const k = row.dataset.key;
      let next = getTabKeys().slice();
      if (cb.checked) {
        if (next.length >= TAB_MAX) { cb.checked = false; return hint("最多固定 " + TAB_MAX + " 个，请先取消一个", true); }
        if (next.indexOf(k) < 0) next.push(k);
      } else {
        if (next.length <= TAB_MIN) { cb.checked = true; return hint("至少保留 " + TAB_MIN + " 个", true); }
        next = next.filter(x => x !== k);
      }
      setTabKeys(next);
      syncConfigRows(mask);
    });
  });
  function hint(text, warn) {
    const el = mask.querySelector("#tabCfgHint");
    if (el) { el.textContent = text; el.classList.toggle("warn", !!warn); }
  }
  function syncConfigRows(root) {
    const cur = getTabKeys();
    root.querySelectorAll(".sheet-row").forEach(row => {
      const on = cur.indexOf(row.dataset.key) >= 0;
      const cb = row.querySelector("input");
      if (cb) cb.checked = on;
      const tag = row.querySelector(".sheet-row-tag");
      if (on && !tag) {
        const s = document.createElement("span");
        s.className = "sheet-row-tag"; s.textContent = "已固定";
        row.appendChild(s);
      } else if (!on && tag) { tag.remove(); }
    });
    hint("已固定 " + cur.length + " / 最多 " + TAB_MAX + " 个", false);
  }
  syncConfigRows(mask);
  _openSheet(mask, null);
  mask.querySelector('[data-act="ok"]').addEventListener("click", () => mask._closeByUI(true));
  mask.querySelector('[data-act="reset"]').addEventListener("click", () => {
    setTabKeys(TAB_DEFAULT.slice());
    syncConfigRows(mask);
  });
}

/* ---------- 软键盘弹出时隐藏底栏（原生行为） ---------- */
(function () {
  const vv = window.visualViewport;
  if (!vv) return;
  function upd() {
    const ae = document.activeElement;
    const editing = !!ae && (ae.tagName === "INPUT" || ae.tagName === "TEXTAREA" || ae.isContentEditable);
    const shrunk = (window.innerHeight - vv.height) > 140;
    document.body.classList.toggle("kb-open", editing && shrunk);
  }
  vv.addEventListener("resize", upd);
  vv.addEventListener("scroll", upd);
  upd();
})();

/* ---------- 初始化与状态同步 ---------- */
(function initTabbar() {
  renderTabbar();
  const cfgBtn = $("tabCfgBtn");
  if (cfgBtn) cfgBtn.addEventListener("click", () => { closeMobileMenu(); openTabConfig(); });

  const nav = $("nav");
  if (nav) {
    new MutationObserver((muts) => {
      let needRender = false;
      for (const m of muts) {
        if (m.type === "attributes" && m.target.classList && m.target.classList.contains("nav-item")) continue;
        needRender = true;
      }
      if (needRender) renderTabbar(); else syncTabbar();
    }).observe(nav, { childList: true, subtree: true, attributes: true, attributeFilter: ["class", "style"] });
  }
  const md = $("monitorDot");
  if (md) new MutationObserver(syncTabbar).observe(md, { attributes: true, attributeFilter: ["class"] });

  const lp = $("loginPage");
  if (lp) {
    const upd = () => document.body.classList.toggle("tabbar-hidden", getComputedStyle(lp).display !== "none");
    new MutationObserver(upd).observe(lp, { attributes: true, attributeFilter: ["class", "style"] });
    upd();
  }
  window.addEventListener("load", renderTabbar);
})();

if ("serviceWorker" in navigator) {
  window.addEventListener("load", () => {
    // 清掉历史遗留的窄作用域 SW 注册（旧版脚本放在 /static/ 下，作用域仅 /static/）：
    // 它接管不到首页导航，又会与新根作用域 SW 重复缓存，故只保留能覆盖当前页面的注册。
    if (navigator.serviceWorker.getRegistrations) {
      navigator.serviceWorker.getRegistrations().then((rs) => {
        rs.forEach((r) => { if (!location.href.startsWith(r.scope)) r.unregister(); });
      }).catch(() => {});
    }
    navigator.serviceWorker.register("/sw.js", { scope: "/" }).then((reg) => {
      // 每次打开都“唤醒”一次 SW：抵消 iOS 约 24h 不活跃后回收缓存/SW 的策略
      const wake = () => {
        const sw = navigator.serviceWorker.controller;
        if (sw) sw.postMessage({ type: "yl-wake" });
      };
      wake();
      document.addEventListener("visibilitychange", () => {
        if (!document.hidden) wake();
      });
      if (reg && reg.update) reg.update().catch(() => {});
      reg && reg.addEventListener("updatefound", () => {
        const nw = reg.installing;
        if (!nw) return;
        nw.addEventListener("statechange", () => {
          // 新版本已接管（sw.js 用了 skipWaiting + clients.claim）
          if (nw.state === "installed" && navigator.serviceWorker.controller) {
            window.dispatchEvent(new CustomEvent("yl-sw-updated"));
          }
        });
      });
    }).catch(() => {});
  });
}

/* ==================== 下拉刷新（移动端） ==================== */
/* 顶部下拉超过阈值即刷新当前页，对齐原生 App 的交互心智。
   仅作用于「有明确刷新入口」的页面；AI 对话 / 回测 / 设置页依赖上下文，不做下拉。 */
const _PTR_ACTIONS = {
  overview: () => loadOverview(),
  etf: () => loadEtf(),
  usetf: () => loadUsEtf(),
  fundflow: () => loadFundFlow(null, true),   // 强制刷新当前选中标的
  datacenter: () => loadDatacenter(),
  monitor: () => loadMonitor(false),
  news: () => loadNews(),
};
const _PTR_THRESHOLD = 60;
let _ptrEl = null, _ptrStartY = null, _ptrPull = 0;
function _ptrEnsure() {
  if (_ptrEl) return _ptrEl;
  _ptrEl = document.createElement("div");
  _ptrEl.id = "ptrIndicator";
  _ptrEl.innerHTML = '<span class="ptr-dot"></span><span class="ptr-text">下拉刷新</span>';
  document.body.appendChild(_ptrEl);
  return _ptrEl;
}
function _ptrReset() {
  if (_ptrEl) { _ptrEl.style.transform = "translate(-50%, -44px)"; _ptrEl.classList.remove("ptr-ready"); }
}
document.addEventListener("touchstart", (e) => {
  if (!IS_MOBILE()) return;
  const content = document.querySelector(".page.active .content");
  if (!content || content.scrollTop > 0) { _ptrStartY = null; return; }
  _ptrStartY = e.touches[0].clientY;
  _ptrPull = 0;
}, { passive: true });
document.addEventListener("touchmove", (e) => {
  if (!IS_MOBILE() || _ptrStartY == null) return;
  if (!_PTR_ACTIONS[_currentPage]) { _ptrStartY = null; return; }
  const content = document.querySelector(".page.active .content");
  if (!content || content.scrollTop > 0) { _ptrStartY = null; _ptrPull = 0; return; }
  const dy = e.touches[0].clientY - _ptrStartY;
  if (dy <= 0) { _ptrPull = 0; _ptrEl && _ptrReset(); return; }
  _ptrPull = Math.min(dy * 0.5, 120);
  const el = _ptrEnsure();
  el.style.transform = `translate(-50%, ${_ptrPull - 44}px)`;
  const txt = el.querySelector(".ptr-text");
  if (txt) txt.textContent = _ptrPull >= _PTR_THRESHOLD ? "松开刷新" : "下拉刷新";
  el.classList.toggle("ptr-ready", _ptrPull >= _PTR_THRESHOLD);
  if (e.cancelable) e.preventDefault();   // 阻止 iOS 原生橡皮筋，交给自定义刷新
}, { passive: false });
document.addEventListener("touchend", () => {
  if (!IS_MOBILE() || _ptrStartY == null) return;
  const ready = _ptrPull >= _PTR_THRESHOLD;
  _ptrStartY = null;
  _ptrPull = 0;
  _ptrReset();
  if (ready) {
    const fn = _PTR_ACTIONS[_currentPage];
    if (fn) { showToast("正在刷新…"); try { fn(); } catch (e) {} }
  }
}, { passive: true });
