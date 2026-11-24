/* ==========================================================================
 * 游龙 Agent · 前端模块 05 · 资金流向（含标的搜索）
 * 由 static/index.html 的内联脚本按域拆分而来；加载顺序敏感，请勿调整顺序。
 * ========================================================================== */
/* ---------- 资金流向 ---------- */
let ffChart = null, ffBar = null;
let ffData = null;        // 最新一次拉到的数据
let ffRange = "1m";        // 时间范围：1m/3m/6m/1y/all
let ffFlowType = "main";   // 资金流类型：main/netall/super
let ffIsEtf = false;
let ffPage = 1;            // 明细表分页
let ffChartDates = [];     // 主图日期（升序），用于点击表格联动图表

const FF_RANGE_DAYS = { "1m": 30, "3m": 90, "6m": 180, "1y": 365, "all": 99999 };

function _ffPrefGet(k, d) { try { return localStorage.getItem("ff_" + k) || d; } catch { return d; } }
function _ffPrefSet(k, v) { try { localStorage.setItem("ff_" + k, v); } catch {} }
function _ffRangeDays() { return FF_RANGE_DAYS[ffRange] || 30; }
function _ffFilterRange(history) {
  const n = _ffRangeDays();
  if (n >= history.length) return history.slice();
  return history.slice(0, n);
}
function _ffFlowValues(history) {
  // 返回当前 ffFlowType 对应的 series 数据（单位: 万元）
  if (ffFlowType === "main") {
    return history.map(h => (h.main_net_yi || 0) * 10000);  // 亿 → 万
  }
  if (ffFlowType === "super") {
    return history.map(h => h.super_net_wan || 0);  // 已是万元
  }
  // netall: 主力+中单+小单（万元）
  return history.map(h => (h.main_net_yi || 0) * 10000 + (h.mid_net_wan || 0) + (h.small_net_wan || 0));
}
function _ffFlowLabel() {
  if (ffFlowType === "main") return "主力净流入";
  if (ffFlowType === "super") return "超大单净流入";
  return "净流入合计";
}
function _ffFlowUnit() { return "万元"; }
// 万 → 万/亿 智能格式化（对齐合成代码：|值|≥1亿 显示亿，否则显示万）
function _ffFmtWan(wan) {
  if (wan == null || isNaN(wan) || Math.abs(wan) < 0.01) return "0";
  if (Math.abs(wan) >= 10000) return (wan / 10000 >= 0 ? "+" : "") + (wan / 10000).toFixed(2) + "亿";
  return (wan >= 0 ? "+" : "") + wan.toFixed(2) + "万";
}

async function loadFundFlow(code, force) {
  let c = code || ($("ffCode").value || "").trim();
  if (!c) c = _ffPrefGet("last", "") || "159516";  // 默认半导体设备ETF国泰；记住上次查询
  $("ffCode").value = c;
  _ffMarkChip(c);
  $("ffSub").textContent = "加载中…";
  if (force) $("ffSub").textContent = "强制刷新中（绕过数据库缓存）…";
  ffPage = 1;
  if ($("ffTable")) $("ffTable").innerHTML = skeletonRows(6, 10);
  try {
    const r = await api(`/api/fund-flow?code=${encodeURIComponent(c)}${force ? "&force=true" : ""}`);
    if (!r.success) {
      showToast(r.msg || "暂无数据");
      if (!ffData) {
        $("ffName").textContent = c;
        $("ffSub").textContent = r.msg || "暂无数据";
        $("ffSource").textContent = "";
        $("ffKpi").innerHTML = "";
        $("ffTable").innerHTML = `<div class="empty">${r.msg || "暂无数据"}</div>`;
        $("ffTodayRows").innerHTML = "";
        if (ffChart) { ffChart.dispose(); ffChart = null; }
        if (ffBar) { ffBar.dispose(); ffBar = null; }
      } else {
        $("ffSub").textContent = `查询 ${c} 失败，已保留上次数据`;
      }
      return;
    }
    _ffPrefSet("last", c);
    ffData = r;
    saveStrategyStats(c);   // 每次搜索自动保存策略统计到【策略统计】页（后台静默）
    _bannerNotified = false;   // 每次加载新数据重新提示当日信号
    ffIsEtf = !!r.is_etf;
    $("ffPageTitle").textContent = ffIsEtf ? "💰 ETF 资金流向" : "💰 资金流向";
    // ETF 时显示「超大单净流入」按钮（行业惯例）
    $("ffSuperBtn").style.display = ffIsEtf ? "" : "none";
    renderFundFlow();
  } catch (e) {
    showToast("资金流向加载失败：" + e.message);
    $("ffSub").textContent = "加载失败: " + e.message;
  } finally {
    if (!ffData) _ffLoadHot();   // 仅在首次加载/失败时刷新热门列表，减少切换卡顿
  }
}
function _ffMarkChip(code) {
  document.querySelectorAll("#ffChips .chip").forEach(ch => ch.classList.toggle("on", ch.dataset.code === code));
}
function renderFundFlow() {
  const d = ffData;
  if (!d) return;
  $("ffName").textContent = d.name || d.code;
  $("ffSub").textContent = `代码 ${d.code} · 更新 ${d.updated_at || ""}`;
  const src = d.source || "";
  $("ffSource").textContent = src.includes("realtime") ? "📡 实时数据（含今日盘中）"
    : (src.startsWith("push2his") ? "📡 实时数据"
      : `📂 ${src === "seed" ? "本地数据" : (src || "未知")}`);
  // KPI
  const t = d.today || {};
  const a = d.accum || {};
  const kpis = [
    { l: "60日净流入", v: a["60d"] },
    { l: "20日净流入", v: a["20d"] },
    { l: "5日净流入", v: a["5d"] },
    { l: "今日主力净流入", v: t.main_net_yi, ratio: t.main_ratio },
  ];
  $("ffKpi").innerHTML = kpis.map(k => {
    const v = k.v;
    const color = (v == null || isNaN(v)) ? "var(--text2)" : (v >= 0 ? "var(--up)" : "var(--down)");
    const val = (v == null || isNaN(v)) ? "--" : (v * 10000 >= 0 ? "+" : "") + Number(v * 10000).toFixed(2);
    const ratio = k.ratio != null ? `<span class="ff-axis"> ${k.ratio > 0 ? "+" : ""}${Number(k.ratio).toFixed(2)}%</span>` : "";
    return `<div class="kk-item"><div class="kk-label">${k.l}</div><div class="kk-value" style="color:${color}">${val}<span class="kk-unit"> 万元</span>${ratio}</div></div>`;
  }).join("");
  // 今日主力流向
  let flowRows = "";
  if (t.main_net_yi != null) {
    flowRows = `
      <div class="row" style="margin:6px 0"><span style="color:var(--text2);width:120px">主力净流入</span><span style="color:${t.main_net_yi >= 0 ? "var(--up)" : "var(--down)"};font-weight:700">${t.main_net_yi >= 0 ? "+" : ""}${Number(t.main_net_yi * 10000).toFixed(2)} 万元</span></div>
      <div class="desc" style="margin-top:8px">主力净占比 ${t.main_ratio >= 0 ? "+" : ""}${Number(t.main_ratio).toFixed(2)}%</div>
      <div class="row" style="margin-top:14px"><span style="color:var(--text2)">收盘价</span> <span style="font-weight:700">${Number(t.close).toFixed(3)}</span> <span style="color:${t.change_pct >= 0 ? "var(--up)" : "var(--down)"}">${t.change_pct >= 0 ? "+" : ""}${Number(t.change_pct).toFixed(2)}%</span></div>
    `;
  }
  $("ffTodayRows").innerHTML = flowRows || '<div class="empty">暂无今日数据</div>';
  // 大单分布条形图（不变）
  if (typeof echarts !== "undefined") {
    if (ffBar) ffBar.dispose();
    const items = [
      { name: "超大单", v: t.super_net_wan || 0 },
      { name: "大单", v: ((t.big_net_yi || 0) * 10000) },
      { name: "中单", v: t.mid_net_wan || 0 },
      { name: "小单", v: t.small_net_wan || 0 },
    ];
    ffBar = echarts.init($("ffBarChart"));
    _trackChart(ffBar);
    const _c0 = chartColors();
    ffBar.setOption({
      backgroundColor: "transparent",
      grid: { left: 50, right: 10, top: 10, bottom: 30 },
      tooltip: { trigger: "axis", axisPointer: { type: "shadow" }, formatter: p => `${p[0].name}<br>${p[0].value >= 0 ? "+" : ""}${Number(p[0].value).toFixed(2)} 万` },
      xAxis: { type: "value", axisLabel: { color: _c0.axis, fontSize: 11, formatter: v => (v >= 0 ? "" : "") + (v / 10000).toFixed(1) + "亿" }, splitLine: { lineStyle: { color: _c0.split } } },
      yAxis: { type: "category", data: items.map(x => x.name), axisLabel: { color: _c0.text, fontSize: 12 } },
      series: [{
        type: "bar",
        data: items.map(x => ({ value: x.v, itemStyle: { color: x.v >= 0 ? _c0.up : _c0.down } })),
        barWidth: 18,
        label: { show: true, position: "right", color: _c0.text, fontSize: 11, formatter: p => (p.value >= 0 ? "+" : "") + Number(p.value).toFixed(0) },
      }],
    });
  }
  // 主图（双轴）—— 根据时间范围 + 资金流类型动态渲染
  const history = d.history || [];
  const hist = _ffFilterRange(history).slice().reverse();  // 升序（旧→新）便于 X 轴
  ffChartDates = hist.map(h => h.date);
  $("ffChartTitle").textContent = `${_ffFlowLabel()}（柱）+ 收盘价（折线）· 历史 B/S 策略信号`;
  if (typeof echarts !== "undefined" && hist.length) {
    if (ffChart) ffChart.dispose();
    const dates = hist.map(h => h.date.slice(5));
    const flows = _ffFlowValues(hist);
    const closes = hist.map(h => h.close);
    const unit = _ffFlowUnit();
    const sigMarksChart = d.signals || {};
    ffChart = echarts.init($("ffMainChart"));
    _trackChart(ffChart);
    const _c1 = chartColors();
    const _touch = _isTouch();
    ffChart.setOption(Object.assign({
      backgroundColor: "transparent",
      grid: { left: 60, right: 60, top: 30, bottom: 40 },
      legend: { data: [`${_ffFlowLabel()}(${unit})`, "收盘价(元)", "B买入信号", "S卖出信号"], textStyle: { color: _c1.text }, right: 10, top: 0 },
      // 触屏改用 shadow 指示器（十字准星在手指下几乎无法精确定位）
      tooltip: { trigger: "axis", axisPointer: { type: _touch ? "shadow" : "cross" } },
      xAxis: { type: "category", data: dates, axisLabel: { color: _c1.axis, fontSize: 10 } },
      yAxis: [
        { type: "value", name: unit, position: "left", axisLabel: { color: _c1.axis, fontSize: 10 }, splitLine: { lineStyle: { color: _c1.split } } },
        { type: "value", name: "元", position: "right", axisLabel: { color: _c1.axis, fontSize: 10 }, splitLine: { show: false } },
      ],
      series: [
        {
          name: `${_ffFlowLabel()}(${unit})`, type: "bar", data: flows,
          itemStyle: { color: params => (params.data >= 0 ? _c1.up : _c1.down) },
          barWidth: 8,
        },
        {
          name: "收盘价(元)", type: "line", yAxisIndex: 1, data: closes,
          smooth: true, symbol: "none", lineStyle: { color: _c1.accent, width: 1.8 },
        },
        {
          name: "B买入信号", type: "scatter", yAxisIndex: 1,
          data: hist.map((h, idx) => sigMarksChart[h.date] === "B" ? [idx, h.close] : null).filter(Boolean),
          symbol: "triangle", symbolSize: 11, itemStyle: { color: _c1.up },
        },
        {
          name: "S卖出信号", type: "scatter", yAxisIndex: 1,
          data: hist.map((h, idx) => sigMarksChart[h.date] === "S" ? [idx, h.close] : null).filter(Boolean),
          symbol: "triangle", symbolSize: 11, symbolRotate: 180, itemStyle: { color: _c1.down },
        },
      ],
    }, chartTouchBase()));
  }
  // 表格：全部历史（最多500）+ 范围筛选 + 分页 + 末列策略信号（B/S 标注在信号当日）
  const tableAll = (d.history || []).slice(0, 500);
  const rangeN = $("ffTableRange") ? (+$("ffTableRange").value || 500) : 500;
  const tableHist = tableAll.slice(0, Math.min(rangeN, tableAll.length));
  const PAGE = 100;
  const pages = Math.max(1, Math.ceil(tableHist.length / PAGE));
  if (ffPage > pages) ffPage = 1;
  const pageRows = tableHist.slice((ffPage - 1) * PAGE, ffPage * PAGE);
  $("ffTableTitle").textContent = `每日资金流向明细（共 ${tableHist.length} 条）· 末列为策略信号`;
  const sigMarks = d.signals || {};
  const sigDetails = d.signal_details || {};
  const rows = pageRows.map(h => {
    const color = (v) => v >= 0 ? "var(--up)" : "var(--down)";
    const superWan = h.super_net_wan || 0;
    const bigWan = (h.big_net_yi || 0) * 10000;
    const mainWan = (h.main_net_yi || 0) * 10000;
    const sig = sigMarks[h.date] || "";
    const dtShort = String(h.date || "").slice(5);   // YYYY-MM-DD → MM-DD
    return `<tr data-date="${h.date}">
      <td class="ff-date" title="${h.date}" style="color:var(--text2)"><span class="dt-full">${h.date}</span><span class="dt-short">${dtShort}</span></td>
      <td>${Number(h.close).toFixed(3)}</td>
      <td style="color:${color(h.change_pct)}">${h.change_pct >= 0 ? "+" : ""}${Number(h.change_pct).toFixed(2)}%</td>
      <td style="color:${color(h.main_net_yi)};font-weight:700">${mainWan >= 0 ? "+" : ""}${Number(mainWan).toFixed(2)}</td>
      <td style="color:${color(h.main_ratio)}">${h.main_ratio >= 0 ? "+" : ""}${Number(h.main_ratio).toFixed(2)}%</td>
      <td><span class="hl-super ${superWan >= 0 ? "pos" : "neg"}">${superWan >= 0 ? "+" : ""}${Number(superWan).toFixed(2)}</span></td>
      <td style="color:${color(h.big_net_yi)}">${bigWan >= 0 ? "+" : ""}${Number(bigWan).toFixed(2)}</td>
      <td style="color:${color(h.mid_net_wan)}">${h.mid_net_wan >= 0 ? "+" : ""}${Number(h.mid_net_wan).toFixed(2)}</td>
      <td style="color:${color(h.small_net_wan)}">${h.small_net_wan >= 0 ? "+" : ""}${Number(h.small_net_wan).toFixed(2)}</td>
      <td style="text-align:center">${sig ? `<span class="sig-mark ${sig === "B" ? "buy" : sig === "S" ? "sell" : "both"} clickable" data-sig-date="${h.date}">${sig === "BS" ? "B/S" : sig}</span>` : ""}</td>
    </tr>`;
  }).join("");
  const noSigHint = Object.keys(sigMarks).length === 0
    ? `<div class="desc" style="margin-top:6px;color:var(--gold)">本标的历史未触发共振信号：需同日满足当前配置的买入条件（可在【设置→监控策略】调整参数），多数标的整段历史可能 0 次命中（可查看 002594 / 588060 等已触发标的验证功能）</div>`
    : "";
  const bCount = Object.values(sigMarks).filter(v => v === "B").length;
  const sCount = Object.values(sigMarks).filter(v => v === "S").length;
  $("ffSigStats").textContent = `${d.code} 策略统计：B 买入 ${bCount} 次 · S 卖出 ${sCount} 次（本页胜率/收益计算中…）`;
  loadBtStats(d.code);
  $("ffPager").style.display = pages > 1 ? "flex" : "none";
  $("ffPager").innerHTML = `<button class="btn small" id="ffPrev" ${ffPage <= 1 ? "disabled" : ""}>‹ 上一页</button><span>第 ${ffPage} / ${pages} 页（每页 ${PAGE} 条）</span><button class="btn small" id="ffNext" ${ffPage >= pages ? "disabled" : ""}>下一页 ›</button>`;
  const notice = $("ffNotice");
  if (notice) {
    if (d.refresh_failed) {
      notice.classList.add("show");
      notice.textContent = `⚠️ 东财资金流接口暂不可达（网络被拦截/限速），当前显示数据库缓存（更新至 ${d.updated_at || "—"}）。网络恢复后点击右上角「刷新」即可自动更新今日数据。`;
    } else {
      notice.classList.toggle("show", !!d.degraded);
      notice.textContent = "⚠️ 数据源限速，当前展示的可能是降级缓存数据，并非最新行情。";
    }
  }
  $("ffTable").innerHTML = `<div class="desc" style="margin:6px 0">策略版本 ${(d.strategy_version || "v2.0.2-config")} · 买入条件与卖出条件均可在【设置→监控策略】配置，保存即时生效</div>
  <table><thead><tr>
    <th>日期</th><th>收盘</th><th>涨幅</th><th>主力净流入(万)</th><th>主力占比</th>
    <th>超大单(万)</th><th>大单(万)</th><th>中单(万)</th><th>小单(万)</th><th>策略信号</th>
  </tr></thead><tbody>${rows || '<tr><td colspan="10" class="empty">暂无数据</td></tr>'}</tbody></table>
  <div class="desc" style="margin-top:6px">策略信号：情绪-形态-趋势共振（B/S 独立判定：B=当日买入条件满足即标出买入；S=情绪转弱连续N日（净流入为负 且 净占比&lt;-阈值）或 相对最近买入硬止损 即标出卖出；不再要求空仓才买、持仓才卖）。回测口径：10万本金、每笔 B 买 1 万、遇 S 全部卖出（无未平仓 B 的 S 不计）。</div>${noSigHint}`;
  renderSigBanner();
}

/* 本页醒目提示：最新交易日有 B/S 信号时高亮横幅 + 弹窗详情 */
let _bannerNotified = false;
function renderSigBanner() {
  const el = $("ffSignalBanner");
  if (!el || !ffData) return;
  const newest = (ffData.history || [])[0];
  const mark = newest ? (ffData.signals || {})[newest.date] : "";
  if (!mark) { el.style.display = "none"; return; }
  const isB = mark.includes("B"), isS = mark.includes("S");
  const color = isB ? "#f43f5e" : "#00b96b";
  const det = (ffData.signal_details || {})[newest.date] || {};
  const texts = [];
  if (isB) texts.push(`🔴 买入信号 B（${newest.date} 收盘确认）${det.entry_ref ? ` · 次日开盘参考 ${det.entry_ref}` : ""}`);
  if (isS) texts.push(`🟢 卖出信号 S（${newest.date} 收盘触发）${det.reason === "hard_stop_loss" ? "· 硬止损" : "· 情绪转弱（连续" + (det.weak_days || 2) + "日）"}`);
  el.style.display = "block";
  el.style.background = `linear-gradient(90deg, ${color}26, transparent)`;
  el.style.borderLeft = `4px solid ${color}`;
  el.style.color = "var(--text3)";
  el.innerHTML = texts.join("　");
  el.title = "点击查看最新信号详情";
  el.onclick = () => openModal(`策略信号 ${mark === "BS" ? "B/S" : mark} · ${newest.date}`, fundFlowSignalPairs(newest.date, det));
  if (!_bannerNotified) {
    _bannerNotified = true;
    showToast(texts.join(" "));
    notifyUser("资金流向信号", `${ffData.code} ${texts.join(" ")}`);
  }
}

/* 弹窗字段：只显示有值的项，杜绝 undefined */
function fundFlowSignalPairs(date, det) {
  const sig = [];
  if ((det.mark || "").includes("B")) sig.push("买入 B");
  if ((det.mark || "").includes("S")) sig.push("卖出 S");
  const pairs = [["信号日", date], ["信号", sig.join(" / ") || "--"],
    ["策略版本", det.strategy_version || "--"]];
  const add = (k, v) => { if (v !== undefined && v !== null && v !== "") pairs.push([k, String(v)]); };
  add("收盘价", det.close);
  add("净占比", det.main_ratio != null ? det.main_ratio + "%" : null);
  add("主力净额(亿)", det.main_net_yi);
  if (det.high != null) add("最高 / 前日最高", `${det.high} / ${det.prev_high}`);
  if (det.low != null) add("最低 / 前日最低", `${det.low} / ${det.prev_low}`);
  if (det.momentum7 != null) add("动量涨幅", det.momentum7 + "%");
  if (det.threshold_pct != null) add("净占比阈值", det.threshold_pct + "%");
  if (det.entry_ref != null) add("买入参考价", det.entry_ref);
  if (det.reason) add("卖出原因", det.reason === "hard_stop_loss"
    ? `硬止损（相对买入参考 ${det.entry_ref ?? "--"}）`
    : `情绪转弱（连续 ${det.weak_days || 2} 日，净流入为负且净占比<${"-" + det.threshold_pct}%）`);
  return pairs;
}

/* 本页直接展示该 ETF 的胜率/收益（回测口径，缓存避免重复计算） */
let _btStatsCache = {};
async function loadBtStats(code) {
  if (_btStatsCache[code]) { renderBtStats(code, _btStatsCache[code]); return; }
  try {
    const res = await api(`/api/backtest?code=${encodeURIComponent(code)}`);
    const s = res.summary || {};
    _btStatsCache[code] = s;
    renderBtStats(code, s);
  } catch (e) {}
}
function renderBtStats(code, s) {
  const el = $("ffSigStats");
  if (!el || !ffData) return;
  const bCount = Object.values(ffData.signals || {}).filter(v => v === "B").length;
  const sCount = Object.values(ffData.signals || {}).filter(v => v === "S").length;
  if (!s || !s.trades) { el.textContent = `${code} 策略统计：B ${bCount} · S ${sCount}（回测数据不足）`; return; }
  const profit = s.total_profit_amount != null ? (s.total_profit_amount >= 0 ? "+" : "") + Number(s.total_profit_amount).toLocaleString() + " 元" : "--";
  el.textContent = `${code} 策略统计：B ${bCount} · S ${sCount} ｜ 回测（10万本金·1万/笔）：胜率 ${s.win_rate}%（${s.wins}赢/${s.losses}亏/${s.trades}笔）· 总收益 ${s.total_return_pct >= 0 ? "+" : ""}${s.total_return_pct}% · 累计盈亏 ${profit} · 年化 ${s.annual_return_pct >= 0 ? "+" : ""}${s.annual_return_pct}% · 最大回撤 -${s.max_drawdown_pct}% · 期末资金 ${Number(s.final_capital).toLocaleString()}`;
}

$("ffQuery") && $("ffQuery").addEventListener("click", () => loadFundFlow());
$("ffRefresh") && $("ffRefresh").addEventListener("click", () => loadFundFlow(undefined, true));

/* 明细表：B/S 详情弹窗 / 点击行联动主图 / 分页 / 导出CSV / 范围筛选 */
$("ffTable").addEventListener("click", e => {
  const sigEl = e.target.closest("[data-sig-date]");
  if (sigEl) {
    const date = sigEl.dataset.sigDate;
    const det = (ffData.signal_details || {})[date] || {};
    const mark = (ffData.signals || {})[date] || "";
    openModal(`策略信号 ${mark === "BS" ? "B/S" : mark} · ${date}（${ffData.code} ${ffData.name || ""}）`, fundFlowSignalPairs(date, det));
    return;
  }
  const tr = e.target.closest("tr");
  if (tr && tr.dataset.date && ffChart && ffChartDates.length) {
    const idx = ffChartDates.indexOf(tr.dataset.date);
    if (idx >= 0) ffChart.dispatchAction({ type: "showTip", seriesIndex: 1, dataIndex: idx });
  }
});
$("ffPager").addEventListener("click", e => {
  const prev = e.target.closest("#ffPrev"), next = e.target.closest("#ffNext");
  if (prev && !prev.disabled) { ffPage--; renderFundFlow(); }
  if (next && !next.disabled) { ffPage++; renderFundFlow(); }
});
$("ffTableRange") && $("ffTableRange").addEventListener("change", () => { ffPage = 1; renderFundFlow(); });
$("ffExport") && $("ffExport").addEventListener("click", () => {
  const rows = (ffData.history || []).slice(0, 500);
  const header = ["日期","收盘","涨幅%","主力净流入(万)","主力占比%","超大单(万)","大单(万)","中单(万)","小单(万)","策略信号"];
  const body = rows.map(h => [
    h.date, h.close, h.change_pct, ((h.main_net_yi||0)*10000).toFixed(2), h.main_ratio,
    h.super_net_wan||0, ((h.big_net_yi||0)*10000).toFixed(2), h.mid_net_wan||0, h.small_net_wan||0,
    (ffData.signals||{})[h.date] || ""
  ].join(","));
  const blob = new Blob(["\ufeff" + [header.join(","), ...body].join("\n")], {type:"text/csv;charset=utf-8;"});
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = `fundflow_${ffData.code}_${new Date().toISOString().slice(0,10)}.csv`;
  a.click();
  URL.revokeObjectURL(a.href);
  showToast("已导出 CSV");
});
/* resizeCharts 的触发已统一收口到带宽高守卫的 scheduleChartResize（见上），
   避免移动端地址栏显隐时反复重绘图表。 */

/* ---- 资金流标的搜索（名称模糊 / 代码 / 热门 ETF 默认下拉） ---- */
let _ffSearchTimer = null;
let _ffSuggestIndex = -1;
function _ffHideSuggest() { const s = $("ffSuggest"); if (s) s.style.display = "none"; _ffSuggestIndex = -1; }
function _ffEscapeHtml(s) { return String(s).replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c])); }
function _ffHighlight(text, q) {
  const t = _ffEscapeHtml(text);
  if (!q) return t;
  const idx = t.toLowerCase().indexOf(String(q).toLowerCase());
  if (idx < 0) return t;
  return t.slice(0, idx) + '<span class="hl">' + t.slice(idx, idx + q.length) + '</span>' + t.slice(idx + q.length);
}
function _ffMoveSuggest(dir) {
  const box = $("ffSuggest");
  const items = box ? box.querySelectorAll(".ff-sug") : [];
  if (!items.length) return;
  const n = items.length;
  _ffSuggestIndex = (_ffSuggestIndex + dir + n) % n;
  items.forEach((el, i) => el.classList.toggle("active", i === _ffSuggestIndex));
  const active = items[_ffSuggestIndex];
  if (active) active.scrollIntoView({ block: "nearest" });
}
function _ffSelectSuggest(code) {
  $("ffCode").value = code;
  _ffHideSuggest();
  loadFundFlow(code);
}
function _ffRenderSuggest(box, list, q, isHot) {
  const head = isHot ? '<div class="ff-sug-head">🏆 ETF 主力净流入榜 Top' + list.length + '（按今日主力净流入降序 · 点击或 ↑↓ + Enter 选择）</div>' : "";
  const fmtFlow = w => {
    if (w === null || w === undefined || isNaN(w) || w === 0) return "";
    const v = Number(w);
    const s = v >= 0 ? "+" : "";
    return s + (Math.abs(v) >= 10000 ? (v / 10000).toFixed(2) + "亿" : v.toFixed(2) + "万");
  };
  box.innerHTML = head + list.map((it, i) =>
    `<div class="ff-sug" data-i="${i}" data-code="${it.code}" data-name="${it.name}">
       <span style="flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${_ffHighlight(it.name, q)}</span>
       ${it.main_net_wan != null ? `<span class="flow" style="color:${it.main_net_wan >= 0 ? "var(--up)" : "var(--down)"}">${fmtFlow(it.main_net_wan)}</span>` : ""}
       ${it.category ? `<span class="cat">${it.category}</span>` : ""}
       <span class="code">${it.code}</span>
     </div>`).join("");
  box.style.display = "block";
  _ffSuggestIndex = -1;
  box.querySelectorAll(".ff-sug").forEach(el => {
    el.addEventListener("click", () => _ffSelectSuggest(el.dataset.code));
    el.addEventListener("mouseenter", () => {
      box.querySelectorAll(".ff-sug").forEach(s => s.classList.remove("active"));
      el.classList.add("active");
      _ffSuggestIndex = +el.dataset.i;
    });
  });
}
async function _ffDoSearch(showHot) {
  const q = ($("ffCode").value || "").trim();
  const box = $("ffSuggest");
  if (!box) return;
  // 空输入：展示热门 30 个 ETF（showHot=true 才展示，避免每次输入清空后闪烁）
  if (!q) {
    if (showHot) {
      try {
        const r = await api("/api/fund-flow/search?limit=50");
        const list = (r && r.data) || [];
        if (list.length) _ffRenderSuggest(box, list, "", true);
      } catch (e) { _ffHideSuggest(); }
    } else { _ffHideSuggest(); }
    return;
  }
  // 纯 6 位代码直接查询，不弹建议
  if (/^\d{6}$/.test(q)) { _ffHideSuggest(); return; }
  try {
    const r = await api(`/api/fund-flow/search?q=${encodeURIComponent(q)}&limit=10`);
    const list = (r && r.data) || [];
    if (!list.length) { _ffHideSuggest(); return; }
    _ffRenderSuggest(box, list, q, false);
  } catch (e) { _ffHideSuggest(); }
}
$("ffCode") && $("ffCode").addEventListener("input", () => {
  clearTimeout(_ffSearchTimer);
  _ffSearchTimer = setTimeout(() => _ffDoSearch(false), 300);
});
$("ffCode") && $("ffCode").addEventListener("focus", () => { _ffDoSearch(true); });
$("ffReset") && $("ffReset").addEventListener("click", () => {
  const inp = $("ffCode");
  if (inp) { inp.value = ""; inp.focus(); }
  _ffHideSuggest();
  _ffDoSearch(true);   // 重置后直接展示主力净流入榜 Top50，方便重新选择
});
$("ffCode") && $("ffCode").addEventListener("keydown", e => {
  /* 输入法组合中（中文拼音按 Enter 确认候选词）不接管任何按键，
     否则会把「确认候选词」误当成「选中建议/提交查询」。 */
  if (e.isComposing || e.keyCode === 229) return;
  const box = $("ffSuggest");
  const items = box && box.style.display !== "none" ? box.querySelectorAll(".ff-sug") : [];
  if (items.length) {
    if (e.key === "ArrowDown") { e.preventDefault(); _ffMoveSuggest(1); return; }
    if (e.key === "ArrowUp") { e.preventDefault(); _ffMoveSuggest(-1); return; }
    if (e.key === "Enter") {
      if (_ffSuggestIndex >= 0 && items[_ffSuggestIndex]) {
        e.preventDefault();
        _ffSelectSuggest(items[_ffSuggestIndex].dataset.code);
      } else {
        _ffHideSuggest();
        loadFundFlow();
      }
      return;
    }
    if (e.key === "Escape") { _ffHideSuggest(); return; }
  } else if (e.key === "Enter") {
    loadFundFlow();
  }
});
// 常用快捷标签：点击一键查询
document.querySelectorAll("#ffChips .chip").forEach(chip => {
  chip.addEventListener("click", () => {
    document.querySelectorAll("#ffChips .chip").forEach(c => c.classList.remove("on"));
    chip.classList.add("on");
    loadFundFlow(chip.dataset.code);
  });
});
// 顶部热门 ETF 资金榜（复用 /api/hot-money 的 ETF 榜，点击直达查询）
let _ffHotLoaded = false;
async function _ffLoadHot() {
  if (_ffHotLoaded) return;
  _ffHotLoaded = true;
  const card = $("ffHotCard"), list = $("ffHotList"), upd = $("ffHotUpdated");
  if (!card || !list) return;
  try {
    const r = await api("/api/hot-money?top=8");
    const etfs = (r && r.etfs) || [];
    if (!etfs.length) { card.style.display = "none"; return; }
    list.innerHTML = etfs.map(it => {
      const v = it.main_net_flow != null ? Number(it.main_net_flow) / 1e8 : null;
      const color = v != null && v >= 0 ? "var(--up)" : "var(--down)";
      return `<button class="ff-hot-item" data-code="${it.code}"><span>${it.name}</span><span class="flow" style="color:${color}">${v != null ? (v >= 0 ? "+" : "") + v.toFixed(2) + "亿" : "--"}</span></button>`;
    }).join("");
    if (upd) upd.textContent = r.updated_at ? "更新 " + r.updated_at : "";
    card.style.display = "";
    list.querySelectorAll(".ff-hot-item").forEach(el => el.addEventListener("click", () => loadFundFlow(el.dataset.code)));
  } catch (e) {
    card.style.display = "none";
  }
}
// 轻量 toast 提示（带严重级别 + 无障碍播报）
// 级别：info（默认）/ success / warn / error
// - 视觉：由 .toast.toast--<level> 定义，取代原先的内联样式（便于主题跟随）
// - 无障碍：容器常驻 aria-live="polite"，error/warn 提升为 assertive 并加 role="alert"，
//   使屏幕阅读器能主动播报；这对"保存失败""刷新失败"这类不可见状态尤其重要。
let _toastTimer = null;
const TOAST_MS = { info: 3200, success: 2600, warn: 4200, error: 5200 };

function _toastEl() {
  let t = $("ffToast");
  if (!t) {
    t = document.createElement("div");
    t.id = "ffToast";
    t.className = "toast";
    // 常驻可访问容器：不靠 display:none 隐藏（否则部分读屏不播报），改用 opacity/visibility
    t.setAttribute("aria-live", "polite");
    t.setAttribute("role", "status");
    t.setAttribute("aria-atomic", "true");
    document.body.appendChild(t);
  }
  return t;
}

/**
 * 按文案推断 toast 级别。
 * 让存量 20+ 个 showToast(msg) 调用点无需逐个改造即可获得正确严重级别：
 *   error  —— 失败/错误/异常（红）
 *   warn   —— 不支持/未授权/请先…（黄）
 *   success—— 已…/完成（绿）
 * 显式传入 level 时以显式为准（见 showToast）。
 */
function _toastLevelOf(msg) {
  const s = String(msg || "");
  if (/失败|错误|异常|出错|无法|不可用|超时/.test(s)) return "error";
  if (/不支持|未授权|请先|请输入|请选择|暂无|权限/.test(s)) return "warn";
  if (/^已|成功|完成|复制到|已为/.test(s)) return "success";
  return "info";
}

function showToast(msg, level) {
  level = TOAST_MS[level] ? level : _toastLevelOf(msg);
  const t = _toastEl();
  t.className = "toast toast--" + level + " toast--show";
  // 紧急级别用 assertive + alert，让读屏打断当前朗读
  const urgent = level === "error" || level === "warn";
  t.setAttribute("aria-live", urgent ? "assertive" : "polite");
  t.setAttribute("role", urgent ? "alert" : "status");
  t.textContent = msg;
  clearTimeout(_toastTimer);
  _toastTimer = setTimeout(() => {
    t.classList.remove("toast--show");
    // 视觉隐藏后清空文本，避免读屏重复播报残留内容
    setTimeout(() => { if (!t.classList.contains("toast--show")) t.textContent = ""; }, 220);
  }, TOAST_MS[level]);
}
document.addEventListener("click", e => {
  const box = $("ffSuggest");
  if (!box) return;
  if (!e.target.closest("#ffSuggest") && !e.target.closest("#ffCode")) _ffHideSuggest();
});
// 时间范围切换
document.querySelectorAll("#ffRange .seg-btn").forEach(btn => {
  btn.addEventListener("click", () => {
    document.querySelectorAll("#ffRange .seg-btn").forEach(b => b.classList.remove("active"));
    btn.classList.add("active");
    ffRange = btn.dataset.range;
    _ffPrefSet("range", ffRange);
    if (ffData) renderFundFlow();
  });
});
// 资金流类型切换
document.querySelectorAll("#ffFlowType .seg-btn").forEach(btn => {
  btn.addEventListener("click", () => {
    document.querySelectorAll("#ffFlowType .seg-btn").forEach(b => b.classList.remove("active"));
    btn.classList.add("active");
    ffFlowType = btn.dataset.flow;
    _ffPrefSet("flow", ffFlowType);
    if (ffData) renderFundFlow();
  });
});
// 恢复用户偏好
ffRange = _ffPrefGet("range", "1m");
ffFlowType = _ffPrefGet("flow", "main");
document.querySelectorAll("#ffRange .seg-btn").forEach(b => b.classList.toggle("active", b.dataset.range === ffRange));
document.querySelectorAll("#ffFlowType .seg-btn").forEach(b => b.classList.toggle("active", b.dataset.flow === ffFlowType));
