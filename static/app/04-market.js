/* ==========================================================================
 * 游龙 Agent · 前端模块 04 · ETF 行情 / 美股 ETF / 设置页
 * 由 static/index.html 的内联脚本按域拆分而来；加载顺序敏感，请勿调整顺序。
 * ========================================================================== */
/* ---------- ETF 行情 ---------- */
const ETF_COLS = [
  {key:"idx", label:"#", fmt:(v,i)=>i+1},
  {key:"code", label:"代码", cls:"code"},
  {key:"name", label:"名称", cls:"name"},
  {key:"price", label:"最新", fmt:v=>Number(v).toFixed(3)},
  {key:"change_percent", label:"涨幅%", fmt:v=>badge(v)},
  {key:"turnover_rate", label:"换手%", fmt:v=>Number(v).toFixed(2)+"%"},
  {key:"volume_ratio", label:"量比", fmt:v=>Number(v).toFixed(2)},
  {key:"range_pct", label:"振幅%", fmt:v=>Number(v).toFixed(2)+"%"},
  {key:"wb_ratio", label:"委比%", fmt:v=>fmtPct(v,true), c:v=>cls(v)},
  {key:"main_net_flow_wan", label:"主力净流入(万)", fmt:(v, i, all)=>flowCell(v*10000, Math.max(...all.map(r=>Math.abs(r.main_net_flow||0)),1))},
  {key:"main_inflow_rate", label:"主力净占比%", fmt:v=>fmtPct(v,true), c:v=>cls(v)},
  {key:"total_market_cap", label:"总市值(亿)", fmt:v=>Number(v).toFixed(1)},
];
function buildEtfHead() {
  $("etfHead").innerHTML = ETF_COLS.map(c => `<th data-k="${c.key}" class="${sortField===c.key?(sortAsc?"sort-asc":"sort-desc"):""}">${c.label}</th>`).join("");
  $("etfHead").querySelectorAll("th").forEach(th => th.addEventListener("click", () => {
    const k = th.dataset.k;
    if (sortField === k) sortAsc = !sortAsc; else { sortField = k; sortAsc = false; }
    renderEtf();
  }));
}
function filteredEtf() {
  const ch = $("fChange").value, fl = $("fFlow").value, q = $("fSearch").value.trim().toLowerCase();
  return etfData.filter(r => {
    if (ch === "up" && r.change_percent <= 0) return false;
    if (ch === "down" && r.change_percent >= 0) return false;
    if (fl === "in" && r.main_net_flow <= 0) return false;
    if (fl === "out" && r.main_net_flow >= 0) return false;
    if (q && !r.code.toLowerCase().includes(q) && !r.name.toLowerCase().includes(q)) return false;
    return true;
  });
}
/* 全量渲染：300~500 行一次铺满 DOM 在手机上也可接受（筛选已加 200ms 防抖，不再逐键重绘），
   原先的「加载更多」要多点一次、反而增加摩擦，已移除。 */
function renderEtf() {
  const all = filteredEtf().sort((a,b) => {
    const av = a[sortField] ?? 0, bv = b[sortField] ?? 0;
    return sortAsc ? av - bv : bv - av;
  });
  const data = all;
  $("etfBody").innerHTML = data.length === 0 ? `<tr><td colspan="${ETF_COLS.length}" class="empty">暂无数据</td></tr>` :
    data.map((r,i) => `<tr class="${r.change_percent > 5 ? "row-hot":""}">${ETF_COLS.map(c =>
      `<td data-label="${c.label}" class="${c.cls||""}">${c.fmt ? c.fmt(r[c.key], i, data) : (r[c.key] ?? "--")}</td>`).join("")}</tr>`).join("");
  buildEtfHead();
}
async function loadEtf() {
  setDot("etfDot", "etfStatus", true, "加载中…");
  try {
    const res = await api("/api/etf-data?limit=300");
    // 后端把取数异常转成 success:false + 可读 msg（而非 HTTP 500），
    // 这里直接透出 msg，避免用户只看到笼统的「加载失败」而无从定位。
    if (!res.success) {
      etfData = [];
      renderEtf();
      setDot("etfDot", "etfStatus", false, res.msg || "加载失败", true);
      return;
    }
    etfData = res.data || [];
    renderEtf();
    // flow_ready=false 表示盘前东财无当日资金流（非故障），单独提示以免误判
    setDot("etfDot", "etfStatus", false,
      res.flow_ready === false
        ? `已加载 ${etfData.length} 只 ETF · 资金流待开盘`
        : `已加载 ${etfData.length} 只 ETF`);
  } catch (e) {
    setDot("etfDot", "etfStatus", false, "加载失败：" + (e && e.message ? e.message : e), true);
  }
}
function setDot(dotId, txtId, loading, text, error) {
  const d = $(dotId), t = $(txtId);
  d.className = "status-dot" + (loading ? " loading" : error ? " error" : "");
  t.textContent = text;
}
$("etfRefresh").addEventListener("click", loadEtf);
/* 防抖：搜索框 200ms（逐键输入场景），下拉框 0ms（值一变就该重绘，但仍走同一入口便于将来调参）。
   旧实现三个控件裸绑 renderEtf，每敲一个字符就全量重建 300 行 DOM。 */
$("fSearch").addEventListener("input", debounce(renderEtf, 200));
["fChange","fFlow"].forEach(id => $(id).addEventListener("input", debounce(renderEtf, 0)));
$("etfExport").addEventListener("click", () => {
  const data = filteredEtf();
  const headers = ["代码","名称","最新","涨幅%","换手%","量比","振幅%","委比%","主力净流入(万)","主力净占比%","总市值(亿)"];
  const rows = data.map(r => [r.code, r.name, r.price, r.change_percent, r.turnover_rate, r.volume_ratio, r.range_pct, r.wb_ratio, r.main_net_flow_wan, r.main_inflow_rate, r.total_market_cap]);
  const csv = [headers, ...rows].map(r => r.join(",")).join("\n");
  const blob = new Blob(["\ufeff" + csv], {type:"text/csv;charset=utf-8;"});
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = `etf_${new Date().toISOString().slice(0,10)}.csv`;
  a.click();
});

/* ---------- 美股 ETF ---------- */
let usEtfData = [], usSortField = "change_percent", usSortAsc = false;
const USETF_COLS = [
  {key:"idx", label:"#", fmt:(v,i)=>i+1},
  {key:"code", label:"代码", cls:"code"},
  {key:"name", label:"名称", cls:"name"},
  {key:"category", label:"类别"},
  {key:"price", label:"最新", fmt:v=>Number(v).toFixed(2)},
  {key:"change_percent", label:"涨幅%", fmt:v=>badge(v)},
  {key:"change", label:"涨跌额", fmt:v=>(v>0?"+":"")+Number(v).toFixed(2), c:v=>cls(v)},
  {key:"amount_wan", label:"成交额", fmt:v=>fmtWan(v)},
  {key:"volume_hand", label:"成交量", fmt:v=>fmtWan(v)},
  {key:"amplitude", label:"振幅%", fmt:v=>Number(v).toFixed(2)+"%"},
  {key:"volume_ratio", label:"量比", fmt:v=>Number(v).toFixed(2)},
];
function buildUsEtfHead() {
  $("usetfHead").innerHTML = USETF_COLS.map(c => `<th data-k="${c.key}" class="${usSortField===c.key?(usSortAsc?"sort-asc":"sort-desc"):""}">${c.label}</th>`).join("");
  $("usetfHead").querySelectorAll("th").forEach(th => th.addEventListener("click", () => {
    const k = th.dataset.k;
    if (usSortField === k) usSortAsc = !usSortAsc; else { usSortField = k; usSortAsc = false; }
    renderUsEtf();
  }));
}
function filteredUsEtf() {
  const ch = $("ufChange").value, q = $("ufSearch").value.trim().toLowerCase();
  return usEtfData.filter(r => {
    if (ch === "up" && r.change_percent <= 0) return false;
    if (ch === "down" && r.change_percent >= 0) return false;
    if (q && !r.code.toLowerCase().includes(q) && !r.name.toLowerCase().includes(q)) return false;
    return true;
  });
}
function renderUsEtf() {
  const data = filteredUsEtf().sort((a,b) => {
    const av = a[usSortField] ?? 0, bv = b[usSortField] ?? 0;
    return usSortAsc ? av - bv : bv - av;
  });
  $("usetfBody").innerHTML = data.length === 0 ? '<tr><td colspan="12" class="empty">暂无数据</td></tr>' :
    data.map((r,i) => `<tr>${USETF_COLS.map(c =>
      `<td class="${c.cls||""}">${c.fmt ? c.fmt(r[c.key], i, data) : (r[c.key] ?? "--")}</td>`).join("")}</tr>`).join("");
  buildUsEtfHead();
}
async function loadUsEtf() {
  setDot("usetfDot", "usetfStatus", true, "加载中…");
  try {
    const res = await api("/api/us-etf-data");
    usEtfData = res.data || [];
    renderUsEtf();
    setDot("usetfDot", "usetfStatus", false, `已加载 ${usEtfData.length} 只美股 ETF`);
  } catch (e) { setDot("usetfDot", "usetfStatus", false, "加载失败", true); }
}
$("usetfRefresh").addEventListener("click", loadUsEtf);
$("ufChange").addEventListener("input", debounce(renderUsEtf, 0));
$("ufSearch").addEventListener("input", debounce(renderUsEtf, 200));
$("usetfExport").addEventListener("click", () => {
  const data = filteredUsEtf();
  const headers = ["代码","名称","类别","最新","涨幅%","涨跌额","成交额","成交量","振幅%","量比"];
  const rows = data.map(r => [r.code, r.name, r.category, r.price, r.change_percent, r.change, r.amount_wan, r.volume_hand, r.amplitude, r.volume_ratio]);
  const csv = [headers, ...rows].map(r => r.join(",")).join("\n");
  const blob = new Blob(["\ufeff" + csv], {type:"text/csv;charset=utf-8;"});
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = `us_etf_${new Date().toISOString().slice(0,10)}.csv`;
  a.click();
});

/* ---------- 设置 ---------- */
function renderUserTable(users) {
  const me = appUser ? appUser.username : "";
  $("userTableWrap").innerHTML = `<table><thead><tr><th>用户名</th><th>角色</th><th>操作</th></tr></thead><tbody>` +
    (users.length ? users.map(u => `<tr>
      <td>${u.username}${u.username === me ? ' <span class="chip" style="color:var(--accent)">当前账号</span>' : ""}</td>
      <td>${u.role === "admin" ? "管理员" : "访客"}</td>
      <td style="white-space:nowrap"><button class="btn" onclick="editUser('${u.username}')">编辑</button>
          <button class="btn" style="color:var(--down)" onclick="delUser('${u.username}')">删除</button></td>
    </tr>`).join("") : '<tr><td colspan="3" class="empty">暂无用户</td></tr>') + `</tbody></table>`;
}
function editUser(username) {
  api("/api/settings/users").then(res => {
    const u = (res.users || []).find(x => x.username === username);
    if (!u) return;
    $("uName").value = u.username;
    $("uRole").value = u.role;
    $("uPass").value = "";
    $("uPass").placeholder = "留空=不修改密码";
    $("uName").focus();
  }).catch(() => {});
}
async function saveUser() {
  const username = $("uName").value.trim(), password = $("uPass").value, role = $("uRole").value;
  if (!username) { alert("请输入用户名"); return; }
  try {
    const res = await api("/api/settings/users", { method: "POST", headers: {"Content-Type":"application/json"}, body: JSON.stringify({username, password, role}) });
    if (res.success) { alert(res.msg); $("uPass").value = ""; renderUserTable(res.users); }
    else alert(res.msg || "保存失败");
  } catch (e) { alert("保存失败"); }
}
async function delUser(username) {
  if (!(await uiConfirm(`确定删除用户「${username}」？`, { okText: "删除", danger: true }))) return;
  try {
    const res = await api("/api/settings/users/" + encodeURIComponent(username), { method: "DELETE" });
    if (res.success) { alert(res.msg); renderUserTable(res.users); }
    else alert(res.msg || "删除失败");
  } catch (e) { alert("删除失败"); }
}
async function loadSettings() {
  try {
    const res = await api("/api/settings");
    if (!res.success) return;
    const llm = res.llm || {};
    $("setApiKey").placeholder = llm.has_api_key ? "已配置（留空不修改）" : "未配置，输入 Key";
    $("setApiKey").value = "";
    $("setModel").value = llm.model || "";
    $("setBaseUrl").value = llm.base_url || "";
    $("setTimeout").value = llm.timeout ?? "";
    $("setTemp").value = llm.temperature ?? "";
    $("setMaxTokens").value = llm.max_tokens ?? "";
    $("llmStatus").textContent = llm.has_api_key ? `✅ 已配置 · ${llm.model}` : "⚠️ 未配置（当前为规则直出）";
    $("llmStatus").style.color = llm.has_api_key ? "var(--up)" : "var(--gold)";
    $("llmStatus").style.borderColor = llm.has_api_key ? "var(--up)" : "var(--gold)";
    const mon = res.monitor || {};
    $("mQuestion").value = mon.wencai_question || "";
    $("mQuestionLoose").value = mon.wencai_question_loose || "";
    $("mTopN").value = mon.wencai_top_n ?? "";
    $("mMaxStocks").value = mon.watchlist_max ?? "";
    $("mMaPeriod").value = mon.kline_ma_period ?? "";
    $("mVolumeMultiple").value = mon.volume_min_multiple ?? "";
    $("mKlineInterval").value = mon.kline_scan_interval ?? "";
    $("mVolInterval").value = mon.volume_scan_interval ?? "";
    $("mResP75").value = mon.resonance_p75 ?? "";
    $("mResMinRatio").value = mon.resonance_min_ratio ?? "";
    $("mResBreakoutMode").value = mon.resonance_breakout_mode || "high";
    $("mResMomentumDays").value = mon.resonance_momentum_days ?? "";
    $("mResMomentumMin").value = mon.resonance_momentum_min ?? "";
    $("mResVolumeEnabled").checked = !!mon.resonance_volume_enabled;
    $("mResVolumeMultiple").value = mon.resonance_volume_multiple ?? "";
    $("mResMa20Enabled").checked = !!mon.resonance_ma20_enabled;
    $("mResMa20Mode").value = mon.resonance_ma20_mode || "rising";
    $("mResWeakDays").value = mon.resonance_weak_days ?? "";
    $("mResStopLoss").value = mon.resonance_stop_loss ?? "";
    $("mResWeakUseP75").checked = mon.resonance_weak_use_p75 !== false;
    $("mResWeakPct").value = mon.resonance_weak_pct ?? "";
    $("mAutoScan").checked = !!mon.auto_scan_enabled;
    updateResSummary();
    const rp = res.review_prompts || {};
    $("rpSystem").value = rp.system_prompt || "";
    $("rpUser").value = rp.user_prompt || "";
    renderUserTable(res.users || []);
    loadLogs();
  } catch (e) { /* 非 admin 或未登录：静默 */ }
}

/* 共振策略实时摘要：随输入即时更新，方便直观理解当前生效条件 */
function updateResSummary() {
  const el = $("mResSummary");
  if (!el) return;
  const p75 = $("mResP75").value || 75;
  const minRatio = $("mResMinRatio").value || 5;
  const mode = $("mResBreakoutMode").value;
  const modeTxt = mode === "both" ? "穿头破脚（高>前高 且 低<前低）" : "仅穿头（高>前高）";
  const days = $("mResMomentumDays").value || 14;
  const momMin = $("mResMomentumMin").value || 0;
  const volOn = $("mResVolumeEnabled").checked;
  const volMult = $("mResVolumeMultiple").value || 0.8;
  const maOn = $("mResMa20Enabled").checked;
  const maMode = $("mResMa20Mode").value === "above" ? "收盘站上20日线" : "20日线方向向上";
  const stop = $("mResStopLoss").value || 5;
  const weakDays = $("mResWeakDays").value || 2;
  const weakP75 = $("mResWeakUseP75").checked;
  const weakPct = $("mResWeakPct").value || 5;
  const buy = [
    `净占比 ≥ 历史P${p75}（保底 ${minRatio}%）`,
    modeTxt,
    `${days}日涨幅 > ${momMin}%`,
  ];
  if (volOn) buy.push(`放量（量 ≥ 5日均量×${volMult}）`);
  if (maOn) buy.push(maMode);
  const sell = [`硬止损 -${stop}%`, `情绪转弱连续${weakDays}日（净流入<0 且 净占比 < ${weakP75 ? "-历史分位" : "-" + weakPct + "%"}）`];
  el.innerHTML = `<strong style="color:var(--accent)">当前策略：</strong>买入＝${buy.join(" ＋ ")}；卖出＝${sell.join(" 或 ")}`;
}

/* 恢复共振策略默认参数（与后端 _strategy_params 默认值一致） */
function resetResStrategy() {
  $("mResP75").value = 75;
  $("mResMinRatio").value = 5;
  $("mResBreakoutMode").value = "high";
  $("mResMomentumDays").value = 14;
  $("mResMomentumMin").value = 0;
  $("mResVolumeEnabled").checked = false;
  $("mResVolumeMultiple").value = 0.8;
  $("mResMa20Enabled").checked = false;
  $("mResMa20Mode").value = "rising";
  $("mResWeakDays").value = 2;
  $("mResStopLoss").value = 5;
  $("mResWeakUseP75").checked = true;
  $("mResWeakPct").value = 5;
  updateResSummary();
}
$("mResReset") && $("mResReset").addEventListener("click", resetResStrategy);
["mResP75","mResMinRatio","mResBreakoutMode","mResMomentumDays","mResMomentumMin",
 "mResVolumeEnabled","mResVolumeMultiple","mResMa20Enabled","mResMa20Mode",
 "mResWeakDays","mResStopLoss","mResWeakUseP75","mResWeakPct"].forEach(id => {
  const f = $(id);
  if (f) f.addEventListener("change", updateResSummary);
  if (f && (f.tagName === "INPUT" && f.type !== "checkbox")) f.addEventListener("input", updateResSummary);
});
async function saveMonitor() {
  const payload = {
    wencai_question: $("mQuestion").value,
    wencai_question_loose: $("mQuestionLoose").value,
    wencai_top_n: $("mTopN").value,
    watchlist_max: $("mMaxStocks").value,
    kline_ma_period: $("mMaPeriod").value,
    volume_min_multiple: $("mVolumeMultiple").value,
    kline_scan_interval: $("mKlineInterval").value,
    volume_scan_interval: $("mVolInterval").value,
    resonance_p75: $("mResP75").value,
    resonance_min_ratio: $("mResMinRatio").value,
    resonance_breakout_mode: $("mResBreakoutMode").value,
    resonance_momentum_days: $("mResMomentumDays").value,
    resonance_momentum_min: $("mResMomentumMin").value,
    resonance_volume_enabled: $("mResVolumeEnabled").checked ? "true" : "false",
    resonance_volume_multiple: $("mResVolumeMultiple").value,
    resonance_ma20_enabled: $("mResMa20Enabled").checked ? "true" : "false",
    resonance_ma20_mode: $("mResMa20Mode").value,
    resonance_weak_days: $("mResWeakDays").value,
    resonance_stop_loss: $("mResStopLoss").value,
    resonance_weak_use_p75: $("mResWeakUseP75").checked ? "true" : "false",
    resonance_weak_pct: $("mResWeakPct").value,
    auto_scan_enabled: $("mAutoScan").checked ? "true" : "false",
  };
  try {
    const res = await api("/api/settings/monitor", { method: "POST", headers: {"Content-Type":"application/json"}, body: JSON.stringify(payload) });
    if (res.success) {
      alert(res.msg);
      _btStatsCache = {};   // 策略参数变更后清空本页回测缓存，下次按新参数重算
    } else alert(res.msg || "保存失败");
  } catch (e) { alert("保存失败"); }
}
async function loadLogs() {
  try {
    const res = await api("/api/logs?lines=120");
    $("logsView").textContent = res.log || "（暂无日志）";
  } catch (e) { $("logsView").textContent = "读取日志失败: " + e.message; }
}
$("logsRefresh") && $("logsRefresh").addEventListener("click", loadLogs);
$("rpSave").addEventListener("click", async () => {
  try {
    const res = await api("/api/settings/review", {method:"POST", headers:{"Content-Type":"application/json"},
      body: JSON.stringify({system_prompt: $("rpSystem").value, user_prompt: $("rpUser").value})});
    alert(res.msg || "已保存");
  } catch (e) { alert("保存失败: " + e.message); }
});
$("rpReset").addEventListener("click", async () => {
  if (!(await uiConfirm("确定恢复内置模板（清空自定义提示词）？", { okText: "恢复" }))) return;
  $("rpSystem").value = ""; $("rpUser").value = "";
  try {
    const res = await api("/api/settings/review", {method:"POST", headers:{"Content-Type":"application/json"},
      body: JSON.stringify({system_prompt: "", user_prompt: ""})});
    alert(res.msg || "已恢复默认");
  } catch (e) { alert("操作失败: " + e.message); }
});
async function saveLlm() {
  const payload = {
    api_key: $("setApiKey").value, model: $("setModel").value, base_url: $("setBaseUrl").value,
    timeout: $("setTimeout").value, temperature: $("setTemp").value, max_tokens: $("setMaxTokens").value,
  };
  try {
    const res = await api("/api/settings/llm", { method: "POST", headers: {"Content-Type":"application/json"}, body: JSON.stringify(payload) });
    if (res.success) {
      $("setApiKey").value = "";
      $("setApiKey").placeholder = res.llm.has_api_key ? "已配置（留空不修改）" : "未配置，输入 Key";
      $("llmStatus").textContent = res.llm.has_api_key ? `✅ 已配置 · ${res.llm.model}` : "⚠️ 未配置";
      $("llmStatus").style.color = res.llm.has_api_key ? "var(--up)" : "var(--gold)";
      $("llmBadge").textContent = res.llm.has_api_key ? "⚡ AI 模型已连接" : "规则模式（未配置 Key）";
      $("llmBadge").style.color = res.llm.has_api_key ? "var(--down)" : "var(--gold)";
      alert("LLM 配置已保存，即时生效");
    } else alert(res.msg || "保存失败");
  } catch (e) { alert("保存失败"); }
}
async function testLlm() {
  $("llmStatus").textContent = "⏳ 测试中…";
  try {
    const res = await api("/api/settings/llm/test", { method: "POST" });
    if (res.success) { $("llmStatus").textContent = "✅ 连接成功：" + (res.reply || ""); $("llmStatus").style.color = "var(--up)"; }
    else { $("llmStatus").textContent = "❌ " + (res.msg || "连接失败"); $("llmStatus").style.color = "var(--down)"; }
  } catch (e) { $("llmStatus").textContent = "❌ 连接失败"; $("llmStatus").style.color = "var(--down)"; }
}
$("settingsRefresh") && $("settingsRefresh").addEventListener("click", loadSettings);
$("llmSave") && $("llmSave").addEventListener("click", saveLlm);
$("llmTest") && $("llmTest").addEventListener("click", testLlm);
$("uSave") && $("uSave").addEventListener("click", saveUser);
$("monitorSave") && $("monitorSave").addEventListener("click", saveMonitor);

