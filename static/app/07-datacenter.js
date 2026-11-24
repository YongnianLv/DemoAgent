/* ==========================================================================
 * 游龙 Agent · 前端模块 07 · 同花顺数据中心 / 监控
 * 由 static/index.html 的内联脚本按域拆分而来；加载顺序敏感，请勿调整顺序。
 * ========================================================================== */
/* ---------- 数据中心 ---------- */
let dcGroups = {}, dcModules = {}, dcModuleKeys = {};
let dcGroup = "", dcModule = "", dcBoard = "";
let dcSorted = [], dcSortedCols = [], dcPage = 1;   // 数据中心分页：排序后全量 + 当前列 + 页码
const DC_RED_FIELDS = ["涨跌幅", "溢价率", "变动幅度", "阶段涨跌幅", "净利润变动", "净额", "资金流入净额", "涨跌幅最新"];  // 涨红跌绿
const DC_LEFT_FIELDS = ["代码", "名称", "股票代码", "股票简称", "简称", "日期", "交易日期", "区间", "公告日期", "行业", "公司名称"];
const DC_FUNDS_MODULES = ["ggzjl", "hyzjl", "gnzjl"];  // 有周期切换的资金流模块
const DC_CHART_MODULES = [];  // 柱状图已停用（全部表格 + 排序）
const DC_BOARDS = [["", "即时"], ["3", "3日排行"], ["5", "5日排行"], ["10", "10日排行"], ["20", "20日排行"]];
let dcSortField = "", dcSortAsc = false;  // 数据中心表格排序状态
const DC_SOURCE_LABEL = { hyzjl: "同花顺", ggzjl: "同花顺", gnzjl: "同花顺", longhu: "同花顺", funds: "同花顺", rzrq: "同花顺", dzjy: "同花顺" };

async function loadDatacenterMeta() {
  try {
    const res = await api("/api/datacenter/modules");
    dcGroups = res.groups || {};
    dcModules = res.modules || {};
    dcModuleKeys = res.module_keys || {};
    const gkeys = Object.keys(dcGroups);
    if (!dcGroup || !dcGroups[dcGroup]) dcGroup = gkeys[0];
    // 分组 Tab
    $("dcGroupTabs").innerHTML = gkeys.map(g =>
      `<button class="tab ${g === dcGroup ? "active" : ""}" data-dcg="${g}">${dcGroups[g]}</button>`).join("");
    // 模块 Tab
    const keys = dcModuleKeys[dcGroup] || [];
    if (!dcModule || !keys.includes(dcModule)) dcModule = keys[0];
    $("dcModuleTabs").innerHTML = keys.map(k =>
      `<button class="tab ${k === dcModule ? "active" : ""}" data-dcm="${k}">${(dcModules[k]||{}).name || k}</button>`).join("");
  } catch (e) {
    $("dcGroupTabs").innerHTML = "";
    $("dcModuleTabs").innerHTML = `<span class="chip">模块加载失败</span>`;
  }
}
async function loadDatacenter() {
  /* 同 loadOverview：时间戳后置到数据真正就绪之后，避免失败时显示假时间。 */
  $("dcTime").textContent = "加载中…";
  if (!dcModule) { await loadDatacenterMeta(); }
    const mod = dcModule || "longhu";
    $("dcTitle").innerHTML = `${(dcModules[mod] || {}).name || mod}`;
    // 周期按钮（资金流模块）
    $("dcBoardTabs").innerHTML = DC_FUNDS_MODULES.includes(mod)
      ? DC_BOARDS.map(([b, label]) =>
          `<button class="chip ${b === dcBoard ? "active" : ""}" data-b="${b}" style="${b === dcBoard ? "color:#fff;background:var(--accent);border-color:var(--accent);" : ""}">${label}</button>`).join("")
      : "";
    $("dcBody").innerHTML = '<div class="empty">数据加载中…</div>';
    try {
      const q = new URLSearchParams({module: mod});
      if (dcBoard) q.set("board", dcBoard);
      const res = await api("/api/datacenter?" + q.toString());
      if (!res.ok) { $("dcBody").innerHTML = `<div class="empty">${res.msg || "暂无数据（该模块当前无内容）"}</div>`; return; }
      const srcLink = mod === "hyzjl" ? "https://data.10jqka.com.cn/funds/hyzjl/" : "";
      $("dcDesc").innerHTML = `共 ${res.count || 0} 条 · ${res.updated_at || ""}${srcLink ? ` · <a href="${srcLink}" target="_blank" style="color:var(--accent2)">原页面 ↗</a>` : ""}`;
    const rows = res.rows || [], cols = res.columns || [];
    if (!rows.length) { $("dcBody").innerHTML = '<div class="empty">暂无数据</div>'; return; }
    // 默认排序：净流入/净额列降序
    if (!dcSortField) {
      const netCol = cols.find(c => /净额|净流入/.test(c));
      if (netCol) { dcSortField = netCol; dcSortAsc = false; }
    }
    dcSorted = sortDcRows(rows, cols);
    dcSortedCols = cols;
    dcPage = 1;   // 每次取数 / 切模块后回到第一页
    renderDcTable();
    $("dcTime").textContent = "更新于 " + new Date().toLocaleTimeString();
  } catch (e) { $("dcBody").innerHTML = `<div class="empty">加载失败: ${e.message}</div>`; $("dcPager").innerHTML = ""; $("dcTime").textContent = "更新失败"; }
}
/* 数据中心表格分页渲染：排序后的全量 rows 存 dcSorted，按页切片渲染，
   避免上百行整表 innerHTML 在 iOS 上卡顿（龙虎榜/个股资金流等模块行数多）。 */
function dcPageSize() { return IS_MOBILE() ? 30 : 60; }
function renderDcTable() {
  const rows = dcSorted || [];
  const cols = dcSortedCols || [];
  if (!cols.length || !rows.length) { $("dcBody").innerHTML = '<div class="empty">暂无数据</div>'; $("dcPager").innerHTML = ""; return; }
  const size = dcPageSize();
  const pageCount = Math.max(1, Math.ceil(rows.length / size));
  if (dcPage > pageCount) dcPage = pageCount;
  if (dcPage < 1) dcPage = 1;
  const pageRows = rows.slice((dcPage - 1) * size, dcPage * size);
  const head = cols.map(c => {
    const isLeft = DC_LEFT_FIELDS.includes(c);
    const sortable = isSortableCol(c);
    const arrow = c === dcSortField ? (dcSortAsc ? " ▲" : " ▼") : "";
    return `<th style="text-align:${isLeft ? "left" : "right"};${sortable ? "cursor:pointer;user-select:none" : ""}" data-sort="${sortable ? c : ""}">${c}${arrow ? `<span class="sort-arrow">${arrow}</span>` : ""}</th>`;
  }).join("");
  const body = pageRows.map(r => `<tr>${cols.map(c => {
    let v = r[c] ?? "--";
    let extra = "";
    if (DC_RED_FIELDS.some(f => c.includes(f)) && /%/.test(String(v))) {
      const num = parseFloat(String(v).replace("%", "").replace("+", "").replace("（元）", ""));
      extra = !isNaN(num) ? ` class="${num > 0 ? "up" : num < 0 ? "down" : ""}"` : "";
    } else if (c.includes("净额") || c.includes("净流入") || c.includes("净买入") || c.includes("变动") || c.includes("增减")) {
      const num = parseFloat(String(v).replace(/[亿万千,]/g, "").replace("+", ""));
      if (!isNaN(num) && num !== 0) extra = ` class="${num > 0 ? "up" : "down"}"`;
    }
    if (["代码", "股票代码"].includes(c)) return `<td class="code"${extra}>${v}</td>`;
    if (["名称", "股票简称", "简称", "行业", "板块", "概念"].includes(c)) return `<td class="name"${extra}>${v}</td>`;
    return `<td${extra}>${v}</td>`;
  }).join("")}</tr>`).join("");
  $("dcBody").innerHTML = `<table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>`;
  $("dcPager").innerHTML = rows.length > size
    ? `<div class="pager" style="justify-content:center">
        <button type="button" class="btn small" data-dc-page="prev"${dcPage <= 1 ? " disabled" : ""}>上一页</button>
        <span>第 ${dcPage} / ${pageCount} 页 · 共 ${rows.length} 条</span>
        <button type="button" class="btn small" data-dc-page="next"${dcPage >= pageCount ? " disabled" : ""}>下一页</button>
      </div>`
    : "";
}
/* 数据中心表格：判断列是否可排序（数值列/带%或亿万的列均可） */
function isSortableCol(c) {
  return /净|额|率|价|量|数|涨|跌|流入|流出|成交|最新|%/.test(c);
}
/* 解析单元格为数值（支持 12.3亿/4.5万/-8%等） */
function parseCellNum(v) {
  if (v === null || v === undefined || v === "--" || v === "") return NaN;
  let s = String(v).replace(/,/g, "").replace("%", "").replace("+", "").replace("（元）", "").replace("(元)", "");
  const m = s.match(/^(-?\d+(?:\.\d+)?)(亿|万|千|百)?/);
  if (!m) return NaN;
  let n = parseFloat(m[1]);
  if (m[2] === "亿") n *= 1e8;
  else if (m[2] === "万") n *= 1e4;
  else if (m[2] === "千") n *= 1e3;
  else if (m[2] === "百") n *= 1e2;
  return n;
}
/* 按当前 dcSortField 排序 */
function sortDcRows(rows, cols) {
  if (!dcSortField || !cols.includes(dcSortField)) return rows;
  const f = dcSortField;
  const arr = [...rows];
  arr.sort((a, b) => {
    const av = a[f], bv = b[f];
    const an = parseCellNum(av), bn = parseCellNum(bv);
    if (!isNaN(an) && !isNaN(bn)) return dcSortAsc ? an - bn : bn - an;
    return dcSortAsc ? String(av||"").localeCompare(String(bv||""), "zh") : String(bv||"").localeCompare(String(av||""), "zh");
  });
  return arr;
}
/* 表头点击排序 */
$("dcBody").addEventListener("click", e => {
  const th = e.target.closest("th[data-sort]");
  if (!th || !th.dataset.sort) return;
  const f = th.dataset.sort;
  if (dcSortField === f) dcSortAsc = !dcSortAsc;
  else { dcSortField = f; dcSortAsc = false; }
  // 本地重排 + 回到第一页，无需重新拉取数据
  dcSorted = sortDcRows(dcSorted, dcSortedCols);
  dcPage = 1;
  renderDcTable();
});
$("dcPager").addEventListener("click", e => {
  const btn = e.target.closest("[data-dc-page]");
  if (!btn) return;
  const pageCount = Math.max(1, Math.ceil((dcSorted || []).length / dcPageSize()));
  if (btn.dataset.dcPage === "prev") dcPage = Math.max(1, dcPage - 1);
  else if (btn.dataset.dcPage === "next") dcPage = Math.min(pageCount, dcPage + 1);
  renderDcTable();
});
$("dcBoardTabs").addEventListener("click", e => {
  if (!e.target.classList.contains("chip")) return;
  dcBoard = e.target.dataset.b;
  $("dcBoardTabs").querySelectorAll(".chip").forEach(t => {
    t.classList.toggle("active", t.dataset.b === dcBoard);
    t.style.cssText = t.dataset.b === dcBoard ? "color:#fff;background:var(--accent);border-color:var(--accent);" : "";
  });
  loadDatacenter();
});
$("dcGroupTabs").addEventListener("click", async e => {
  if (!e.target.classList.contains("tab")) return;
  dcGroup = e.target.dataset.dcg;
  dcBoard = "";
  dcSortField = ""; dcSortAsc = false;
  const keys = dcModuleKeys[dcGroup] || [];
  dcModule = keys[0];
  await loadDatacenterMeta();
  loadDatacenter();
});
$("dcModuleTabs").addEventListener("click", e => {
  if (!e.target.classList.contains("tab")) return;
  dcModule = e.target.dataset.dcm;
  dcBoard = "";
  dcSortField = ""; dcSortAsc = false;  // 切换模块重置排序
  $("dcModuleTabs").querySelectorAll(".tab").forEach(t => t.classList.remove("active"));
  e.target.classList.add("active");
  loadDatacenter();
});
$("dcRefresh").addEventListener("click", async () => {
  $("dcRefresh").disabled = true;
  try {
    const q = new URLSearchParams({module: dcModule, refresh: "1"});
    if (dcBoard) q.set("board", dcBoard);
    await api("/api/datacenter?" + q.toString());
    loadDatacenter();
  } finally { $("dcRefresh").disabled = false; }
});

/* ---------- 监控 ---------- */
function localDateStr() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,"0")}-${String(d.getDate()).padStart(2,"0")}`;
}
async function loadMonitor(autoScan) {
  try {
    const cfg = await api("/api/config");
    $("tradeBadge").textContent = cfg.trading_session ? "● 交易时段" : "○ 休市时段";
    $("tradeBadge").style.color = cfg.trading_session ? "var(--up)" : "var(--text2)";
    const wl = await api("/api/watchlist");
    wlTime = wl.updated_at || "--";
    poolAll = (wl.stocks || []).map(s => ({...s, asset: s.asset || (s.sources.includes("hot_etf") ? "etf" : "stock")}));
    renderPool();
    // 自动扫描状态（设置页可配）
    try {
      const s = await api("/api/settings");
      if (s.success) {
        const mon = s.monitor || {};
        $("tradeBadge").title = mon.auto_scan_enabled
          ? `自动扫描已开启：K线每${mon.kline_scan_interval||30}分钟 / 放量每${mon.volume_scan_interval||5}分钟 / 情绪共振每日收盘后`
          : "自动扫描未开启（可在设置页开启）";
      }
    } catch (e) { /* 非 admin 无法读取设置，忽略 */ }
    await loadSignals();
    localStorage.setItem("yt_seen_sig", String(lastSigCount));
    updateSigDot();
    if (autoScan) autoScanMonitor();   // 打开页面后立即跑一次扫描（带冷却，避免重复触发）
  } catch (e) { $("watchPool").innerHTML = `<div class="empty">加载失败: ${e.message}</div>`; }
}
async function loadSignals() {
  const today = localDateStr();
  const sg = await api(`/api/signals?limit=100&date=${today}`);
  sigAll = sg.data || [];
  sigDate = today;
  renderSignals();
}
const AUTO_SCAN_COOLDOWN = 60000;   // 自动扫描最小间隔（毫秒）：防止反复切页频繁请求
let lastAutoScanAt = 0;
let scanningNow = false;
async function runScan(silent) {
  if (scanningNow) return;
  scanningNow = true;
  $("scanBtn").disabled = true; $("scanBtn").textContent = "扫描中…";
  try {
    const res = await api("/api/scan", {method:"POST"});
    lastAutoScanAt = Date.now();
    const msg = res.msg || (res.hits ? `扫描完成：${res.scanned} 只，命中 ${res.hits.length} 个信号` : "完成");
    if (silent) showToast(msg); else alert(msg);
    if (res.hits && res.hits.length) {
      notifyUser("监控信号命中", `${res.hits.length} 个信号：` + res.hits.slice(0,5).map(h => `${h.name||h.code}(${h.code})`).join("、"));
    }
    await loadSignals();
  } catch (e) {
    if (silent) showToast("扫描失败: " + e.message); else alert("扫描失败: " + e.message);
  } finally {
    scanningNow = false;
    $("scanBtn").disabled = false; $("scanBtn").textContent = "执行扫描";
  }
}
function autoScanMonitor() {
  // 进入监控页立即执行一次扫描：需管理员、未在扫描中、且距上次自动扫描超过冷却时间
  if (!appUser || appUser.role !== "admin") return;
  if (scanningNow) return;
  if (Date.now() - lastAutoScanAt < AUTO_SCAN_COOLDOWN) return;
  runScan(true);
}
let onMonitorPage = false;
let lastSigCount = 0;
function updateSigDot() {
  const dot = $("monitorDot");
  if (!dot) return;
  const seen = +(localStorage.getItem("yt_seen_sig") || 0);
  dot.classList.toggle("show", !onMonitorPage && lastSigCount > seen);
}
function renderSigSummary() {
  const box = $("sigSummary");
  if (!box) return;
  const cnt = t => sigAll.filter(s => s.signal_type === t).length;
  const items = [
    ["今日信号", sigAll.length, "var(--text3)"],
    ["K线做多", cnt("1h_ma_long"), "var(--accent2)"],
    ["5分钟放量", cnt("volume_5m"), "#a78bfa"],
    ["情绪共振", cnt("resonance_daily"), "#fbbf24"],
  ];
  box.innerHTML = items.map(([l, v, c]) =>
    `<div class="kk-item" style="padding:10px 12px"><div class="kk-label">${l}</div><div class="kk-value" style="color:${c};font-size:18px">${v}</div></div>`
  ).join("");
}
function renderPool() {
  const data = poolAll.filter(s => poolTab === "all" || s.asset === poolTab);
  const rows = data.map(s => `<tr>
    <td class="code">${s.code}</td><td class="name">${s.name}</td>
    <td><span class="src-tag">${s.asset === "etf" ? "ETF" : "股票"}</span></td>
    <td><span style="color:var(--gold);font-weight:700">${s.score}</span></td>
    <td style="text-align:left">${(s.sources||[]).map(src => `<span class="src-tag">${srcName(src)}</span>`).join("")}</td>
    <td><button class="btn small" data-del-code="${s.code}" data-require-admin>移除</button></td>
  </tr>`).join("");
  $("watchPool").innerHTML = `<table><thead><tr><th style="text-align:left">代码</th><th style="text-align:left">名称</th><th>类型</th><th>评分</th><th style="text-align:left">来源</th><th style="text-align:left">操作</th></tr></thead><tbody>${rows || '<tr><td colspan="6" class="empty">暂无数据，点击右上角"刷新监控池"</td></tr>'}</tbody></table>`;
  $("poolDesc").textContent = `更新于 ${wlTime || "--"} · 共 ${poolAll.length} 只（股票 ${poolAll.filter(s=>s.asset==="stock").length} 只 / ETF ${poolAll.filter(s=>s.asset==="etf").length} 只）· 评分：问财/研报 2 分，热门资金/ETF/自定义 1 分`;
}
let wlTime = "";
let sigDate = "";
let lastSigData = [];
function renderSignals() {
  const data = sigAll.filter(s => sigTab === "all" || (sigTab === "kline" ? s.signal_type === "1h_ma_long" : sigTab === "volume" ? s.signal_type === "volume_5m" : s.signal_type === "resonance_daily"));
  lastSigData = data;
  const rows = data.map((s, idx) => {
    const isVol = s.signal_type === "volume_5m";
    const isRes = s.signal_type === "resonance_daily";
    const detail = isRes
      ? `净占比 ${s.main_ratio ?? "--"}% · 动量涨幅 ${s.momentum7 ?? "--"}%${s.entry_ref ? ` · 次日开盘参考 ${s.entry_ref}` : ""}${s.date ? ` · 信号日 ${s.date}` : ""}`
      : isVol ? `放量 ${s.volume_multiple}×` : `1h MA ${s.ma_1h}`;
    const typeLabel = isRes ? "情绪共振" : isVol ? "5分钟放量" : "K线做多";
    const typeCls = isRes ? "resonance" : isVol ? "volume" : "kline";
    const sigText = `${s.name||s.code}(${s.code}) ${typeLabel} ${s.date||s.created_at||""} 触发价${s.price??"--"} ${detail}`;
    return `<tr>
      <td style="color:var(--text2)">${isRes ? (s.date || s.created_at || "--") : (s.created_at||s.signal_time||"--")}</td>
      <td class="code">${s.code}</td>
      <td class="name">${s.name || "--"}</td>
      <td><span class="sig-type ${typeCls}">${typeLabel}</span></td>
      <td>${s.price ?? "--"}</td>
      <td style="color:var(--text2)">${detail}</td>
      <td style="text-align:center"><button class="btn small" data-sig-idx="${idx}">详情</button> <button class="btn small" data-sig-copy='${sigText.replace(/'/g,"")}' title="复制">📋</button></td>
    </tr>`;
  }).join("");
  lastSigCount = sigAll.length;
  renderSigSummary();
  updateSigDot();
  $("signalList").innerHTML = data.length ?
    `<div class="desc" style="margin-bottom:8px">📅 ${sigDate} 当日信号 ${data.length} 条</div>
     <table style="min-width:0"><thead><tr><th style="text-align:left">时间</th><th style="text-align:left">代码</th><th style="text-align:left">名称</th><th style="text-align:left">类型</th><th>触发价</th><th style="text-align:left">详情</th><th style="text-align:left">操作</th></tr></thead><tbody>${rows}</tbody></table>` :
    `<div class="empty">${sigDate ? "今日暂无信号记录" : "暂无信号记录"} · 自动扫描开启后盘中检测 K线做多 / 5分钟放量，收盘后检测情绪共振；也可点击右上角"执行扫描"（股票与 ETF 全覆盖）</div>`;
}
$("poolTabs").addEventListener("click", e => {
  if (!e.target.classList.contains("tab")) return;
  $("poolTabs").querySelectorAll(".tab").forEach(t => t.classList.remove("active"));
  e.target.classList.add("active");
  poolTab = e.target.dataset.tab;
  renderPool();
});
$("sigTabs").addEventListener("click", e => {
  if (!e.target.classList.contains("tab")) return;
  $("sigTabs").querySelectorAll(".tab").forEach(t => t.classList.remove("active"));
  e.target.classList.add("active");
  sigTab = e.target.dataset.sig;
  renderSignals();
});
$("wlRefresh").addEventListener("click", async () => {
  $("wlRefresh").disabled = true;
  try { await api("/api/watchlist?refresh=1"); await loadMonitor(); } finally { $("wlRefresh").disabled = false; }
});
$("scanBtn").addEventListener("click", () => runScan(false));
initNotifyBtn();

/* 监控页：信号详情/复制、监控池手动增删 */
$("signalList").addEventListener("click", e => {
  const copyBtn = e.target.closest("[data-sig-copy]");
  if (copyBtn) { copyText(copyBtn.dataset.sigCopy); return; }
  const btn = e.target.closest("[data-sig-idx]");
  if (!btn) return;
  const sig = lastSigData[+btn.dataset.sigIdx];
  if (!sig) return;
  const pairs = [
    ["代码/名称", `${sig.code || "--"} ${sig.name || ""}`],
    ["类型", sig.signal_type === "resonance_daily" ? "情绪共振" : sig.signal_type === "volume_5m" ? "5分钟放量" : "K线做多"],
    ["信号日", sig.date || sig.created_at || "--"],
    ["触发价", sig.price ?? "--"],
  ];
  if (sig.signal_type === "resonance_daily") {
    pairs.push(["净占比", `${sig.main_ratio ?? "--"}%`], ["动量涨幅", `${sig.momentum7 ?? "--"}%`],
      ["次日开盘参考", sig.entry_ref ?? "--"], ["前日最高", sig.prev_high ?? "--"]);
  } else if (sig.signal_type === "volume_5m") {
    pairs.push(["放量倍数", `${sig.volume_multiple}×`], ["K线时间", sig.kline_time || "--"]);
  } else {
    pairs.push(["1h MA", sig.ma_1h ?? "--"], ["K线时间", sig.kline_time || "--"]);
  }
  openModal(`信号详情 · ${sig.code}`, pairs);
});
$("watchPool").addEventListener("click", async e => {
  const btn = e.target.closest("[data-del-code]");
  if (!btn) return;
  const code = btn.dataset.delCode;
  if (!(await uiConfirm(`确定从监控池移除 ${code} ？`, { okText: "移除", danger: true }))) return;
  try {
    const res = await api("/api/watchlist/manual", {method:"DELETE", headers:{"Content-Type":"application/json"}, body: JSON.stringify({code})});
    showToast(res.msg || "已移除");
    await loadMonitor();
  } catch (err) { showToast("移除失败: " + err.message); }
});
$("poolAddBtn").addEventListener("click", async () => {
  const code = $("poolAddCode").value.trim();
  const name = $("poolAddName").value.trim();
  if (!code) { showToast("请输入代码"); return; }
  try {
    const res = await api("/api/watchlist/manual", {method:"POST", headers:{"Content-Type":"application/json"}, body: JSON.stringify({code, name})});
    showToast(res.msg || "已添加");
    $("poolAddCode").value = ""; $("poolAddName").value = "";
    await loadMonitor();
  } catch (err) { showToast("添加失败: " + err.message); }
});

