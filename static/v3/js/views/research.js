/* ==========================================================================
 *  * 游龙 Agent v3 · 研究闭环（二级页）
 *  *
 *  * 投资研究的三张「审计表」（分段切换）：
 *  *   ① 数据质量：数据源健康度 + K线缺口/异常值门禁 —— 其余一切数字的前提
 *  *   ② 信号归因：B 信号 1/5/20 日前向收益、胜率、基准超额、条件贡献
 *  *   ③ 组合目标：波动率目标 / 相关性约束 / 回撤熔断 作用后的目标持仓
 *  *   ④ 过拟合检验：walk-forward 样本外 + 参数敏感性热力图
 *  * ========================================================================== */

import { api } from '../core/api.js';
import { esc } from '../core/dom.js';
import { icon } from '../core/icons.js';
import { pct, cls, has } from '../core/format.js';
import { openPage } from '../core/router.js';
import { emptyState, toast, skeletonRows } from '../core/ui.js';
import { store } from '../core/store.js';

const state = {
  tab: 'quality',
  quality: null,
  attribution: null,
  portfolio: null,
  wf: null,
  sens: null,
  wfRunning: false,
  sensRunning: false,
  wfCode: '510300',
  sensCode: '510300',
  sensX: 'momentum_days',
  sensY: 'percentile',
  sensMetric: 'ret',
};

let bodyEl = null;

export function open() {
  openPage({
    name: 'research',
    title: '研究闭环',
    render: renderResearch,
  });
}

async function renderResearch(body) {
  bodyEl = body;
  body.innerHTML = `
    <div class="seg mb-3" data-seg style="margin-bottom:12px">
      <button class="seg-item is-active" data-tab="quality">数据质量</button>
      <button class="seg-item" data-tab="attr">信号归因</button>
      <button class="seg-item" data-tab="port">组合目标</button>
      <button class="seg-item" data-tab="wf">过拟合检验</button>
    </div>
    <div data-view></div>
  `;

  body.querySelector('[data-seg]').addEventListener('click', (e) => {
    const btn = e.target.closest('[data-tab]');
    if (!btn || btn.dataset.tab === state.tab) return;
    state.tab = btn.dataset.tab;
    body.querySelectorAll('[data-tab]').forEach((b) =>
      b.classList.toggle('is-active', b.dataset.tab === state.tab));
    renderView();
  });

  renderView();
}

function renderView() {
  const host = bodyEl.querySelector('[data-view]');
  if (state.tab === 'quality') renderQuality(host);
  else if (state.tab === 'attr') renderAttr(host);
  else if (state.tab === 'port') renderPort(host);
  else renderWf(host);
}

/* ==========================================================================
 *  ① 数据质量门禁
 * ========================================================================== */

async function renderQuality(host) {
  host.innerHTML = skeletonRows(4);
  try {
    const res = await api.get('/api/quality', null, { timeout: 90000 });
    state.quality = res;
  } catch (e) {
    host.innerHTML = emptyState({ iconName: 'info', title: '质量报告获取失败', desc: e.message });
    return;
  }

  const q = state.quality;
  const sources = Object.entries(q.sources || {});
  const details = Object.values(q.details || {});
  const fails = details.filter((d) => d.status === 'fail');
  const warns = details.filter((d) => d.status === 'warn');
  const overall = q.overall === 'pass' ? 'pass' : q.overall;

  const statusBadge = (s) => {
    if (s === 'healthy' || s === 'pass') return '<span class="badge badge--up">正常</span>';
    if (s === 'degraded' || s === 'warn') return '<span class="badge badge--gold">警告</span>';
    return '<span class="badge badge--down">异常</span>';
  };

  host.innerHTML = `
    <div class="card">
      <div class="card-head">
        <div class="card-title">门禁总览</div>
        <div class="card-sub" style="margin-left:auto">${esc(q.generated_at || '')}</div>
      </div>
      <div class="metric-grid">
        ${metric('检查标的', q.checked, '')}
        ${metric('异常', fails.length, ' 个')}
        ${metric('警告', warns.length, ' 个')}
      </div>
      <div class="flow-hint mt-2" style="margin-bottom:0">
        ${icon(overall === 'pass' ? 'check' : 'info')}
        <div>
          总体状态 <b>${statusBadge(overall)}</b> —— 异常标的的信号/回测数字不可信；
          缺口会被回测拒绝，源断连会被调度器跳过。
        </div>
      </div>
    </div>

    <div class="section-head"><div class="section-title">数据源健康度</div></div>
    ${sources.length ? `
      <div class="list">
        ${sources.map(([name, s]) => `
          <div class="cell" style="cursor:default">
            <div class="cell-main">
              <div class="cell-label">${esc(name)}</div>
              <div class="cell-desc">
                近 ${s.requests} 次请求 · 失败率 ${(s.fail_rate * 100).toFixed(1)}%
                · 平均延迟 ${s.avg_latency.toFixed(2)}s
              </div>
            </div>
            <div class="cell-value">${statusBadge(s.status)}</div>
          </div>`).join('')}
      </div>` : emptyState({ iconName: 'info', title: '暂无请求记录', desc: '页面使用一段时间后这里会出现各数据源健康度' })}

    <div class="section-head"><div class="section-title">标的明细</div></div>
    ${details.length ? `
      <div class="list">
        ${details.slice(0, 30).map((d) => `
          <div class="cell" style="cursor:default">
            <div class="cell-main">
              <div class="cell-label">${esc(d.code)}${d.rows ? ` · ${d.rows} 根` : ''}</div>
              <div class="cell-desc">${(d.issues || []).map(esc).join('；') || '无问题'}</div>
            </div>
            <div class="cell-value">${statusBadge(d.status)}</div>
          </div>`).join('')}
      </div>` : emptyState({ iconName: 'monitor', title: '监控池为空', desc: '先构建监控池后再看质量门禁' })}
    <div class="center dim small" style="padding:8px 0 20px">
      ${details.length} 个标的已检查（上限 80）· 交易日历来自上证指数日K
    </div>
  `;
}

/* ==========================================================================
 *  ② 信号归因
 * ========================================================================== */

async function renderAttr(host) {
  host.innerHTML = skeletonRows(4);
  let res = null;
  try {
    res = await api.get('/api/attribution/signals');
  } catch (e) {
    host.innerHTML = emptyState({ iconName: 'info', title: '归因报告获取失败', desc: e.message });
    return;
  }

  const evals = res.evals || [];
  const summary = res.summary || {};
  const byType = summary.by_type || {};
  const byCond = summary.by_condition || {};
  const mature = evals.filter((e) => e.ret_20d !== null && e.ret_20d !== undefined);
  const isAdmin = store.get('user')?.role === 'admin';

  if (!evals.length) {
    host.innerHTML = `
      ${emptyState({ iconName: 'zap', title: '还没有归因数据', desc: '调度器会在每日收盘扫描后自动归因；归因表的价值随信号样本量增长' })}
      ${isAdmin ? '<div style="padding:0 16px"><button class="btn btn--primary btn--block" data-recompute>立即计算一次</button></div>' : ''}
    `;
    host.querySelector('[data-recompute]')?.addEventListener('click', recompute);
    return;
  }

  const h20 = (byType.resonance_daily || {}).h20 || {};
  const ex = (byType.resonance_daily || {}).excess_20d || {};

  host.innerHTML = `
    <div class="card">
      <div class="card-head">
        <div class="card-title">信号审判表</div>
        <div class="card-sub" style="margin-left:auto">基准 ${esc(summary.benchmark || 'sh000001')}</div>
      </div>
      <div class="metric-grid">
        ${metric('已评估', mature.length, ' 条')}
        ${metric('20日胜率', h20.win_rate != null ? h20.win_rate * 100 : null, '%')}
        ${metric('20日期望', h20.mean != null ? h20.mean * 100 : null, '%')}
      </div>
      ${ex.mean != null ? `
        <div class="metric-grid mt-2">
          ${metric('超额均值', ex.mean * 100, '%')}
          ${metric('超额胜率', ex.win_rate != null ? ex.win_rate * 100 : null, '%')}
          ${metric('样本', ex.n, ' 条')}
        </div>` : ''}
      <div class="flow-hint mt-2" style="margin-bottom:0">
        ${icon('info')} 入场价 = 信号日次日开盘；只统计已走完 20 个交易日的信号（无未来函数）。
      </div>
    </div>

    ${Object.keys(byCond).length ? `
    <div class="section-head"><div class="section-title">条件贡献（20日收益）</div></div>
    <div class="list">
      ${Object.entries(byCond).map(([name, c]) => `
        <div class="cell" style="cursor:default">
          <div class="cell-main">
            <div class="cell-label">${esc(name)}</div>
            <div class="cell-desc">${c.n} 条样本</div>
          </div>
          <div class="cell-value">
            <span class="num ${cls(c.mean)}" style="font-weight:700">
              ${c.mean != null ? pct(c.mean, { sign: true }) : '--'}
            </span>
            <span class="small dim"> · 胜率 ${c.win_rate != null ? (c.win_rate * 100).toFixed(0) + '%' : '--'}</span>
          </div>
        </div>`).join('')}
    </div>` : ''}

    <div class="section-head">
      <div class="section-title">逐条明细</div>
      ${isAdmin ? '<button class="section-more" data-recompute>重算</button>' : ''}
    </div>
    <div class="list">
      ${mature.slice().reverse().slice(0, 30).map((e) => `
        <div class="cell" style="cursor:default">
          <div class="cell-main">
            <div class="cell-label">${esc(e.name || e.code)} <span class="small dim">${esc(e.date)}</span></div>
            <div class="cell-desc">入场 ${has(e.entry) ? e.entry : '--'} · 主力净占比 ${has(e.main_ratio) ? e.main_ratio + '%' : '--'}</div>
          </div>
          <div class="cell-value">
            <div class="num ${cls(e.ret_20d)}" style="font-weight:700">
              ${e.ret_20d != null ? pct(e.ret_20d, { sign: true }) : '--'}
            </div>
            <div class="small dim">20日</div>
          </div>
        </div>`).join('')}
    </div>
    <div class="center dim small" style="padding:8px 0 20px">
      归因由调度器每日收盘后自动增量计算 · 更新于 ${esc(res.updated_at || '--')}
    </div>
  `;

  host.querySelector('[data-recompute]')?.addEventListener('click', recompute);
}

async function recompute() {
  try {
    toast('正在重算归因…');
    const res = await api.post('/api/attribution/signals', {}, { timeout: 120000 });
    toast(`重算完成：新增 ${res.evaluated ?? 0} 条`);
    renderView();
  } catch (e) {
    toast(e.message || '重算失败', { type: 'danger' });
  }
}

/* ==========================================================================
 *  ③ 组合目标
 * ========================================================================== */

async function renderPort(host) {
  host.innerHTML = skeletonRows(3);
  let res = null;
  try {
    res = await api.get('/api/portfolio/target', null, { timeout: 60000 });
  } catch (e) {
    host.innerHTML = emptyState({ iconName: 'info', title: '组合目标获取失败', desc: e.message });
    return;
  }

  const t = res.target || {};
  const weights = Object.entries(t.weights || {});
  const reasons = t.reasons || [];
  const isAdmin = store.get('user')?.role === 'admin';

  host.innerHTML = `
    <div class="card">
      <div class="card-head">
        <div class="card-title">目标持仓</div>
        <div class="card-sub" style="margin-left:auto">
          ${t.risk_off ? '<span class="badge badge--down">回撤熔断中</span>' : '<span class="badge badge--up">正常运行</span>'}
        </div>
      </div>
      ${weights.length ? `
        <div class="list" style="box-shadow:none;margin-bottom:10px">
          ${weights.map(([code, w]) => `
            <div class="cell" style="cursor:default">
              <div class="cell-main"><div class="cell-label">${esc(code)}</div></div>
              <div class="cell-value num" style="font-weight:700">${(w * 100).toFixed(1)}%</div>
            </div>`).join('')}
        </div>` : '<div class="form-hint mb-2">当前无候选信号，全现金。</div>'}
      <div class="metric-grid">
        ${metric('风险仓位', 1 - (t.cash || 0), '')}
        ${metric('现金', t.cash, '')}
        ${metric('波动缩仓', t.scale != null ? t.scale : 1, '')}
      </div>
      ${reasons.length ? `
        <div class="flow-hint mt-2" style="margin-bottom:0">
          ${icon('info')}
          <div>${reasons.map(esc).join('<br>')}</div>
        </div>` : ''}
    </div>
    ${isAdmin ? `
    <div style="padding:0 16px 20px">
      <button class="btn btn--primary btn--block" data-confirm>确认该目标持仓（写入组合状态）</button>
      <div class="form-hint" style="text-align:center">确认后作为组合净值跟踪的基准；组合层每天可重算。</div>
    </div>` : ''}
  `;

  host.querySelector('[data-confirm]')?.addEventListener('click', async () => {
    try {
      await api.post('/api/portfolio/target', {}, { timeout: 60000 });
      toast('已确认目标持仓');
      renderView();
    } catch (e) {
      toast(e.message || '确认失败', { type: 'danger' });
    }
  });
}

/* ==========================================================================
 *  ④ 过拟合检验（walk-forward + 参数敏感性）
 * ========================================================================== */

const WF_DESC = {
  momentum_days: '动量天数',
  momentum_min_pct: '动量下限%',
  percentile: '分位阈值',
  weak_days: '转弱天数',
};

function renderWf(host) {
  host.innerHTML = `
    <div class="card">
      <div class="card-head"><div class="card-title">Walk-Forward 样本外验证</div></div>
      <div class="row" style="gap:8px;margin-bottom:10px">
        <input class="form-input" data-wf-code value="${esc(state.wfCode)}" placeholder="代码，如 510300" inputmode="numeric" style="flex:1;height:40px">
        <button class="btn btn--primary" data-wf-run ${state.wfRunning ? 'disabled' : ''}>
          ${state.wfRunning ? '运行中…' : '运行'}
        </button>
      </div>
      <div class="form-hint">
        滚动训练窗网格选参（夏普最高）→ 紧随的验证窗做样本外检验；拼接 OOS 净值才是可信期望。
        数据取 DuckDB 仓库（可复现），训练约 480 日 / 验证 120 日。
      </div>
      <div data-wf-result class="mt-2"></div>
    </div>

    <div class="card">
      <div class="card-head"><div class="card-title">参数敏感性热力图</div></div>
      <div class="row" style="gap:8px;margin-bottom:8px;flex-wrap:wrap">
        <input class="form-input" data-sens-code value="${esc(state.sensCode)}" style="flex:1;min-width:120px;height:40px" placeholder="代码">
        <select class="form-input" data-sens-x style="width:130px;height:40px">
          ${Object.entries(WF_DESC).map(([k, label]) =>
            `<option value="${k}" ${k === state.sensX ? 'selected' : ''}>${label}</option>`).join('')}
        </select>
        <select class="form-input" data-sens-y style="width:130px;height:40px">
          ${Object.entries(WF_DESC).map(([k, label]) =>
            `<option value="${k}" ${k === state.sensY ? 'selected' : ''}>${label}</option>`).join('')}
        </select>
        <select class="form-input" data-sens-metric style="width:90px;height:40px">
          <option value="ret" ${state.sensMetric === 'ret' ? 'selected' : ''}>收益</option>
          <option value="sharpe" ${state.sensMetric === 'sharpe' ? 'selected' : ''}>夏普</option>
          <option value="mdd" ${state.sensMetric === 'mdd' ? 'selected' : ''}>回撤</option>
        </select>
      </div>
      <button class="btn btn--primary btn--block" data-sens-run ${state.sensRunning ? 'disabled' : ''}>
        ${state.sensRunning ? '计算中…' : '生成热力图'}
      </button>
      <div class="form-hint">邻域衰减率高 = 参数微调结果剧变 = 过拟合实锤。</div>
      <div data-sens-result class="mt-2"></div>
    </div>
  `;

  host.querySelector('[data-wf-run]')?.addEventListener('click', runWalkForward);
  host.querySelector('[data-sens-run]')?.addEventListener('click', runSensitivity);

  if (state.wf) renderWfResult(host.querySelector('[data-wf-result]'), state.wf);
  if (state.sens) renderSensResult(host.querySelector('[data-sens-result]'), state.sens);
}

async function runWalkForward() {
  const code = bodyEl.querySelector('[data-wf-code]').value.trim();
  if (!code) { toast('请输入代码'); return; }
  state.wfCode = code;
  state.wfRunning = true;
  renderView();
  try {
    const res = await api.get('/api/research/walkforward', { code }, { timeout: 300000 });
    if (!res.success) throw new Error(res.msg || '运行失败');
    state.wf = res;
    renderWfResult(bodyEl.querySelector('[data-wf-result]'), res);
  } catch (e) {
    bodyEl.querySelector('[data-wf-result]').innerHTML =
      emptyState({ iconName: 'info', title: 'Walk-Forward 失败', desc: e.message });
  } finally {
    state.wfRunning = false;
    const btn = bodyEl.querySelector('[data-wf-run]');
    if (btn) { btn.disabled = false; btn.textContent = '运行'; }
  }
}

function renderWfResult(host, res) {
  const s = res.summary || {};
  const folds = res.folds || [];
  if (!folds.length) {
    host.innerHTML = emptyState({ iconName: 'info', title: '数据不足', desc: '日线数据不够切出训练/验证窗（需约 600 个交易日）' });
    return;
  }
  const eq = res.oos_equity || [];
  const navSVG = eq.length > 2 ? simpleLine(eq) : '';

  host.innerHTML = `
    <div class="metric-grid">
      ${metric('OOS 总收益', s.total_return != null ? s.total_return * 100 : null, '%')}
      ${metric('OOS 夏普', s.sharpe, '')}
      ${metric('OOS 回撤', s.mdd != null ? s.mdd * 100 : null, '%')}
    </div>
    ${navSVG ? `<div class="chart-box mt-2" style="background:var(--surface-2);border-radius:var(--r-sm);padding:8px">${navSVG}</div>` : ''}
    <div class="small dim mt-1" style="text-align:center">${s.folds} 折 · ${s.trades} 笔交易（拼接 OOS 净值）</div>
    <div class="list mt-2" style="box-shadow:none">
      ${folds.slice(-8).reverse().map((f) => `
        <div class="cell" style="cursor:default">
          <div class="cell-main">
            <div class="cell-label">${esc(f.test_start)} ~ ${esc(f.test_end)}</div>
            <div class="cell-desc">${Object.entries(f.params || {}).map(([k, v]) => `${WF_DESC[k] || k}=${v}`).join(' · ')}</div>
          </div>
          <div class="cell-value">
            <span class="num ${cls(f.oos_ret)}" style="font-weight:700">${pct(f.oos_ret, { sign: true })}</span>
            <span class="small dim"> 夏普 ${f.oos_sharpe}</span>
          </div>
        </div>`).join('')}
    </div>
  `;
}

async function runSensitivity() {
  const code = bodyEl.querySelector('[data-sens-code]').value.trim();
  state.sensCode = code || state.sensCode;
  state.sensX = bodyEl.querySelector('[data-sens-x]').value;
  state.sensY = bodyEl.querySelector('[data-sens-y]').value;
  state.sensMetric = bodyEl.querySelector('[data-sens-metric]').value;
  if (state.sensX === state.sensY) { toast('两个参数维度不能相同'); return; }
  state.sensRunning = true;
  renderView();
  try {
    const res = await api.get('/api/research/sensitivity', {
      code: state.sensCode, x: state.sensX, y: state.sensY, metric: state.sensMetric,
    }, { timeout: 300000 });
    if (!res.success) throw new Error(res.msg || '计算失败');
    state.sens = res;
    renderSensResult(bodyEl.querySelector('[data-sens-result]'), res);
  } catch (e) {
    bodyEl.querySelector('[data-sens-result]').innerHTML =
      emptyState({ iconName: 'info', title: '敏感性计算失败', desc: e.message });
  } finally {
    state.sensRunning = false;
    const btn = bodyEl.querySelector('[data-sens-run]');
    if (btn) { btn.disabled = false; btn.textContent = '生成热力图'; }
  }
}

function renderSensResult(host, res) {
  const xs = res.x_values || [];
  const ys = res.y_values || [];
  const z = res.z || [];
  if (!z.length || !z[0].length) {
    host.innerHTML = emptyState({ iconName: 'info', title: '无数据' });
    return;
  }
  const vals = z.flat().filter((v) => v !== null && v !== undefined);
  const vmin = Math.min(...vals), vmax = Math.max(...vals);

  // 最优格中心 + 邻域衰减
  const b = res.best || {};
  const cx = xs.indexOf(b.x), cy = ys.indexOf(b.y);
  const decay = (res.decay != null && res.decay.decay != null) ? res.decay : null;

  host.innerHTML = `
    ${heatTable(xs, ys, z, vmin, vmax, cx, cy)}
    <div class="small dim mt-1" style="text-align:center">
      最优 ${WF_DESC[res.x_key] || res.x_key}=${b.x} · ${WF_DESC[res.y_key] || res.y_key}=${b.y}（${res.metric === 'ret' ? '收益' : res.metric === 'sharpe' ? '夏普' : '回撤'} ${b.value != null ? b.value.toFixed(3) : '--'}）
      ${decay ? ` · 邻域衰减率 ${(decay.decay * 100).toFixed(0)}%${decay.decay > 0.5 ? '（过拟合风险高）' : '（稳健）'}` : ''}
    </div>
  `;
}

function heatColor(v, vmin, vmax) {
  if (vmax <= vmin) return 'var(--raised)';
  const p = (v - vmin) / (vmax - vmin);
  // 深蓝(低) → 品牌蓝 → 红(高)，随主题变量自动适配明暗
  const hue = 220 - p * 220;
  return `hsl(${hue}, 65%, ${28 + p * 14}%)`;
}

function heatTable(xs, ys, z, vmin, vmax, cx, cy) {
  const fmt = (v) => (v == null ? '--' : (Math.abs(v) >= 100 ? v.toFixed(0) : v.toFixed(2)));
  return `
    <div class="table-wrap" style="border:.5px solid var(--separator)">
      <table class="dtable">
        <tr>
          <th>${WF_DESC[state.sensY] || state.sensY} \\ ${WF_DESC[state.sensX] || state.sensX}</th>
          ${xs.map((x) => `<th>${esc(String(x))}</th>`).join('')}
        </tr>
        ${ys.map((yv, yi) => `
          <tr>
            <th>${esc(String(yv))}</th>
            ${xs.map((xv, xi) => `
              <td style="background:${heatColor(z[yi][xi], vmin, vmax)};color:${z[yi] && z[yi][xi] != null && ((z[yi][xi] - vmin) / (vmax - vmin || 1)) > 0.72 ? '#fff' : 'var(--text)'};font-weight:${xi === cx && yi === cy ? 800 : 500};outline:${xi === cx && yi === cy ? '1.5px solid var(--accent)' : 'none'}">
                ${fmt(z[yi][xi])}
              </td>`).join('')}
          </tr>`).join('')}
      </table>
    </div>
  `;
}

/* ---------- 工具 ---------- */

function metric(label, value, unit) {
  const v = has(value) ? Number(value) : null;
  return `
    <div class="metric">
      <div class="metric-label">${label}</div>
      <div class="metric-value ${cls(v)}">${v === null ? '--' : (Math.abs(v) >= 100 ? v.toFixed(0) : v.toFixed(1))}<span class="metric-unit">${unit}</span></div>
    </div>`;
}

function simpleLine(values) {
  const W = 360, H = 120, pad = 8;
  const vmin = Math.min(...values), vmax = Math.max(...values);
  const X = (i) => pad + (i / (values.length - 1 || 1)) * (W - pad * 2);
  const Y = (v) => pad + (1 - (v - vmin) / (vmax - vmin || 1)) * (H - pad * 2);
  const d = values.map((v, i) => `${i ? 'L' : 'M'}${X(i).toFixed(1)},${Y(v).toFixed(1)}`).join(' ');
  const color = values[values.length - 1] >= values[0] ? 'var(--up)' : 'var(--down)';
  return `<svg viewBox="0 0 ${W} ${H}" width="100%" preserveAspectRatio="none">
    <path d="${d}" fill="none" stroke="${color}" stroke-width="1.8"/>
  </svg>`;
}
