/* ==========================================================================
 * 游龙 Agent v3 · 动量轮动（二级页）
 *
 * 三块内容（自上而下 = 使用频率）：
 *   ① 当前持仓：三策略最新信号 + 次日执行指令（看一眼就知道明天干什么）
 *   ② 回测：三策略指标卡片 + 净值曲线（先同步数据才可回测）
 *   ③ 历史信号：最近调仓记录
 *
 * 性能约定：回测三个策略串行请求（每个约 5-20 秒），逐个渲染——
 * 先回来的先画，整页不卡骨架屏。首次使用需点「同步历史数据」（约 2 分钟）。
 * ========================================================================== */

import { api } from '../core/api.js';
import { esc } from '../core/dom.js';
import { icon } from '../core/icons.js';
import { pct, cls, has } from '../core/format.js';
import { openPage } from '../core/router.js';
import { emptyState, toast } from '../core/ui.js';

const META = {
  s1: { name: '走天涯夏普动量', freq: '周频 · 持3等权', color: 'var(--accent)' },
  s2: { name: '三层动量', freq: '周频 · 波动倒数加权', color: 'var(--up)' },
  s3: { name: 'WLS全天候', freq: '日频 · 持2', color: 'var(--warn)' },
};

const state = {
  status: null,
  signals: { s1: [], s2: [], s3: [] },
  bt: {},
  syncing: false,
  running: false,
};

let bodyEl = null;

export function open() {
  openPage({
    name: 'momentum',
    title: '动量轮动',
    render: renderMomentum,
  });
}

async function renderMomentum(body) {
  bodyEl = body;
  body.innerHTML = `
    <div data-current class="mb-3">${'<div class="skeleton sk-card" style="height:120px"></div>'.repeat(1)}</div>
    <div data-bt></div>
    <div data-history></div>
  `;
  await Promise.allSettled([loadStatus(), loadSignals()]);
  await renderCurrent();
  await renderHistory();
  await renderBacktest();
}

async function loadStatus() {
  try {
    state.status = await api.get('/api/momentum/status');
  } catch (e) {
    state.status = null;
  }
}

async function loadSignals() {
  const jobs = ['s1', 's2', 's3'].map(async (sid) => {
    try {
      const res = await api.get(`/api/momentum/signals/${sid}`, { limit: 10 });
      state.signals[sid] = res.signals || [];
    } catch (e) {
      state.signals[sid] = [];
    }
  });
  await Promise.all(jobs);
}

function dataReady() {
  return state.status && state.status.daily_rows > 1000;
}

async function renderCurrent() {
  const host = bodyEl.querySelector('[data-current]');
  const rows = ['s1', 's2', 's3'].map((sid) => {
    const sig = state.signals[sid][0];
    const m = META[sid];
    let holdings = '<div class="small muted">暂无信号（等下一个信号日）</div>';
    if (sig) {
      const ws = Object.entries(sig.weights || {});
      holdings = ws.length
        ? `<div class="row" style="gap:6px;flex-wrap:wrap">${ws.map(([k, v]) => `
            <span class="badge ${k === '国债ETF' ? '' : 'badge--accent'}">${esc(k)} ${(v * 100).toFixed(0)}%</span>`).join('')}
          </div>`
        : '<div class="small muted">空仓</div>';
    }
    return `
      <div class="cell" style="cursor:default">
        <div class="cell-main">
          <div class="row" style="gap:6px;align-items:baseline">
            <span style="font-weight:600">${m.name}</span>
            <span class="small muted">${m.freq}</span>
          </div>
          <div class="mt-1">${holdings}</div>
          ${sig ? `<div class="small muted mt-1">${esc(sig.signal_date)} 信号 → ${esc(sig.execute_date)} 开盘执行</div>` : ''}
        </div>
      </div>`;
  }).join('');

  const ready = dataReady();
  const dingtalk = state.status?.dingtalk_ready;

  host.innerHTML = `
    <div class="dc-group">
      <div class="dc-group-title">
        当前持仓 / 明日指令
        ${dingtalk
          ? '<span class="badge badge--accent" style="margin-left:6px">钉钉已接</span>'
          : '<span class="badge" style="margin-left:6px">钉钉未配置</span>'}
      </div>
      <div class="list">${rows}</div>
      <div class="row" style="gap:8px;padding:10px 12px">
        <button class="btn grow" data-sync ${state.syncing ? 'disabled' : ''}>
          ${state.syncing ? '<span class="ptr-spinner" style="width:14px;height:14px;border-width:2px"></span> 同步中' : (ready ? '同步今日行情' : '同步历史数据')}
        </button>
        <button class="btn btn--primary grow" data-run-signal ${state.running ? 'disabled' : ''}>
          ${state.running ? '生成中…' : '立即生成信号'}
        </button>
      </div>
      ${!ready ? `
        <div class="form-hint" style="padding:0 12px 10px">
          首次使用请先同步历史数据（约 2 分钟），之后每日 15:30 自动增量同步。
        </div>` : `
        <div class="center dim small" style="padding:0 0 10px">
          日线 ${state.status.daily_rows.toLocaleString()} 行 · 最新 ${esc(state.status.last_date || '--')}
        </div>`}
    </div>
  `;

  host.querySelector('[data-sync]')?.addEventListener('click', syncData);
  host.querySelector('[data-run-signal]')?.addEventListener('click', runSignal);
}

async function renderHistory() {
  const host = bodyEl.querySelector('[data-history]');
  const all = ['s1', 's2', 's3'].flatMap((sid) =>
    (state.signals[sid] || []).map((s) => ({ ...s, sid, meta: META[sid] })));
  all.sort((a, b) => (a.signal_date < b.signal_date ? 1 : -1));
  const items = all.slice(0, 12);

  if (!items.length) {
    host.innerHTML = `
      <div class="section-head"><div class="section-title">历史信号</div></div>
      ${emptyState({ iconName: 'zap', title: '还没有信号', desc: '生成一次信号，或等收盘后自动生成' })}`;
    return;
  }

  host.innerHTML = `
    <div class="section-head"><div class="section-title">历史信号</div></div>
    <div class="list">
      ${items.map((s) => `
        <div class="cell" style="cursor:default">
          <div class="cell-icon" style="color:${s.meta.color}">${icon('trend')}</div>
          <div class="cell-main">
            <div class="row" style="gap:6px">
              <span style="font-weight:600">${s.meta.name}</span>
              <span class="small muted">${esc(s.signal_date)} → ${esc(s.execute_date)}</span>
            </div>
            <div class="row mt-1" style="gap:6px;flex-wrap:wrap">
              ${Object.entries(s.weights || {}).map(([k, v]) =>
                `<span class="badge">${esc(k)} ${(v * 100).toFixed(0)}%</span>`).join('') || '<span class="small muted">空仓</span>'}
            </div>
          </div>
        </div>`).join('')}
    </div>
    <div class="center dim small" style="padding:8px 0 20px">
      信号与回测共用同一引擎 · 数据来自公开行情接口 · 不构成投资建议
    </div>
  `;
}

async function syncData() {
  if (state.syncing) return;
  state.syncing = true;
  await renderCurrent();
  try {
    const res = await api.post('/api/momentum/sync', {}, { timeout: 300000 });
    if (!res.success) throw new Error(res.msg || '同步失败');
    const failed = (res.failed || []).length;
    toast(failed ? `同步完成（${failed} 只失败，可重试）` : '同步完成');
    await loadStatus();
  } catch (e) {
    toast(e.message || '同步失败', { type: 'danger' });
  } finally {
    state.syncing = false;
    await renderCurrent();
  }
}

async function runSignal() {
  if (state.running) return;
  if (!dataReady()) {
    toast('请先同步历史数据', { type: 'danger' });
    return;
  }
  state.running = true;
  await renderCurrent();
  try {
    const res = await api.post('/api/momentum/signal/run', { push: true }, { timeout: 120000 });
    if (!res.success) throw new Error(res.msg || '生成失败');
    const n = res.count ?? (res.signals || []).length;
    toast(n > 0 ? `已生成 ${n} 条信号${res.signals?.some((s) => s.pushed) ? '，钉钉已推送' : ''}` : '本轮持仓无变化，无需调仓');
    await loadSignals();
  } catch (e) {
    toast(e.message || '生成失败', { type: 'danger' });
  } finally {
    state.running = false;
    await renderCurrent();
    await renderHistory();
  }
}

/* ---------- 回测区（数据就绪后自动跑一次） ---------- */

async function renderBacktest() {
  const host = bodyEl.querySelector('[data-bt]');
  if (!dataReady()) {
    host.innerHTML = `
      <div class="section-head"><div class="section-title">回测验证</div></div>
      ${emptyState({ iconName: 'backtest', title: '数据未就绪', desc: '同步历史数据后自动展示三策略回测' })}`;
    return;
  }
  host.innerHTML = `
    <div class="section-head"><div class="section-title">回测验证</div></div>
    <div class="dc-group"><div class="list" data-cards>${'<div class="skeleton sk-row"></div>'.repeat(3)}</div></div>
    <div data-chart></div>
  `;
  for (const sid of ['s1', 's2', 's3']) {
    try {
      const res = await api.get(`/api/momentum/backtest/${sid}`, null, { timeout: 120000 });
      if (!res.success) throw new Error(res.msg);
      state.bt[sid] = res;
      renderCard(host, sid);
    } catch (e) {
      state.bt[sid] = { error: e.message };
      renderCard(host, sid);
    }
  }
  renderChart(host);
}

function renderCard(host, sid) {
  const cardsHost = host.querySelector('[data-cards]');
  if (!cardsHost) return;
  const m = META[sid];
  const d = state.bt[sid];
  if (d?.error) {
    cardsHost.insertAdjacentHTML('beforeend', `
      <div class="cell" style="cursor:default">
        <div class="cell-main">
          <div style="font-weight:600">${m.name}</div>
          <div class="small" style="color:var(--down)">${esc(d.error)}</div>
        </div>
      </div>`);
    return;
  }
  const s = d.stats || {};
  cardsHost.insertAdjacentHTML('beforeend', `
    <div class="cell" style="cursor:default">
      <div class="cell-main">
        <div class="row" style="gap:6px;align-items:baseline">
          <span style="font-weight:600">${m.name}</span>
          <span class="small muted">${esc(s.start || '')} ~ ${esc(s.end || '')}</span>
        </div>
        <div class="row mt-1" style="gap:14px">
          <div><span class="small muted">年化 </span><span class="${cls(s.cagr)}" style="font-weight:600">${pct(s.cagr, { sign: true, digits: 1 })}</span></div>
          <div><span class="small muted">回撤 </span><span class="down" style="font-weight:600">${pct(s.mdd, { digits: 1 })}</span></div>
          <div><span class="small muted">夏普 </span><span style="font-weight:600">${has(s.sharpe) ? s.sharpe : '--'}</span></div>
          <div><span class="small muted">卡玛 </span><span style="font-weight:600">${has(s.calmar) ? s.calmar : '--'}</span></div>
        </div>
        <div class="row mt-1" style="gap:4px;flex-wrap:wrap">
          ${Object.entries(d.yearly || {}).map(([y, v]) =>
            `<span class="small ${cls(v)}">${y.slice(2)} ${pct(v, { sign: true, digits: 0 })}</span>`).join('')}
        </div>
      </div>
    </div>`);
}

function renderChart(host) {
  const chartHost = host.querySelector('[data-chart]');
  if (!chartHost) return;
  const series = ['s1', 's2', 's3'].filter((sid) => state.bt[sid]?.nav?.values?.length > 2);
  if (!series.length) return;
  const W = 360, H = 200, pad = { t: 14, r: 10, b: 18, l: 34 };
  const innerW = W - pad.l - pad.r, innerH = H - pad.t - pad.b;

  let t0 = Infinity, t1 = -Infinity, vmax = 0;
  for (const sid of series) {
    const d = state.bt[sid].nav;
    const ts = d.dates.map((x) => new Date(x).getTime());
    t0 = Math.min(t0, ...ts); t1 = Math.max(t1, ...ts);
    vmax = Math.max(vmax, ...d.values);
  }
  const X = (t) => pad.l + ((t - t0) / (t1 - t0 || 1)) * innerW;
  const Y = (v) => pad.t + innerH - (Math.log(v) / Math.log(vmax || 1)) * innerH;

  const colors = { s1: '#4f9cf9', s2: '#e0564f', s3: '#e6a23c' };
  const paths = series.map((sid) => {
    const d = state.bt[sid].nav;
    const pts = d.dates.map((x, i) => [X(new Date(x).getTime()), Y(d.values[i])]);
    return { sid, d: pts.map(([x, y], i) => `${i ? 'L' : 'M'}${x.toFixed(1)},${y.toFixed(1)}`).join(' ') };
  });

  const yearLabels = [];
  const y0 = new Date(t0).getFullYear(), y1 = new Date(t1).getFullYear();
  for (let y = y0; y <= y1; y++) {
    const t = new Date(`${y}-01-01`).getTime();
    if (t < t0 || t > t1) continue;
    yearLabels.push(`<text x="${X(t).toFixed(0)}" y="${H - 5}" fill="var(--text-3)" font-size="9" text-anchor="middle">${y}</text>`);
  }
  const gridLabels = [1, 2, 4, 8].filter((v) => v <= vmax).map((v) =>
    `<text x="${pad.l - 4}" y="${(Y(v) + 3).toFixed(0)}" fill="var(--text-3)" font-size="9" text-anchor="end">${v}</text>`).join('');

  chartHost.innerHTML = `
    <div class="card" style="padding:10px 8px 4px">
      <div class="small muted" style="padding:0 8px 6px">净值对比（对数坐标，起点=1）</div>
      <svg viewBox="0 0 ${W} ${H}" width="100%" preserveAspectRatio="xMidYMid meet" role="img">
        ${[1, 2, 4, 8].filter((v) => v <= vmax).map((v) =>
          `<line x1="${pad.l}" y1="${Y(v).toFixed(1)}" x2="${W - pad.r}" y2="${Y(v).toFixed(1)}" stroke="var(--separator)" stroke-width="0.5"/>`).join('')}
        ${gridLabels}
        ${yearLabels.join('')}
        ${paths.map((p) =>
          `<path d="${p.d}" fill="none" stroke="${colors[p.sid]}" stroke-width="1.8" stroke-linejoin="round"/>`).join('')}
      </svg>
      <div class="row" style="gap:14px;padding:2px 8px 8px;justify-content:center">
        ${series.map((sid) => `<span class="small"><span style="color:${colors[sid]}">●</span> ${META[sid].name}</span>`).join('')}
      </div>
    </div>
  `;
}

