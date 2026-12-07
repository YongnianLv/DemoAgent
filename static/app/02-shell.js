/* ==========================================================================
 * 游龙 Agent · 前端模块 02 · 应用外壳（路由 / 浮层 / UI 工具 / 无障碍 / 移动端 / 表格列配置）
 * 由 static/index.html 的内联脚本按域拆分而来；加载顺序敏感，请勿调整顺序。
 * ========================================================================== */
/* ---------- 导航 / 路由 ----------
   路由规则：#/页面名（如 #/etf）。切页写 history，浏览器前进/后退、Android 返回键
   都能正确回退。刷新或分享链接后停在原页面（不再回到概览页）。
   兼容旧深链 /?page=xxx（PWA 快捷方式）：启动时若存在 search 参数则转成 hash。
------------------------------------------------------------------ */
const PAGES = ["overview", "etf", "usetf", "fundflow", "datacenter", "monitor", "backtest", "news", "ai", "settings"];
let _currentPage = null;        // 已激活的页面名（用于去重，避免重复拉接口）
let _suppressRoute = false;     // 程序化切页时抑制 pushState（处理 popstate 回放）

function _pageFromHash() {
  const h = (location.hash || "").replace(/^#\/?/, "").trim();
  return PAGES.includes(h) ? h : null;
}

/* 切页核心：只负责 DOM 切换 + 数据拉取，不碰 history。 */
function _activatePage(page, opts) {
  opts = opts || {};
  if (!PAGES.includes(page)) page = "overview";
  // 同一页重复激活时：除非显式要求刷新，否则直接返回（避免来回切都重拉数据）
  if (page === _currentPage && !opts.force) return;
  _currentPage = page;

  document.querySelectorAll(".nav-item").forEach(i => i.classList.toggle("active", i.dataset.page === page));
  document.querySelectorAll(".page").forEach(p => p.classList.remove("active"));
  const pageEl = $("page-" + page);
  if (pageEl) pageEl.classList.add("active");

  onMonitorPage = page === "monitor";
  if (page === "overview") loadOverview();
  if (page === "etf") loadEtf();
  if (page === "usetf") loadUsEtf();
  if (page === "datacenter") loadDatacenter();
  if (page === "monitor") {
    loadMonitor(true);                                    // 进入监控页立即自动扫描一次
    localStorage.setItem("yt_seen_sig", "0"); updateSigDot();
  }
  if (page === "backtest") { loadBacktest(); loadStatsPage(); }
  if (page === "news") loadNews();
  if (page === "settings") loadSettings();
  if (page === "fundflow") loadFundFlow();
  if (page === "ai" && !IS_MOBILE()) $("chatInput").focus();   // 移动端不主动弹软键盘
  closeMobileMenu();
  if (typeof syncTabbar === "function") syncTabbar();
  decorateTables(document);
  setTimeout(resizeCharts, 80);   // 容器由隐藏转可见后重算图表尺寸
}

/* 用户主动切页：压栈，让返回键能回到上一页 */
function navigateTo(page, opts) {
  if (!PAGES.includes(page)) page = "overview";
  // 若当前有浮层开着（如抽屉里点导航），先把浮层记录消费掉，
  // 否则会留下「切页记录 + 浮层记录」两条，返回键要按两次才回到上一页。
  if (_drawerOverlayId) {
    _drawerOverlayId = 0;
    _consumeOwnOverlayRecord();
  }
  _activatePage(page, opts);
  if (!_suppressRoute && _pageFromHash() !== page) {
    try { history.pushState({ ytPage: page }, "", "#/" + page); } catch (e) {}
  }
}

document.querySelectorAll(".nav-item").forEach(item => {
  item.addEventListener("click", () => navigateTo(item.dataset.page));
  // 无障碍：nav-item 是 div，默认不可聚焦、无角色 —— 键盘用户无法切页。
  // 补 role=button + tabindex + Enter/Space 触发（与原生按钮行为对齐）。
  item.setAttribute("role", "button");
  item.setAttribute("tabindex", "0");
  item.setAttribute("aria-label", item.textContent.trim());
  item.addEventListener("keydown", e => {
    if (e.isComposing || e.keyCode === 229) return;   // 中文输入法合成中
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      navigateTo(item.dataset.page);
    }
  });
});

/* 浏览器前进/后退 / Android 返回键。
   history.state.ytOverlay 标记的是「浮层记录」：返回时先关浮层，不切页。 */
window.addEventListener("popstate", () => {
  // 1. 有浮层打开 → 关掉最上层浮层，不响应路由
  if (_closeTopOverlay()) return;
  // 2. 正常路由回放
  const page = _pageFromHash() || "overview";
  _suppressRoute = true;
  _activatePage(page);
  _suppressRoute = false;
});

/* ---------- 浮层（弹窗/底部面板）与返回键联动 ----------
   打开浮层时压入一条 history 记录；按返回键先关闭浮层而不是退出应用。
   用户点「关闭按钮/遮罩」关闭时，要把压入的记录 pop 掉，避免留下死记录。

   _overlayClosingByUI 用来区分两种关闭来源：
     true  = UI 主动关闭（此时 history.back() 会触发 popstate，需忽略）
     false = 返回键触发（popstate 已消费掉记录，无需再 back()） */
let _overlayStack = [];   // [{ id, close }]
let _overlaySeq = 0;
let _overlayClosingByUI = false;

function _pushOverlay(closeFn) {
  const id = ++_overlaySeq;
  _overlayStack.push({ id, close: closeFn });
  try { history.pushState({ ytOverlay: id }, "", location.hash || "#/overview"); } catch (e) {}
  return id;
}
/* UI 主动关闭浮层时调用：pop 掉压入的记录，并在 popstate 真正到达前保持抑制标志。
   history.back() 是异步派发 popstate 的，同步复位标志会让抑制失效，
   因此用定时器复位，覆盖 popstate 的派发时机。 */
function _consumeOwnOverlayRecord() {
  _overlayClosingByUI = true;
  try { history.back(); } catch (e) {}
  setTimeout(() => { _overlayClosingByUI = false; }, 0);
}
/* 返回键路径：关掉最上层浮层。返回 true 表示已消费本次 popstate，不再切页。 */
function _closeTopOverlay() {
  if (_overlayClosingByUI) return false;   // UI 关闭引发的 popstate，交给路由逻辑
  if (!_overlayStack.length) return false;
  const top = _overlayStack.pop();
  try { top.close(); } catch (e) {}
  return true;
}
/* 浮层自行关闭（点遮罩/按钮）时同步出栈 */
function _unregisterOverlay(id) {
  const i = _overlayStack.findIndex(o => o.id === id);
  if (i >= 0) _overlayStack.splice(i, 1);
}


/* ---------- 全局 UI 工具：弹窗/通知/复制/移动端菜单 ---------- */
let _modalOverlayId = 0;
let _modalReturnFocus = null;   // 打开弹窗前聚焦的元素，关闭后归还焦点
function openModal(title, pairs) {
  $("modalTitle").textContent = title;
  // 兼容两种入参：[{k,v}] 或 [[k,v]]，杜绝 undefined
  const items = (pairs || []).map(p => {
    if (Array.isArray(p)) return { k: p[0], v: p[1] };
    return p;
  });
  $("modalBody").innerHTML = items.map(p =>
    `<div class="k">${p.k}</div><div class="v">${p.v}</div>`).join("");
  // 无障碍：记录打开前的焦点元素，关闭后归还（键盘用户不会"丢失位置"）
  _modalReturnFocus = document.activeElement;
  const mask = $("modalMask");
  mask.classList.add("show");
  mask.setAttribute("aria-hidden", "false");
  // 焦点移入弹窗（优先关闭按钮，其次弹窗本体）
  setTimeout(() => { try { ($("modalClose") || $("modalBox")).focus(); } catch (e) {} }, 0);
  // 压栈：移动端按返回键先关这个弹窗，而不是直接退出应用
  if (!_modalOverlayId) {
    _modalOverlayId = _pushOverlay(() => _doCloseModal());
  }
}
/* 真正关闭（不含 history 处理）。返回键路径与 UI 路径共用。 */
function _doCloseModal() {
  const mask = $("modalMask");
  mask.classList.remove("show");
  mask.setAttribute("aria-hidden", "true");
  if (_modalOverlayId) { _unregisterOverlay(_modalOverlayId); _modalOverlayId = 0; }
  // 归还焦点
  try {
    if (_modalReturnFocus && document.contains(_modalReturnFocus)) _modalReturnFocus.focus();
  } catch (e) {}
  _modalReturnFocus = null;
}
/* UI 主动关闭（点关闭按钮 / 遮罩）：关掉弹窗并清掉压入的历史记录，
   否则用户下次按返回键会遇到一条"什么都不做"的死记录。 */
function closeModal() {
  if (!_modalOverlayId) { $("modalMask").classList.remove("show"); return; }
  _modalOverlayId = 0;
  _consumeOwnOverlayRecord();
  _doCloseModal();
}
$("modalClose").addEventListener("click", () => closeModal());
$("modalMask").addEventListener("click", e => { if (e.target === $("modalMask")) closeModal(); });

/* ---------- 无障碍：浮层键盘可达性 ----------
   1) Esc 关闭最上层浮层（弹窗 / 底部抽屉）；
   2) 打开浮层期间 Tab 焦点锁在浮层内部（focus trap），避免键盘用户跑到背后的页面上。 */
const _FOCUSABLE = 'a[href],button:not([disabled]),textarea:not([disabled]),input:not([disabled]),select:not([disabled]),[tabindex]:not([tabindex="-1"])';
function _activeLayer() {
  const mm = $("modalMask");
  if (mm && mm.classList.contains("show")) return mm;
  const ov = $("menuOverlay");
  if (ov && ov.classList.contains("show")) return document.querySelector(".sidebar");
  // 底部抽屉（_openSheet 创建）
  const sh = document.querySelector(".sheet-mask.show, .sheet.show");
  if (sh) return sh;
  return null;
}
document.addEventListener("keydown", e => {
  const layer = _activeLayer();
  if (!layer) return;
  if (e.key === "Escape") {
    e.preventDefault();
    if (layer.id === "modalMask") closeModal();
    else if (layer.classList.contains("sidebar")) closeMobileMenuByUI();
    else if (typeof layer._closeByUI === "function") layer._closeByUI(false);
    return;
  }
  if (e.key !== "Tab") return;
  // focus trap
  const nodes = Array.from(layer.querySelectorAll(_FOCUSABLE))
    .filter(n => n.offsetParent !== null || n === document.activeElement);
  if (!nodes.length) return;
  const first = nodes[0], last = nodes[nodes.length - 1];
  if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
  else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
});

function copyText(text) {
  const done = () => showToast("已复制到剪贴板");
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(text).then(done, () => fallbackCopy(text, done));
  } else fallbackCopy(text, done);
}
function fallbackCopy(text, done) {
  const ta = document.createElement("textarea");
  ta.value = text; document.body.appendChild(ta); ta.select();
  try { document.execCommand("copy"); done(); } catch (e) { showToast("复制失败"); }
  document.body.removeChild(ta);
}

let notifyOn = localStorage.getItem("yt_notify") === "1";
/* 监听器只在首次绑定一次（_notifyBound 守卫）。
   旧实现在 handler 内部回调 initNotifyBtn()，每次点击都会 addEventListener 叠加一个
   新监听器：点第 2 次时两个 handler 各翻转一次 notifyOn，净效果为 0 →「点了没反应」，
   且 toast 会重复弹。现在状态变更只负责刷新文案/样式，不再重绑。 */
let _notifyBound = false;
/* iOS 判断：iOS Safari 的 new Notification() + requestPermission() 在 PWA 下不生效
   （iOS 16.4+ 只认 Service Worker 的 showNotification + Web Push 服务端推送）。
   因此 iOS 上把按钮降级为说明文案，改用应用内提醒（监控页自动扫描 + 红点）。 */
function _isIOS() {
  return /iPhone|iPad|iPod/.test(navigator.userAgent) ||
    (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
}
function renderNotifyBtn() {
  const b = $("notifyBtn");
  if (!b) return;
  if (_isIOS()) {
    b.textContent = "📵 信号提醒（iOS 已降级为应用内提醒）";
    b.title = "iOS 上浏览器桌面通知不可用；已用应用内提醒替代（进入监控页自动扫描 + 底部红点提示）";
    b.style.opacity = .55;
    return;
  }
  b.textContent = notifyOn ? "🔔 提醒已开" : "🔕 信号提醒";
  b.style.opacity = notifyOn ? 1 : .65;
}
async function onNotifyToggle() {
  if (_isIOS()) { showToast("iOS 桌面通知暂不可用，已用应用内提醒替代（监控页自动扫描 + 红点）"); return; }
  if (!notifyOn) {
    if (!("Notification" in window)) { showToast("当前浏览器不支持桌面通知"); return; }
    const perm = await Notification.requestPermission();
    if (perm !== "granted") { showToast("未授权通知权限，可在浏览器设置中开启"); return; }
  }
  notifyOn = !notifyOn;
  localStorage.setItem("yt_notify", notifyOn ? "1" : "0");
  renderNotifyBtn();   // 只刷新 UI，不重绑监听器
  showToast(notifyOn ? "信号命中时将桌面提醒" : "已关闭桌面提醒");
}
function initNotifyBtn() {
  const b = $("notifyBtn");
  if (!b) return;
  renderNotifyBtn();
  if (_notifyBound) return;   // 已绑定过，直接返回，避免监听器累积
  _notifyBound = true;
  b.addEventListener("click", onNotifyToggle);
}
function notifyUser(title, body) {
  if (!notifyOn) return;
  try {
    if ("Notification" in window && Notification.permission === "granted") {
      new Notification(title, { body, tag: "yt-signal" });
    }
  } catch (e) {}
}

/* 抽屉也压栈：移动端打开侧边抽屉后按返回键先收起抽屉，而不是退出应用。 */
let _drawerOverlayId = 0;
function openMobileMenu() {
  const sb = document.querySelector(".sidebar");
  if (!sb) return;
  sb.classList.add("open");
  $("menuOverlay").classList.add("show");
  document.body.classList.add("drawer-open");
  if (!_drawerOverlayId) {
    _drawerOverlayId = _pushOverlay(() => { closeMobileMenu(); });
  }
}
function closeMobileMenu() {
  const sb = document.querySelector(".sidebar");
  if (sb) sb.classList.remove("open");
  const ov = $("menuOverlay");
  if (ov) ov.classList.remove("show");
  document.body.classList.remove("drawer-open");   // 解除滚动锁定
  if (_drawerOverlayId) { _unregisterOverlay(_drawerOverlayId); _drawerOverlayId = 0; }
}
/* UI 主动收起抽屉：清掉压入的历史记录 */
function closeMobileMenuByUI() {
  const id = _drawerOverlayId;
  if (id) {
    _drawerOverlayId = 0;
    _unregisterOverlay(id);
    _consumeOwnOverlayRecord();
  }
  closeMobileMenu();
}
$("menuBtn").addEventListener("click", () => {
  const sb = document.querySelector(".sidebar");
  if (!sb) return;
  sb.classList.contains("open") ? closeMobileMenuByUI() : openMobileMenu();
});
$("menuOverlay").addEventListener("click", closeMobileMenuByUI);

/* ---------- 移动端体验增强 ---------- */
const IS_MOBILE = () => window.matchMedia && window.matchMedia("(max-width: 820px)").matches;

/* ---------- 表格：列显示配置（每个表都能勾选，按设备记忆） ---------- */
const COL_PREF_KEY = "yl_table_cols_v1";
function readColPrefs() {
  try { return JSON.parse(localStorage.getItem(COL_PREF_KEY)) || {}; } catch (e) { return {}; }
}
function writeColPrefs(o) {
  try { localStorage.setItem(COL_PREF_KEY, JSON.stringify(o)); } catch (e) {}
}
/* 移动端默认只显示前 4 列（始终跳过「#/序号」这种行号列）——
   4 列 + 冻结首列在 360~390px 屏上可一屏放下，不必横滑；
   另有少量「必留列」兜底；其余列在「列」面板里按需打开，选择按设备记忆。
   首次进入该表时用 toast 提示可自定义列，避免用户不知道列被精简了。 */
const MOBILE_KEEP_FIRST = 4;
const MOBILE_MUST_KEEP = new Set(["策略信号", "胜率"]);
const _tblSig = new WeakMap();   // table → 最近一次装饰签名，签名未变则跳过整轮写属性
/* 单表只提示一次「已精简列」，键按表存储，避免每次渲染都弹 */
const _colHintShown = new Set();
function _maybeHintCompactCols(tb, info) {
  if (!IS_MOBILE() || !info || !info.hidden || !info.hidden.length) return;
  const key = info.key || "t";
  if (_colHintShown.has(key)) return;
  _colHintShown.add(key);
  try { showToast("已为你精简列，点「列 ▾」可自定义"); } catch (e) {}
}
/* 窄屏表头缩写：把横向空间让给数值列，尽量让关键列一屏放下（列面板里仍显示完整名称）。
   只改表头显示文本；原始列名存在 th[data-full]，排序与列记忆不受影响。 */
const MOBILE_SHORT_LABEL = {
  "主力净流入(万)": "主力(万)", "主力净流入": "主力", "主力净流入(亿)": "主力(亿)",
  "主力占比": "占比%", "超大单(万)": "超大单", "大单(万)": "大单",
  "中单(万)": "中单", "小单(万)": "小单", "策略信号": "信号",
};

function hashStr(s) { let h = 0; for (let i = 0; i < s.length; i++) { h = (h * 31 + s.charCodeAt(i)) | 0; } return h; }
function tableKeyFor(tb, labels) {
  const host = tb.closest(".table-wrap") || tb.parentElement;
  const base = (host && host.id) ? host.id : ("t" + Math.abs(hashStr(labels.join("|"))));
  return base + "::" + labels.length + "::" + labels.join(",").slice(0, 140);
}
function defaultHiddenCols(labels) {
  const hid = [];
  if (!IS_MOBILE()) return hid;
  let kept = 0;
  labels.forEach((lb, i) => {
    if (lb === "#" || lb === "序号") { hid.push(i); return; }   // 行号列在手机上没价值
    if (kept < MOBILE_KEEP_FIRST || MOBILE_MUST_KEEP.has(lb)) { kept++; return; }
    hid.push(i);
  });
  return hid;
}

/* 把列可见性 + 冻结首列 + 长表滚动区应用到一张表 */
function applyTableCols(tb, prefs) {
  const thead = tb.querySelector("thead");
  if (!thead) return null;
  const ths = Array.from(thead.querySelectorAll("th"));
  if (!ths.length) return null;
  const rows = Array.from(tb.querySelectorAll("tbody tr")).filter(tr => !tr.querySelector("td[colspan]"));
  if (!rows.length) return null;
  const labels = ths.map(th => th.getAttribute("data-full")
    || (th.textContent || "").replace(/[\u25b2\u25bc\s]+$/g, "").trim());
  const key = tableKeyFor(tb, labels);
  const saved = prefs[key];
  let hidSet = new Set((Array.isArray(saved) ? saved : defaultHiddenCols(labels)).map(Number));
  if (hidSet.size >= labels.length) hidSet = new Set();     // 至少保留一列
  const firstVisible = labels.findIndex((_x, i) => !hidSet.has(i));

  // 变更签名：完全一致就跳过整轮 DOM 写属性（500 行 × 10 列 = 5000 次写，
  // 每次写都可能触发同步重排；同签名直接复用上次结果，滚动/重绘时不再空转）。
  const tb0 = tb.tBodies[0];
  const fp = tb0 ? [tb0.childElementCount,
    (tb0.firstElementChild ? tb0.firstElementChild.textContent.slice(0, 32) : ""),
    (tb0.lastElementChild ? tb0.lastElementChild.textContent.slice(0, 32) : "")].join("~") : "";
  const hiddenSorted = Array.from(hidSet).sort((a, b) => a - b);
  const sig = (IS_MOBILE() ? 1 : 0) + "|" + rows.length + "|" + ths.length + "|"
    + hiddenSorted.join(",") + "|" + labels.join("\u0001") + "|" + fp
    + "|" + (IS_MOBILE() && rows.length >= 15 ? 1 : 0);
  if (_tblSig.get(tb) === sig) {
    return { key, labels, hidden: hiddenSorted, unchanged: true };
  }
  _tblSig.set(tb, sig);

  ths.forEach((th, i) => {
    th.setAttribute("data-ci", i);
    th.setAttribute("data-full", labels[i]);        // 始终保留原始列名（列面板 / 记忆键用）
    const disp = (IS_MOBILE() && MOBILE_SHORT_LABEL[labels[i]]) || labels[i];
    if (th.textContent !== disp) th.textContent = disp;   // 不等才写，避免无意义的 childList 变更
    if (hidSet.has(i)) th.setAttribute("data-col-hidden", "1"); else th.removeAttribute("data-col-hidden");
    if (i === firstVisible) th.setAttribute("data-pin", "1"); else th.removeAttribute("data-pin");
  });
  rows.forEach(tr => {
    Array.from(tr.children).forEach((td, i) => {
      if (td.tagName !== "TD") return;
      td.setAttribute("data-ci", i);
      if (!td.hasAttribute("data-label")) td.setAttribute("data-label", labels[i] || "");
      if (hidSet.has(i)) td.setAttribute("data-col-hidden", "1"); else td.removeAttribute("data-col-hidden");
      if (i === firstVisible) td.setAttribute("data-pin", "1"); else td.removeAttribute("data-pin");
    });
  });

  const wrap = tb.closest(".table-wrap");
  if (wrap) wrap.classList.toggle("tbl-scroll", IS_MOBILE() && rows.length >= 15);

  return { key, labels, hidden: Array.from(hidSet).sort((a, b) => a - b) };
}

/* 在表格上方插入「列 ▾」工具条 */
function ensureTableTools(tb, info) {
  const host = tb.closest(".table-wrap") || tb.parentElement;
  if (!host || !host.parentElement) return;
  let bar = host.previousElementSibling;
  if (!bar || !bar.classList || !bar.classList.contains("tbl-tools")) {
    bar = document.createElement("div");
    bar.className = "tbl-tools";
    bar.innerHTML = '<button type="button" class="btn small" data-cols-toggle>列 \u25be</button>';
    host.parentElement.insertBefore(bar, host);
  }
  const btn = bar.querySelector("[data-cols-toggle]");
  if (btn) {
    const total = (info.labels || []).length;
    const shown = total - (info.hidden || []).length;
    btn.textContent = `列 ${shown}/${total} \u25be`;   // 一眼看出隐藏了几列
    btn.title = "选择要显示的列（第一个勾选的会冻结在左侧）";
    btn.onclick = ev => { ev.stopPropagation(); openColPanel(btn, tb, info); };
    // 桌面端列全展开时不必常驻，减少视觉噪音；窄屏始终保留入口
    bar.style.display = (!IS_MOBILE() && shown === total) ? "none" : "";
  }
}

let _colPanel = null;
function closeColPanel() {
  if (_colPanel) { _colPanel.remove(); _colPanel = null; }
  document.removeEventListener("click", _colPanelOutside, true);
}
function _colPanelOutside(e) { if (_colPanel && !_colPanel.contains(e.target)) closeColPanel(); }
function openColPanel(anchor, tb, info) {
  closeColPanel();
  const hiddenNow = new Set(info.hidden);
  const panel = document.createElement("div");
  panel.className = "col-panel";
  panel.innerHTML = '<div class="col-panel-h">显示哪些列（第一个勾选的会冻结在左侧）</div>'
    + '<div class="col-panel-body">'
    + info.labels.map((lb, i) => '<label class="col-item"><input type="checkbox" data-ci="' + i + '"'
        + (hiddenNow.has(i) ? "" : " checked") + '><span>' + (lb || "（无标题）") + '</span></label>').join("")
    + '</div><div class="col-panel-f"><button type="button" class="btn small" data-cols-reset>恢复默认</button></div>';
  document.body.appendChild(panel);
  const r = anchor.getBoundingClientRect();
  panel.style.top = Math.max(8, Math.min(r.bottom + 6, window.innerHeight - panel.offsetHeight - 10)) + "px";
  panel.style.left = Math.max(8, Math.min(r.left, window.innerWidth - panel.offsetWidth - 10)) + "px";
  _colPanel = panel;

  panel.addEventListener("change", e => {
    const cb = e.target.closest ? e.target.closest("input[data-ci]") : null;
    if (!cb) return;
    const ci = Number(cb.dataset.ci);
    const p = readColPrefs();
    const hid = new Set(Array.isArray(p[info.key]) ? p[info.key].map(Number) : info.hidden);
    if (cb.checked) hid.delete(ci); else hid.add(ci);
    if (hid.size >= info.labels.length) { cb.checked = true; return; }   // 至少留一列
    p[info.key] = Array.from(hid).sort((a, b) => a - b);
    writeColPrefs(p);
    decorateTables(document);
  });
  panel.addEventListener("click", e => {
    const reset = e.target.closest ? e.target.closest("[data-cols-reset]") : null;
    if (!reset) return;
    const p = readColPrefs();
    delete p[info.key];
    writeColPrefs(p);
    decorateTables(document);
    closeColPanel();
  });
  setTimeout(() => document.addEventListener("click", _colPanelOutside, true), 0);
}

/* 统一入口：所有表格（含以后新增的）自动获得列配置 / 冻结首列 / 表头吸顶 */
function decorateTables(root) {
  (root || document).querySelectorAll("table").forEach(tb => {
    const info = applyTableCols(tb, readColPrefs());
    if (info) ensureTableTools(tb, info);
  });
}
let _decorateTimer = null;
function scheduleDecorate() {
  clearTimeout(_decorateTimer);
  _decorateTimer = setTimeout(() => decorateTables(document), 60);
}
new MutationObserver(scheduleDecorate).observe(document.body, { childList: true, subtree: true });
/* 只有「宽度」变化（横竖屏 / 断点）才需要重算「移动端默认列」与长表滚动区；
   移动端地址栏收起/展开只改变高度，必须忽略，否则滚动中会反复重排表格 → 抖动。 */
let _vtTimer = null, _lastWinW = window.innerWidth;
window.addEventListener("resize", () => {
  if (Math.abs(window.innerWidth - _lastWinW) < 2) return;
  _lastWinW = window.innerWidth;
  clearTimeout(_vtTimer);
  _vtTimer = setTimeout(() => decorateTables(document), 200);
});
/* 注意：这里不要注册无条件 closeColPanel()。列面板关闭已由 openColPanel 内
   的 _colPanelOutside（捕获阶段 + contains 判断）负责；再挂一个冒泡阶段的全局
   监听会把面板内部的复选框点击也当成「外部点击」，导致勾一列就关面板。 */

/* 图表按容器尺寸重算（页面切换 / 横竖屏 / 侧栏开合都要重算，否则会画歪） */
function resizeCharts() {
  try { if (typeof ffChart !== "undefined" && ffChart) ffChart.resize(); } catch (e) {}
  try { if (typeof ffBar !== "undefined" && ffBar) ffBar.resize(); } catch (e) {}
  try { if (typeof btChart !== "undefined" && btChart) btChart.resize(); } catch (e) {}
}
window.addEventListener("orientationchange", () => setTimeout(() => scheduleChartResize(true), 200));
/* 图表重算统一入口：只在「宽度」真正变化时才重绘。
   移动端地址栏收起/展开只改变高度，若也重绘，滚动过程中会不停重画 ECharts → 掉帧/抖动。
   注意：每个 page 各有一个 .content，必须取「当前可见页」的那个，
   否则会拿到隐藏元素（clientWidth 恒为 0）导致宽度变化被误判成"无变化"。 */
function _activeContent() {
  return document.querySelector(".page.active .content")
    || document.querySelector(".content") || document.body;
}
let _lastChartW = -1;
let _chartRaf = 0;
function scheduleChartResize(force) {
  const w = Math.round(_activeContent().clientWidth);
  if (!force && w === _lastChartW) return;   // 仅高度变化 / 无实质变化 → 不重绘
  _lastChartW = w;
  if (_chartRaf) return;
  _chartRaf = requestAnimationFrame(() => { _chartRaf = 0; resizeCharts(); });
}
window.addEventListener("resize", () => scheduleChartResize());
if (window.ResizeObserver) {
  try {
    const _cro = new ResizeObserver(() => scheduleChartResize());
    document.querySelectorAll(".content").forEach(el => _cro.observe(el));
  } catch (e) {}
}
/* 软键盘弹出/收起时把对话滚到底，避免输入框被顶出可视区 */
if (window.visualViewport) {
  window.visualViewport.addEventListener("resize", () => {
    const cl = $("chatList");
    if (cl) cl.scrollTop = cl.scrollHeight;
  });
}

/* 输入防抖：ETF 搜索框每个按键都重绘数百行 DOM，窄屏上会明显卡顿 */
function debounce(fn, ms) {
  let t = null;
  return function (...args) { clearTimeout(t); t = setTimeout(() => fn.apply(this, args), ms); };
}

function skeletonRows(n, cols) {
  return `<div class="skeleton-row skeleton"></div>`.repeat(n);
}

