/* ==========================================================================
 * 游龙 Agent · 前端模块 08 · 财经简报 / 策略回测 / 策略统计
 * 由 static/index.html 的内联脚本按域拆分而来；加载顺序敏感，请勿调整顺序。
 * ========================================================================== */
/* ---------- 财经简报 ---------- */
/* 轻量 Markdown 渲染（标题/加粗/斜体/列表/引用/分隔线/行内代码/链接） */
function mdRender(src) {
  if (!src) return "";
  const esc = s => s.replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;");
  let lines = String(src).replace(/\r\n/g,"\n").split("\n");
  let out = [], inUl = false, inOl = false, inBlock = false;
  const closeUl = () => { if (inUl) { out.push("</ul>"); inUl = false; } };
  const closeOl = () => { if (inOl) { out.push("</ol>"); inOl = false; } };
  const closeB = () => { if (inBlock) { out.push("</blockquote>"); inBlock = false; } };
  const inline = s => esc(s)
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/\*([^*]+)\*/g, "<em>$1</em>")
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
  for (let raw of lines) {
    const line = raw.replace(/\s+$/,"");
    if (!line.trim()) { closeUl(); closeOl(); closeB(); out.push(""); continue; }
    // 标题
    let m = line.match(/^(#{1,4})\s+(.*)$/);
    if (m) { closeUl(); closeOl(); closeB();
      const lv = m[1].length;
      out.push(lv === 1 ? `<h1>${inline(m[2])}</h1>` : lv === 2 ? `<h2>${inline(m[2])}</h2>` : `<h3>${inline(m[2])}</h3>`);
      continue; }
    if (/^---+\s*$/.test(line)) { closeUl(); closeOl(); closeB(); out.push("<hr>"); continue; }
    if (/^> ?(.*)$/.test(line)) {
      closeUl(); closeOl();
      if (!inBlock) { out.push("<blockquote>"); inBlock = true; }
      out.push(`<div>${inline(line.replace(/^> ?/,""))}</div>`); continue;
    }
    // 列表
    m = line.match(/^[-*]\s+(.*)$/);
    if (m) { closeOl(); closeB();
      if (!inUl) { out.push("<ul>"); inUl = true; }
      out.push(`<li>${inline(m[1])}</li>`); continue; }
    m = line.match(/^\d+[.、)]\s+(.*)$/);
    if (m) { closeUl(); closeB();
      if (!inOl) { out.push("<ol>"); inOl = true; }
      out.push(`<li>${inline(m[1])}</li>`); continue; }
    // 普通段落
    closeUl(); closeOl(); closeB();
    out.push(`<p>${inline(line)}</p>`);
  }
  closeUl(); closeOl(); closeB();
  return out.join("\n");
}
/* 涨红跌绿标注：为正文中数字+%的行情数据着色 */
function colorizeUpDown(el) {
  if (!el) return;
  const walk = node => {
    if (node.nodeType === 3) {
      const t = node.nodeValue;
      if (/[+-]?\d+(\.\d+)?%/.test(t)) {
        const span = document.createElement("span");
        span.innerHTML = t.replace(/([+-]\d+(?:\.\d+)?%)/g, (mm, p) => {
          const v = parseFloat(p);
          return `<span class="${v > 0 ? "up" : v < 0 ? "down" : ""}">${p}</span>`;
        });
        node.parentNode.replaceChild(span, node);
      }
    } else if (node.nodeType === 1 && !["SCRIPT","STYLE","CODE"].includes(node.tagName)) {
      [...node.childNodes].forEach(walk);
    }
  };
  [...el.childNodes].forEach(walk);
}
async function loadNews() {
  try {
    const res = await api("/api/news?limit=20");
    const items = res.data || [];
    $("newsList").innerHTML = items.length === 0 ? '<div class="empty">暂无新闻</div>' :
      items.map(n => `<div class="news-item">
        <div class="nt"><span class="tag">${escapeHtml(n.source)}</span>${escapeHtml(n.title||n.content)}</div>
        <div class="nc">${escapeHtml(n.content)}</div>
        <div class="nm">${escapeHtml(n.time)}${n.subjects ? " · 话题：" + escapeHtml(n.subjects) : ""}</div>
      </div>`).join("");
  } catch (e) { $("newsList").innerHTML = `<div class="empty">加载失败: ${escapeHtml(e.message)}</div>`; }
}
$("newsRefresh").addEventListener("click", loadNews);
let lastArticle = "";
async function generateReview() {
  $("reviewBox").style.display = "block";
  $("reviewMeta").textContent = "正在采集今日行情与新闻数据，AI 撰稿中，约需 10-30 秒…";
  $("reviewContent").innerHTML = '<div class="empty">⏳ AI 正在研读行情数据，奋笔疾书…</div>';
  $("reviewBtn").disabled = true;
  try {
    const style = $("reviewStyle") ? $("reviewStyle").value : "professional";
    const res = await api(`/api/agent/market-review?style=${encodeURIComponent(style)}`, {method:"POST"}).catch(()=>null);
    if (res && res.success && res.article) {
      $("reviewTitle").textContent = "📝 " + (res.title || "每日行情总结");
      $("reviewMeta").textContent = `✍️ ${res.source || "AI"} · 数据截至 ${res.updated_at || ""} · 涨红跌绿`;
      $("reviewContent").innerHTML = mdRender(res.article);
      colorizeUpDown($("reviewContent"));
      lastArticle = res.article;
    } else {
      $("reviewContent").innerHTML = `<div class="empty">生成失败：${(res && res.msg) || "请稍后重试"}</div>`;
    }
  } catch (e) {
    $("reviewContent").innerHTML = `<div class="empty">生成失败: ${e.message}</div>`;
  } finally { $("reviewBtn").disabled = false; }
}
$("reviewBtn").addEventListener("click", generateReview);
$("reviewRegen").addEventListener("click", generateReview);
$("reviewCopy").addEventListener("click", () => {
  if (!lastArticle) { showToast("请先生成内容"); return; }
  copyText(lastArticle);
});
$("briefBtn").addEventListener("click", async () => {
  $("briefBox").style.display = "block";
  $("briefContent").textContent = "AI 正在分析今日财经数据并生成简报，请稍候…";
  $("briefBtn").disabled = true;
  try {
    const news = await api("/api/news?limit=15");
    const items = news.data || [];
    const ctx = items.map(n => `[${n.time} ${n.source}] ${(n.content||n.title||"").slice(0,200)}`).join("\n");
    const hot = await api("/api/hot-money?top=8");
    const hmText = (hot.stocks||[]).slice(0,5).map(s => `${s.name}(${s.code}) 主力净流入${fmtWan(s.main_net_flow)}`).join("；");
    const res2 = await api("/api/agent/brief", {method:"POST", headers:{"Content-Type":"application/json"}, body: JSON.stringify({news: ctx.slice(0,6000), hot_money: hmText})}).catch(()=>null);
    if (res2 && res2.success && res2.brief) {
      $("briefContent").textContent = res2.brief;
    } else {
      const res = await api("/api/agent/chat", {method:"POST", headers:{"Content-Type":"application/json"}, body: JSON.stringify({question:"请生成今日财经简报", session_id:"brief"})});
      $("briefContent").textContent = res.success ? res.answer : "未配置大模型 Key，可在 .env 中配置 ARK_API_KEY 启用 AI 简报生成。";
    }
  } catch (e) {
    $("briefContent").textContent = "生成失败: " + e.message;
  } finally { $("briefBtn").disabled = false; }
});

/* ---------- 策略回测 ---------- */
let btChart = null;
function loadBacktest() {
  const last = localStorage.getItem("bt_last_code") || "";
  if (last && !$("btCode").value) $("btCode").value = last;
}
$("btRun").addEventListener("click", runBacktest);
$("btCode").addEventListener("keydown", e => { if (e.key === "Enter" && !e.isComposing) runBacktest(); });
async function runBacktest() {
  const code = $("btCode").value.trim();
  if (!code) { showToast("请输入代码"); return; }
  localStorage.setItem("bt_last_code", code);
  const start = $("btStart").value || "";
  $("btRun").disabled = true; $("btRun").textContent = "回测中…";
  $("btEmpty").style.display = "none";
  $("btResult").style.display = "block";
  $("btTableWrap").innerHTML = skeletonRows(5, 8);
  try {
    const res = await api(`/api/backtest?code=${encodeURIComponent(code)}&start=${encodeURIComponent(start)}`);
    if (!res.success) throw new Error(res.msg || "回测失败");
    if (res.error) {
      $("btTableWrap").innerHTML = `<div class="empty">${res.error}</div>`;
      $("btMeta").textContent = ""; $("btSummary").innerHTML = ""; $("btOpen").textContent = "";
      if (btChart) { btChart.dispose(); btChart = null; }
      return;
    }
    const s = res.summary || {};
    const trades = res.trades || [];
    $("btTitle").textContent = `回测结果 · ${code}`;
    $("btMeta").textContent = trades.length
      ? `区间 ${trades[0].buy_date || "--"} ~ ${trades[trades.length-1].sell_date || "--"} · ${s.period_days || 0} 天 · 本金 ${Number(s.initial_capital || 100000).toLocaleString()} 元 · 每笔 ${Number(s.position_size || 10000).toLocaleString()} 元`
      : "数据不足";
    $("btSummary").innerHTML = [
      ["交易次数", s.trades ?? "--"],
      ["胜率(赢/亏)", s.win_rate != null ? `${s.win_rate}%（${s.wins}赢/${s.losses}亏）` : "--"],
      ["总收益率", s.total_return_pct != null ? (s.total_return_pct >= 0 ? "+" : "") + s.total_return_pct + "%" : "--"],
      ["累计盈亏(元)", s.total_profit_amount != null ? (s.total_profit_amount >= 0 ? "+" : "") + Number(s.total_profit_amount).toLocaleString() : "--"],
      ["年化收益", s.annual_return_pct != null ? (s.annual_return_pct >= 0 ? "+" : "") + s.annual_return_pct + "%" : "--"],
      ["最大回撤", s.max_drawdown_pct != null ? "-" + s.max_drawdown_pct + "%" : "--"],
      ["平均持仓(天)", s.avg_hold_days ?? "--"],
      ["平均每笔收益", s.avg_return_pct != null ? (s.avg_return_pct >= 0 ? "+" : "") + s.avg_return_pct + "%" : "--"],
      ["最大单笔盈利", s.max_win_pct != null ? "+" + s.max_win_pct + "%" : "--"],
      ["最大单笔亏损", s.max_loss_pct != null ? s.max_loss_pct + "%" : "--"],
      ["每笔仓位", s.position_size != null ? Number(s.position_size).toLocaleString() + " 元" : "--"],
      ["期末资金", s.final_capital != null ? Number(s.final_capital).toLocaleString() : "--"],
    ].map(([l, v]) => `<div class="kk-item"><div class="kk-label">${l}</div><div class="kk-value" style="font-size:17px">${v}</div></div>`).join("");
    if (typeof echarts !== "undefined") { if (btChart) btChart.dispose(); btChart = null; }
    const eq = res.equity || [];
    if (typeof echarts !== "undefined" && eq.length) {
      btChart = echarts.init($("btChart"));
      _trackChart(btChart);
      const _c2 = chartColors();
      btChart.setOption(Object.assign({
        tooltip: { trigger: "axis" }, grid: { left: 70, right: 20, top: 20, bottom: 30 },
        xAxis: { type: "category", data: eq.map(p => p.x), axisLabel: { color: _c2.axis, fontSize: 10 } },
        yAxis: { type: "value", scale: true, axisLabel: { color: _c2.axis, fontSize: 10 }, splitLine: { lineStyle: { color: _c2.split } } },
        series: [{ name: "资金", type: "line", data: eq.map(p => p.y), smooth: true, symbol: "circle", symbolSize: 5,
          lineStyle: { color: _c2.accent, width: 2 }, itemStyle: { color: _c2.accent } }],
      }, chartTouchBase()));
    } else { $("btChart").innerHTML = ""; }
    $("btTableWrap").innerHTML = trades.length
      ? `<table><thead><tr><th>#</th><th>信号日</th><th>买入日</th><th>买入价</th><th>卖出日</th><th>卖出价</th><th>收益</th><th>盈亏(元)</th><th>持仓(天)</th><th>原因</th><th>期末资金</th></tr></thead><tbody>` +
        trades.map(t => `<tr>
          <td style="color:var(--text2)">${t.idx != null ? t.idx : ""}</td>
          <td style="color:var(--text2)">${t.buy_signal_date || "--"}</td><td>${t.buy_date || "--"}</td><td>${t.buy_price ?? "--"}</td>
          <td>${t.sell_date || "--"}</td><td>${t.sell_price ?? "--"}</td>
          <td style="color:${t.return_pct >= 0 ? "var(--up)" : "var(--down)"}">${t.return_pct >= 0 ? "+" : ""}${t.return_pct}%</td>
          <td style="color:${t.profit_amount >= 0 ? "var(--up)" : "var(--down)"}">${t.profit_amount >= 0 ? "+" : ""}${Number(t.profit_amount).toLocaleString()}</td>
          <td style="color:var(--text2)">${t.hold_days ?? "--"}</td>
          <td style="color:var(--text2)">${t.reason || "--"}</td>
          <td style="color:var(--text2)">${Number(t.equity || "").toLocaleString()}</td></tr>`).join("") + "</tbody></table>"
      : '<div class="empty">该区间无交易</div>';
    $("btOpen").textContent = res.open_trade ? `⚠️ 存在未平仓持仓：${res.open_trade.buy_date} @ ${res.open_trade.buy_price}，现价 ${res.open_trade.last_close}（浮盈 ${res.open_trade.unrealized_pct}%）` : "";
    window._btTrades = trades;
  } catch (e) {
    $("btTableWrap").innerHTML = `<div class="empty">回测失败: ${e.message}</div>`;
  } finally { $("btRun").disabled = false; $("btRun").textContent = "开始回测"; }
}
$("btCopy").addEventListener("click", () => {
  const trades = window._btTrades || [];
  if (!trades.length) { showToast("暂无交易明细"); return; }
  const txt = ["信号日,买入日,买入价,卖出日,卖出价,收益%,盈亏(元),持仓(天),原因"]
    .concat(trades.map(t => [t.buy_signal_date, t.buy_date, t.buy_price, t.sell_date, t.sell_price, t.return_pct, t.profit_amount, t.hold_days, t.reason].join(",")))
    .join("\n");
  copyText(txt);
});

/* ---------- 策略统计 ---------- */
async function saveStrategyStats(code) {
  if (!code) return;
  try {
    await api("/api/strategy-stats", {method:"POST", headers:{"Content-Type":"application/json"}, body: JSON.stringify({code})});
  } catch (e) { /* 静默：保存失败不影响页面 */ }
}
async function loadStatsPage() {
  const wrap = $("statsTableWrap");
  if (!wrap) return;
  try {
    const res = await api("/api/strategy-stats");
    const items = res.data || [];
    if (!items.length) {
      wrap.innerHTML = '<div class="empty">暂无已保存的策略统计 —— 在【资金流向】页搜索任意 ETF 后会自动保存到这里，可逐笔核对纠错。</div>';
      return;
    }
    const row = it => {
      const s = it.summary || {};
      const sign = (v, suf) => (v >= 0 ? "+" : "") + v + (suf || "");
      return `<tr data-code="${it.code}" class="stats-row" style="cursor:pointer">
        <td>${it.code}</td><td>${it.name || it.code}</td>
        <td style="color:var(--text2);font-size:12px">${it.updated_at || "--"}</td>
        <td>B ${it.b_count ?? "--"} / S ${it.s_count ?? "--"}</td>
        <td>${it.trade_count ?? "--"}</td>
        <td>${s.win_rate != null ? s.win_rate + "%" : "--"}</td>
        <td style="color:${(s.total_return_pct||0) >= 0 ? "var(--up)" : "var(--down)"}">${s.total_return_pct != null ? sign(s.total_return_pct, "%") : "--"}</td>
        <td style="color:${(s.total_profit_amount||0) >= 0 ? "var(--up)" : "var(--down)"}">${s.total_profit_amount != null ? sign(Number(s.total_profit_amount).toLocaleString()) : "--"}</td>
        <td>${s.annual_return_pct != null ? sign(s.annual_return_pct, "%") : "--"}</td>
        <td>${s.max_drawdown_pct != null ? "-" + s.max_drawdown_pct + "%" : "--"}</td>
        <td>${s.final_capital != null ? Number(s.final_capital).toLocaleString() : "--"}</td>
        <td style="white-space:nowrap"><button class="btn small" data-view="${it.code}">查看</button>
          <button class="btn small" style="color:var(--down)" data-del="${it.code}">删除</button></td></tr>`;
    };
    wrap.innerHTML = `<table><thead><tr><th>代码</th><th>名称</th><th>更新时间</th><th>B/S</th><th>交易</th><th>胜率</th><th>总收益</th><th>累计盈亏</th><th>年化</th><th>最大回撤</th><th>期末资金</th><th>操作</th></tr></thead><tbody>${items.map(row).join("")}</tbody></table>`;
  } catch (e) { wrap.innerHTML = `<div class="empty">加载失败: ${e.message}</div>`; }
}
async function showStatsDetail(code) {
  const wrap = $("statsDetail");
  if (!wrap) return;
  try {
    const res = await api("/api/strategy-stats/" + encodeURIComponent(code));
    const r = res.record || {};
    const s = r.summary || {};
    const trades = r.trades || [];
    const points = r.points || [];
    const fmt = (v, d = "--") => (v === null || v === undefined || v === "" ? d : v);
    const sign = (v, suf) => (v >= 0 ? "+" : "") + v + (suf || "");
    const sumItems = [
      ["交易次数", fmt(s.trades)],
      ["胜率", s.win_rate != null ? s.win_rate + "%（" + fmt(s.wins) + "赢/" + fmt(s.losses) + "亏）" : "--"],
      ["总收益率", s.total_return_pct != null ? sign(s.total_return_pct, "%") : "--"],
      ["累计盈亏(元)", s.total_profit_amount != null ? sign(Number(s.total_profit_amount).toLocaleString()) : "--"],
      ["年化", s.annual_return_pct != null ? sign(s.annual_return_pct, "%") : "--"],
      ["最大回撤", s.max_drawdown_pct != null ? "-" + s.max_drawdown_pct + "%" : "--"],
      ["平均持仓(天)", fmt(s.avg_hold_days)],
      ["平均每笔", s.avg_return_pct != null ? sign(s.avg_return_pct, "%") : "--"],
      ["每笔仓位", s.position_size != null ? Number(s.position_size).toLocaleString() + " 元" : "--"],
      ["期末资金", s.final_capital != null ? Number(s.final_capital).toLocaleString() : "--"],
    ];
    const tradeHtml = trades.length
      ? `<div class="desc" style="font-weight:700;margin:10px 0 6px">逐笔明细（B 信号日 → S 信号日，可对照页面点位）</div><div class="table-wrap scroll-x"><table><thead><tr><th>#</th><th>B信号日</th><th>买入日</th><th>买入价</th><th>S信号日</th><th>卖出日</th><th>卖出价</th><th>收益</th><th>盈亏(元)</th><th>持仓(天)</th><th>S原因</th></tr></thead><tbody>`
      + trades.map(t => `<tr>
          <td>${t.idx}</td><td>${t.buy_signal_date}</td><td>${t.buy_date}</td><td>${t.buy_price}</td>
          <td style="color:var(--text2)">${t.sell_signal_date || "--"}</td><td>${t.sell_date}</td><td>${t.sell_price}</td>
          <td style="color:${t.return_pct >= 0 ? "var(--up)" : "var(--down)"}">${sign(t.return_pct, "%")}</td>
          <td style="color:${t.profit_amount >= 0 ? "var(--up)" : "var(--down)"}">${sign(Number(t.profit_amount).toLocaleString())}</td>
          <td>${t.hold_days}</td><td style="color:var(--text2)">${t.reason}</td></tr>`).join("")
      + "</tbody></table></div>" : '<div class="desc" style="margin-top:8px">无已实现交易</div>';
    const pointHtml = points.length
      ? `<div class="desc" style="font-weight:700;margin:10px 0 6px">页面 B/S 点位（逐点核对用）</div><div class="table-wrap scroll-x"><table><thead><tr><th>日期</th><th>信号</th><th>卖出原因</th><th>收盘</th><th>买入参考</th><th>净占比%</th></tr></thead><tbody>`
      + points.map(p => `<tr>
          <td>${p.date}</td><td style="color:${(p.mark || "").includes("B") ? "var(--down)" : "var(--up)"}">${p.mark === "BS" ? "B/S" : p.mark}</td>
          <td>${p.reason || ""}</td><td>${p.close ?? ""}</td><td>${p.entry_ref ?? ""}</td><td>${p.main_ratio ?? ""}</td></tr>`).join("")
      + "</tbody></table></div>" : "";
    wrap.innerHTML = `<div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:6px">
        <strong style="color:var(--accent)">📋 ${r.code} ${r.name || ""}</strong>
        <span class="chip">B ${r.b_count} / S ${r.s_count}</span>
        <span class="chip">净占比阈值 ${r.threshold_pct ?? "--"}%</span>
        <span class="chip">更新 ${r.updated_at || "--"}</span>
        <span class="spacer"></span><button class="btn small" id="statsDetailClose">收起</button></div>
      <div class="summary-grid">${sumItems.map(([l, v]) => `<div class="kk-item"><div class="kk-label">${l}</div><div class="kk-value" style="font-size:15px">${v}</div></div>`).join("")}</div>
      ${tradeHtml}${pointHtml}`;
    wrap.style.display = "block";
    wrap.scrollIntoView({ behavior: "smooth", block: "start" });
    $("statsDetailClose").addEventListener("click", () => { wrap.style.display = "none"; wrap.innerHTML = ""; });
  } catch (e) { wrap.innerHTML = `<div class="empty">加载失败: ${e.message}</div>`; }
}
$("statsRefresh") && $("statsRefresh").addEventListener("click", loadStatsPage);
$("statsClear") && $("statsClear").addEventListener("click", async () => {
  if (!(await uiConfirm("确定清空全部策略统计？", { okText: "清空", danger: true }))) return;
  try { const r = await api("/api/strategy-stats/clear", {method:"POST"}); showToast(r.msg || "已清空"); loadStatsPage(); } catch (e) { showToast("清空失败: " + e.message); }
});
$("statsTableWrap") && $("statsTableWrap").addEventListener("click", async e => {
  const view = e.target.closest("[data-view]");
  if (view) { showStatsDetail(view.dataset.view); return; }
  const del = e.target.closest("[data-del]");
  if (del) {
    if (!(await uiConfirm(`确定删除 ${del.dataset.del} 的策略统计？`, { okText: "删除", danger: true }))) return;
    try { await api("/api/strategy-stats/" + encodeURIComponent(del.dataset.del), {method:"DELETE"}); showToast("已删除"); loadStatsPage(); } catch (err) { showToast("删除失败: " + err.message); }
    return;
  }
  const tr = e.target.closest(".stats-row");
  if (tr && tr.dataset.code) showStatsDetail(tr.dataset.code);
});

