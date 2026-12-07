/* ==========================================================================
 * 游龙 Agent · 前端模块 03 · 市场概览（主线情绪复盘）
 * 由 static/index.html 的内联脚本按域拆分而来；加载顺序敏感，请勿调整顺序。
 * ========================================================================== */
/* ---------- 市场概览（主线情绪复盘） ---------- */
function rvCls(v) { return v > 0 ? "up" : v < 0 ? "down" : "flat"; }
function rvSign(v) { return (v > 0 ? "+" : "") + Number(v || 0).toFixed(2); }

async function loadOverview() {
  /* 「更新于」只在数据真正拿到后才写入。旧实现在 await 之前就写 new Date()，
     请求失败时会显示一个并非数据时间的误导性时间戳 —— 对行情产品是信任性问题。 */
  $("ovTime").textContent = "加载中…";
  try {
    const d = await api("/api/market/emotion");
    if (!d.success) { $("ovKpi").innerHTML = `<div class="empty">${d.msg || "加载失败"}</div>`; $("ovTime").textContent = "更新失败"; return; }
    renderOvHero(d); renderOvKpi(d); renderOvEmotion(d); renderOvLadder(d);
    renderOvFlow(d); renderOvMainline(d); renderOvWarn(d);
    renderOvGlobal(d); renderOvOvernight(d); renderOvFoot(d);
    $("ovTime").textContent = "更新于 " + new Date().toLocaleTimeString();
  } catch (e) { $("ovKpi").innerHTML = `<div class="empty">加载失败: ${e.message}</div>`; $("ovTime").textContent = "更新失败"; }
  loadOvLb();   // 策略统计天梯（后台计算，不阻塞主页面）
}

let _ovLbTimer = null;
async function loadOvLb() {
  const el = $("ovLb");
  if (!el) return;
  try {
    const res = await api("/api/strategy-stats/leaderboard");
    const rows = res.data || [];
    const hint = $("ovLbHint");
    if (hint) hint.textContent = `ETF 主力净流入榜前 ${res.total || 50} · 已计算 ${res.computed || 0}${res.computing ? " · ⏳ 后台计算中…" : ""}`;
    if (!rows.length) {
      el.innerHTML = '<div class="empty">策略统计后台计算中，稍后自动刷新…（正在为 ETF 主力净流入榜前50计算胜率/收益）</div>';
    } else {
      el.innerHTML = `<table><thead><tr><th>#</th><th>代码</th><th>名称</th><th>主力净流入</th><th>胜率</th><th>交易</th><th>总收益</th><th>累计盈亏</th><th>年化</th><th>回撤</th></tr></thead><tbody>` +
        rows.map((r, i) => `<tr class="lb-row" data-code="${r.code}" style="cursor:pointer">
          <td>${i + 1}</td><td>${r.code}</td><td>${r.name || r.code}</td>
          <td style="color:${(r.main_net_yi || 0) >= 0 ? "var(--up)" : "var(--down)"}">${r.main_net_yi != null ? (r.main_net_yi >= 0 ? "+" : "") + Number(r.main_net_yi).toFixed(2) + "亿" : "--"}</td>
          <td style="font-weight:700">${r.win_rate != null ? r.win_rate + "%" : "--"}</td>
          <td>${r.trades ?? "--"}</td>
          <td style="color:${(r.total_return_pct || 0) >= 0 ? "var(--up)" : "var(--down)"}">${r.total_return_pct != null ? (r.total_return_pct >= 0 ? "+" : "") + r.total_return_pct + "%" : "--"}</td>
          <td style="color:${(r.total_profit_amount || 0) >= 0 ? "var(--up)" : "var(--down)"}">${r.total_profit_amount != null ? (r.total_profit_amount >= 0 ? "+" : "") + Number(r.total_profit_amount).toLocaleString() : "--"}</td>
          <td>${r.annual_return_pct != null ? (r.annual_return_pct >= 0 ? "+" : "") + r.annual_return_pct + "%" : "--"}</td>
          <td>${r.max_drawdown_pct != null ? "-" + r.max_drawdown_pct + "%" : "--"}</td></tr>`).join("") + "</tbody></table>";
    }
    el.querySelectorAll(".lb-row").forEach(tr => tr.addEventListener("click", () => {
      const code = tr.dataset.code;
      const nav = document.querySelector('.nav-item[data-page="backtest"]');
      if (nav) nav.click();
      setTimeout(() => showStatsDetail(code), 400);
    }));
    clearTimeout(_ovLbTimer);
    if (res.computing) _ovLbTimer = setTimeout(loadOvLb, 6000);   // 后台计算中自动轮询
  } catch (e) { el.innerHTML = `<div class="empty">策略统计加载失败: ${e.message}</div>`; }
}

function renderOvHero(d) {
  const sh = (d.indexes || []).find(i => i.code === "sh000001") || {};
  const wd = "日一二三四五六"[new Date().getDay()];
  $("ovSub").textContent = `${d.trade_date ? d.trade_date.slice(0,4)+"-"+d.trade_date.slice(4,6)+"-"+d.trade_date.slice(6) : ""}（周${wd}）· 数据截至 ${d.updated_at || ""} · 数据源：腾讯 / 东财 / 同花顺`;
  $("ovMeta").innerHTML = `<span class="rv-tag rv-tag-r">涨红</span> <span class="rv-tag rv-tag-g">跌绿</span><br>上证指数 ${sh.price ?? "--"} · 两市成交 ${d.total_amt_wy ?? "--"} 万亿`;
}

function renderOvKpi(d) {
  const names = {sh000001: "上证指数", sz399006: "创业板指", sh000300: "沪深300", sh000688: "科创50", sh000852: "中证1000"};
  const cards = (d.indexes || []).map(i => {
    const hl = i.code === "sz399006" ? " hl" : "";
    const extra = i.chg5 != null ? `5日 ${rvSign(i.chg5)}%` : "";
    return `<div class="rv-kpi${hl}"><div class="name">${i.name}</div>
      <div class="val ${rvCls(i.change_percent)}">${Number(i.price).toLocaleString("zh-CN",{minimumFractionDigits:2})}</div>
      <div class="chg ${rvCls(i.change_percent)}">${rvSign(i.change_percent)}%</div>
      <div class="extra ${rvCls(i.chg5||0)}">${extra}</div></div>`;
  }).join("");
  $("ovKpi").innerHTML = cards || '<div class="empty">暂无指数数据</div>';
  const s = d.stats || {up: 0, down: 0, flat: 0};
  const total = (s.up + s.down) || 1;
  const ratio = Math.round(s.up / total * 100);
  $("ovStat").innerHTML = `
    <span>两市成交 <b>${d.total_amt_wy ?? "--"}万亿</b></span>
    <span>上涨 <b class="up">${s.up}</b> 家</span>
    <span>下跌 <b class="down">${s.down}</b> 家</span>
    <span>涨停 <b class="up">${(d.zt || []).length}</b> 家</span>
    <span>跌停 <b class="down">${d.dt_count ?? 0}</b> 家</span>
    <span>上涨占比 <b>${ratio}%</b></span>`;
  const sh = (d.indexes || []).find(i => i.code === "sh000001");
  const cy = (d.indexes || []).find(i => i.code === "sz399006");
  if (sh && cy) {
    const spread = sh.change_percent - cy.change_percent;
    $("ovKpiHint").textContent = spread > 1 ? "沪强深弱，权重护盘 vs 成长杀跌" : spread < -1 ? "成长领涨，题材活跃" : "大小盘均衡";
  }
}

function renderOvEmotion(d) {
  const e = d.emotion || {score: 0, level: "--", items: []};
  const deg = Math.round(e.score / 100 * 270) - 135;  // 仪表盘指针角度
  const grad = e.score >= 65 ? "var(--up)" : e.score >= 50 ? "var(--gold)" : "var(--down)";
  $("ovGauge").innerHTML = `
    <svg viewBox="0 0 200 200" width="180" height="180">
      <defs><linearGradient id="rvGaugeGrad" x1="0%" y1="100%" x2="100%" y2="0%">
        <stop offset="0%" stop-color="#2f9e44"/><stop offset="50%" stop-color="#f5b301"/><stop offset="100%" stop-color="#e03131"/>
      </linearGradient></defs>
      <path d="M 35 165 A 80 80 0 1 1 165 165" fill="none" stroke="var(--bg3)" stroke-width="16" stroke-linecap="round"/>
      <path d="M 35 165 A 80 80 0 1 1 165 165" fill="none" stroke="url(#rvGaugeGrad)" stroke-width="16" stroke-linecap="round"
            stroke-dasharray="${Math.PI * 80 * 1.5}" stroke-dashoffset="${Math.PI * 80 * 1.5 * (1 - e.score / 100)}"/>
      <g transform="rotate(${deg} 100 100)"><line x1="100" y1="100" x2="100" y2="40" stroke="var(--text3)" stroke-width="4" stroke-linecap="round"/><circle cx="100" cy="100" r="7" fill="var(--text3)"/></g>
    </svg>
    <div class="center"><div class="score" style="color:${grad}">${e.score}<span style="font-size:15px">/100</span></div><div class="lvl">情绪温度 · ${e.level}</div></div>`;
  $("ovEmotionCards").innerHTML = (e.items || []).map(it =>
    `<div class="rv-ec"><div class="k">${it.k}</div><div class="v ${it.tone || "flat"}">${it.v}</div><div class="s">${it.s}</div></div>`).join("");
  const zt = (d.zt || []).length;
  const verdict = `情绪定性：<b>${e.level}（${e.score} 分）</b>。涨停 ${zt} 家、跌停 ${d.dt_count ?? 0} 家、最高 ${d.max_lbc} 板` +
    (e.score >= 65 ? "，市场赚钱效应较强，可积极参与主线，但注意高位分歧风险。" :
     e.score >= 50 ? "，表面热度尚可但需观察晋级质量，适合围绕主线低吸，不宜追高。" :
     "，情绪偏弱，接力风险大于机会，控制仓位等待冰点后的修复。");
  $("ovVerdict").innerHTML = verdict;
}

function renderOvLadder(d) {
  const rows = d.ladder || [];
  $("ovLadderHint").textContent = d.max_lbc ? `高度：${d.max_lbc} 板` : "今日无连板";
  if (!rows.length) { $("ovLadder").innerHTML = '<div class="empty">今日暂无涨停（非交易时段或数据未更新）</div>'; return; }
  $("ovLadder").innerHTML = rows.map(row => {
    const badgeCls = row.lbc >= 5 ? "rv-b5" : row.lbc >= 4 ? "rv-b4" : row.lbc >= 3 ? "rv-b3" : row.lbc >= 2 ? "rv-b2" : "rv-b1";
    const label = row.lbc >= 2 ? `${row.lbc}板` : "首板";
    const sub = row.lbc >= 5 ? "高度龙头" : row.lbc >= 3 ? "中位梯队" : row.lbc >= 2 ? "晋级梯队" : `${row.stocks.length} 只`;
    const stocks = row.stocks.slice(0, 12).map(s =>
      `<div class="rv-stock"><span class="nm">${s.name}</span><span class="th">${s.turnover ? "换手" + s.turnover + "%" : ""}</span><span class="tip">成交额 ${s.amount_yi} 亿</span></div>`).join("");
    const more = row.stocks.length > 12 ? `<div class="rv-stock" style="color:var(--text2)">…共 ${row.stocks.length} 只</div>` : "";
    return `<div class="rv-ladder-row"><div class="rv-ladder-badge ${badgeCls}">${label}<small>${sub}</small></div><div class="rv-ladder-body">${stocks}${more}</div></div>`;
  }).join("");
}

function renderOvFlow(d) {
  const mk = (list, isUp) => {
    if (!list || !list.length) return '<div class="empty">暂无数据</div>';
    return list.map(s => `<div class="rv-flow-item"><div><div class="f-name">${s.name}</div><div class="f-sub">领涨股 ${s.leader || "--"} · 涨 ${rvSign(s.chg)}%</div></div>
      <div class="f-val ${isUp ? "up" : "down"}">${rvSign(s.net)}</div></div>`).join("");
  };
  $("ovFlow").innerHTML = `
    <div><h3 class="up" style="font-size:13px;margin-bottom:8px;">▲ 主力净流入</h3>${mk(d.top_net, true)}</div>
    <div><h3 class="down" style="font-size:13px;margin-bottom:8px;">▼ 主力净流出</h3>${mk(d.bot_net, false)}</div>`;
  const worst = (d.bot_net || [])[0];
  if (worst && worst.net < -50) {
    $("ovFlowCallout").style.display = "block";
    $("ovFlowCallout").innerHTML = `⚠ <b>关键信号：</b>${worst.name} 板块主力净流出 <b>${worst.net.toFixed(1)} 亿</b>——"热度 ≠ 资金"，谨防高位反抽出货。`;
  } else {
    $("ovFlowCallout").style.display = "none";
  }
}

function renderOvMainline(d) {
  const lines = d.mainlines || [];
  if (!lines.length) { $("ovMainline").innerHTML = '<div class="empty">暂无明显主线</div>'; return; }
  const clsMap = {true: "rv-ml rv-ml-true", sub: "rv-ml", trap: "rv-ml rv-ml-trap", def: "rv-ml"};
  const tagStyle = {true: 'style="background:var(--rv-blue-soft);color:var(--accent2)"', sub: 'style="background:var(--bg3);color:var(--text2)"', trap: 'style="background:var(--rv-warn-soft);color:var(--gold)"'};
  $("ovMainline").innerHTML = lines.map(m =>
    `<div class="${clsMap[m.type] || "rv-ml"}"><div class="h">${m.title} <span class="score-tag" ${tagStyle[m.type] || ""}>${m.tag}</span></div>
    <ul>${(m.points || []).map(p => `<li>${p}</li>`).join("")}</ul></div>`).join("");
}

function renderOvWarn(d) {
  const warns = d.warnings || [];
  if (!warns.length) { $("ovWarnSec").style.display = "none"; return; }
  $("ovWarnSec").style.display = "block";
  const lvMap = {hi: ["rv-lv-hi", "高"], md: ["rv-lv-md", "中"], lo: ["rv-lv-lo", "低"]};
  $("ovWarn").innerHTML = warns.map(w => {
    const [cls, txt] = lvMap[w.lv] || ["rv-lv-lo", "低"];
    return `<div class="rv-wl"><div class="lv ${cls}"><b>${txt}</b>风险</div><div><div class="t">${w.t}</div><div class="d">${w.d}</div></div></div>`;
  }).join("");
}

function renderOvGlobal(d) {
  const groups = {港股: [], 韩股: [], 美股: []};
  (d.global_indexes || []).forEach(q => { const m = q.market || "其他"; if (groups[m]) groups[m].push(q); });
  const gcolors = {港股: "var(--accent)", 韩股: "var(--violet)", 美股: "var(--gold)"};
  let html = "";
  Object.keys(groups).forEach(g => {
    if (!groups[g].length) return;
    html += `<div class="idx-group"><div class="idx-group-title"><span class="gdot" style="background:${gcolors[g]}"></span>${g}市场</div><div class="idx-grid">`;
    groups[g].forEach(q => {
      const cp = Number(q.change_percent) || 0;
      html += `<div class="idx-card ${rvCls(cp)}">
        <div class="k"><span>${q.name || q.code}</span><span style="opacity:.6">${q.market || ""}</span></div>
        <div class="v ${rvCls(cp)}">${Number(q.price || 0).toLocaleString("zh-CN", {minimumFractionDigits: 2, maximumFractionDigits: 2})}</div>
        <div class="d ${rvCls(cp)}">${badge(cp)}</div></div>`;
    });
    html += "</div></div>";
  });
  $("ovGlobal").innerHTML = html || '<div class="empty">暂无全球指数数据</div>';
}

function renderOvOvernight(d) {
  const e = d.emotion || {};
  const lines = (d.mainlines || []).map(m => m.title.split(" —— ")[0]).join("、") || "暂无";
  const worst = (d.bot_net || [])[0];
  const avoid = worst && worst.net < 0 ? `${worst.name}（净流出 ${worst.net.toFixed(1)} 亿）` : "暂无";
  $("ovOvernight").innerHTML = `<h2>隔夜判断（非投资建议）</h2><div class="rv-on-grid">
    <div class="rv-on-item"><div class="k">情绪基调</div><div class="v">${e.level || "--"}（${e.score ?? "--"} 分）。涨停 ${(d.zt || []).length} 家、最高 ${d.max_lbc} 板、上涨占比 ${d.stats ? Math.round(d.stats.up / ((d.stats.up + d.stats.down) || 1) * 100) : "--"}%。</div></div>
    <div class="rv-on-item"><div class="k">主线方向</div><div class="v">当前主线：<b>${lines}</b>。回避方向：${avoid}。</div></div>
    <div class="rv-on-item"><div class="k">明日观察</div><div class="v">① 高标（${d.max_lbc} 板梯队）是否断板 ② 主线板块资金是否持续净流入 ③ 两市成交额能否维持 ${d.total_amt_wy ?? "--"} 万亿量级。</div></div>
    <div class="rv-on-item"><div class="k">策略参考</div><div class="v">围绕主线低吸不追高；警惕高位板块的反抽出贷。<b>本文非投资建议，据此操作风险自负。</b></div></div>
  </div>`;
}

function renderOvFoot(d) {
  $("ovFoot").innerHTML = `数据来源：腾讯行情 / 东方财富 · 数据时间 ${d.updated_at || ""}<br>本页面为市场数据客观复盘，不构成证券投资咨询或交易建议。投资有风险，决策需谨慎。`;
}
$("ovRefresh").addEventListener("click", loadOverview);

