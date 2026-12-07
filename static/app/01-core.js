/* ==========================================================================
 * 游龙 Agent · 前端模块 01 · 基础工具 / 认证 / 请求封装
 * 由 static/index.html 的内联脚本按域拆分而来；加载顺序敏感，请勿调整顺序。
 * ========================================================================== */
const API = "";
let etfData = [], sortField = "main_net_flow", sortAsc = false;
let poolAll = [], sigAll = [];
let poolTab = "all", sigTab = "all";

const $ = id => document.getElementById(id);
/* 全局 HTML 转义：任何把「外部/服务端」数据拼进 innerHTML 的地方都必须先过它。
   新闻标题来自财联社/华尔街见闻等第三方源，未转义直接拼接会形成 XSS 面。
   注意：mdRender 内部有自己的 esc()，那是渲染 AI 回答用的，不回落到这里。 */
const escapeHtml = v => String(v == null ? "" : v)
  .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
  .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
let appUser = null; // 当前登录用户信息 {username, role, enabled}
let authEnabled = false;
const SRC_NAMES = {wencai: "问财选股", hot_stock: "热门资金", hot_etf: "热门ETF", hibor: "研报", custom: "自定义"};
const srcName = s => SRC_NAMES[s] || s;
const fmtPct = (v, sign=false) => {
  if (v === null || v === undefined || isNaN(v)) return "--";
  return (sign && v > 0 ? "+" : "") + Number(v).toFixed(2) + "%";
};
const cls = v => v > 0 ? "up" : v < 0 ? "down" : "neutral";
const fmtWan = v => {
  if (v === null || v === undefined || isNaN(v)) return "--";
  const n = Number(v);
  if (Math.abs(n) >= 1e8) return (n/1e8).toFixed(2) + "亿";
  if (Math.abs(n) >= 1e4) return (n/1e4).toFixed(1) + "万";
  return n.toFixed(0);
};
const badge = v => {
  if (v === null || v === undefined || isNaN(v)) return '<span class="badge flat">--</span>';
  return `<span class="badge ${cls(v)}">${fmtPct(v, true)}</span>`;
};
async function api(path, opts) {
  opts = opts || {};
  opts.credentials = "include"; // 携带 session cookie
  const res = await fetch(API + path, opts);
  if (res.status === 401 && authEnabled) { showLogin("登录已过期，请重新登录"); throw new Error("未登录"); }
  if (!res.ok) throw new Error("HTTP " + res.status);
  return res.json();
}

/* ---------- 认证 ---------- */
function updateUserUI() {
  const info = $("userInfo"), name = $("userName"), role = $("userRole"), btn = $("logoutBtn");
  if (!info) return;
  if (appUser && authEnabled) {
    name.textContent = appUser.username;
    role.textContent = appUser.role === "admin" ? "管理员" : "访客";
    info.style.display = "block";
    btn.style.display = "block";
  } else {
    info.style.display = "none";
    btn.style.display = "none";
  }
}
function showLogin(msg) {
  $("loginPage").style.display = "flex";
  $("loginError").textContent = msg || "";
}
function hideLogin() {
  $("loginPage").style.display = "none";
  $("loginError").textContent = "";
}
async function doLogin() {
  const u = $("loginUser").value.trim(), p = $("loginPass").value;
  $("loginError").textContent = "";
  try {
    const r = await fetch("/api/auth/login", {
      method: "POST", credentials: "include",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({username: u, password: p})
    });
    const j = await r.json();
    if (!j.success) { $("loginError").textContent = j.msg || "登录失败"; return; }
    appUser = j.user;
    hideLogin();
    updateUserUI();
    applyRolePermissions();
    initApp(); // 登录成功后加载首页数据
  } catch (e) { $("loginError").textContent = "网络错误：" + e.message; }
}
async function doLogout() {
  try { await fetch("/api/auth/logout", {method: "POST", credentials: "include"}); } catch (e) {}
  appUser = null;
  updateUserUI();
  if (authEnabled) showLogin("已退出登录");
}
async function checkAuth() {
  try {
    const cfg = await api("/api/config");
    authEnabled = !!(cfg.success && cfg.auth_enabled);
    appUser = cfg.user || null;
    if (cfg.version && $("appVersion")) {
      $("appVersion").textContent = "游龙Agent v" + cfg.version + (cfg.build_time ? " · " + cfg.build_time : "");
      $("appVersion").title = "当前运行版本（v2.0.9：前端单文件按域拆分为 static/app/*.js 九个模块，便于迭代；历史 v2.0.8 性能与稳健性优化、关闭登录）";
    }
  } catch (e) {
    authEnabled = false; appUser = null;
  }
  updateUserUI();
  applyRolePermissions();
  if (authEnabled && (!appUser || !appUser.username)) {
    showLogin();
    return false;
  }
  return true;
}
function applyRolePermissions() {
  const isAdmin = appUser && appUser.role === "admin";
  // 写入类按钮：viewer 禁用并提示
  document.querySelectorAll("[data-require-admin]").forEach(el => {
    if (el.id === "navSettings") return;  // 导航项单独控制显隐
    el.disabled = !isAdmin;
    el.title = isAdmin ? "" : "需要管理员权限";
    el.style.opacity = isAdmin ? "" : "0.5";
    el.style.cursor = isAdmin ? "" : "not-allowed";
  });
  // 设置入口：仅 admin 可见
  const navSettings = $("navSettings");
  if (navSettings) navSettings.style.display = isAdmin ? "" : "none";
  // 「用户与权限」区块：未开启登录（AUTH_ENABLED=false）时无意义 → 整块隐藏
  const cardUsers = $("cardUsers");
  if (cardUsers) cardUsers.style.display = authEnabled ? "" : "none";
  // 非 admin 若已在设置页则跳回概览
  if (!isAdmin && $("page-settings") && $("page-settings").classList.contains("active")) {
    document.querySelector('.nav-item[data-page="overview"]').click();
  }
}
$("loginBtn") && $("loginBtn").addEventListener("click", doLogin);
$("logoutBtn") && $("logoutBtn").addEventListener("click", doLogout);
$("loginPass") && $("loginPass").addEventListener("keydown", e => { if (e.key === "Enter") doLogin(); });

/* 资金条 */
function flowCell(val, maxAbs) {
  if (val === null || val === undefined || isNaN(val) || val === 0) return '<span class="flow-cell">' + fmtWan(val) + '</span>';
  const pct = maxAbs > 0 ? Math.min(Math.abs(val) / maxAbs * 100, 100) : 0;
  const color = val > 0 ? "var(--up)" : "var(--down)";
  const align = val > 0 ? "left" : "right";
  return `<span class="flow-cell">${fmtWan(val)}<span class="flow-bar"><i style="width:${pct}%;${align}:0;background:${color}"></i></span></span>`;
}

