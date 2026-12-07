/* ==========================================================================
 * 游龙 Agent v3 · 策略回测（二级页）
 * 输入代码 → 跑一次共振策略回测 → 汇总指标 + 资金曲线 + 交易明细。
 * 下方列出已保存的策略统计，便于横向比较胜率。
 * ========================================================================== */

import { api } from '../core/api.js';
import { esc } from '../core/dom.js';
import { icon } from '../core/icons.js';
import { lineSVG } from '../core/chart.js';
import { pct, price, cls, has, dateTime, yi } from '../core/format.js';
import { openPage } from '../core/router.js';
import { emptyState, toast } from '../core/ui.js';

export function open() {
  openPage({
    name: 'backtest',
    title: '策略回测',
    render: renderBacktest,
  });
}

async function renderBacktest(body) {
  body.innerHTML = `
    <div class="card">
      <div class="card-head"><div class="card-title">跑一次回测</div></div>
      <div class="row" style="gap:8px;margin-bottom:10px">
        <input class="form-input" data-code placeholder="代码，如 510300" inputmode="numeric" style="flex:1;height:40px">
        <input class="form-input" data-start placeholder="起始日 可选" style="width:130px;height:40px">
      </div>
      <button class="btn btn--primary btn--block" data-run>开始回测</button>
      <div class="form-hint">基于日线情绪-形态-趋势共振策略，计算历史买卖点与收益。</div>
    </div>
    <div data-result></div>
    <div class="section-head"><div class="section-title">已保存的策略统计</div></div>
    <div data-saved>${'<div class="skeleton sk-row"></div>'.repeat(4)}</div>
  `;

  const resultHost = body.querySelector('[data-result]');
  const runBtn = body.querySelector('[data-run]');

  runBtn.addEventListener('click', async () => {
    const code = body.querySelector('[data-code]').value.trim();
    const start = body.querySelector('[data-start]').value.trim();
    if (!code) { toast('请输入代码'); return; }

    runBtn.disabled = true;
    runBtn.textContent = '回测中…';
    resultHost.innerHTML = '<div class="skeleton sk-card" style="height:160px"></div>';

    try {
      const res = await api.get('/api/backtest', { code, start }, { timeout: 60000 });
      if (!res.success) throw new Error(res.msg || '回测失败');
      renderResult(resultHost, res);
    } catch (e) {
      resultHost.innerHTML = emptyState({ iconName: 'backtest', title: '回测失败', desc: e.message });
    } finally {
      runBtn.disabled = false;
      runBtn.textContent = '开始回测';
    }
  });

  loadSaved(body.querySelector('[data-saved]'));
}

function renderResult(host, res) {
  const s = res.summary || {};
  const trades = res.trades || [];
  const equity = res.equity || [];

  host.innerHTML = `
    <div class="card">
      <div class="card-head">
        <div class="card-title">${esc(res.code || res.name || '回测结果')}</div>
        <div class="card-sub" style="margin-left:auto">${trades.length} 笔交易</div>
      </div>
      <div class="metric-grid">
        ${metric('胜率', s.win_rate, '%')}
        ${metric('总收益', s.total_return_pct, '%')}
        ${metric('最大回撤', s.max_drawdown_pct, '%')}
      </div>
    </div>
    ${equity.length > 2 ? `
      <div class="card">
        <div class="card-head"><div class="card-title">资金曲线</div></div>
        <div class="chart-box" id="btChart"></div>
      </div>` : ''}
    ${trades.length ? `
      <div class="card">
        <div class="card-head"><div class="card-title">交易明细</div>
          <div class="card-sub" style="margin-left:auto">最近 ${Math.min(trades.length, 20)} 笔</div></div>
        <div class="list" style="box-shadow:none">
          ${trades.slice(-20).reverse().map((t) => {
            const pnl = Number(t.profit_pct ?? t.pnl_pct ?? 0);
            return `
              <div class="quote-row" style="min-height:50px">
                <div class="quote-id">
                  <div class="quote-name" style="font-size:14px">${esc(t.buy_date || '--')} → ${esc(t.sell_date || '持仓中')}</div>
                  <div class="quote-code">买 ${price(t.buy_price)} · 卖 ${price(t.sell_price)}</div>
                </div>
                <div class="quote-num">
                  <div class="quote-price num ${cls(pnl)}" style="font-size:15px">${has(pnl) ? pct(pnl, { sign: true }) : '--'}</div>
                </div>
              </div>`;
          }).join('')}
        </div>
      </div>` : ''}
  `;

  // 资金曲线（纯 SVG）
  const chartNode = host.querySelector('#btChart');
  if (chartNode && equity.length > 2) {
    const ys = equity.map((p) => Number(p.y || 0));
    const rising = ys[ys.length - 1] >= ys[0];
    chartNode.innerHTML = lineSVG({
      values: ys,
      labels: equity.map((p) => String(p.x || '').slice(5)),
      height: 200,
      color: rising ? 'var(--up)' : 'var(--down)',
    });
  }
}

function metric(label, value, unit) {
  return `
    <div class="metric">
      <div class="metric-label">${label}</div>
      <div class="metric-value ${cls(value)}">${has(value) ? Number(value).toFixed(2) : '--'}<span class="metric-unit">${unit}</span></div>
    </div>`;
}

async function loadSaved(host) {
  try {
    const res = await api.get('/api/strategy-stats');
    const items = res.data || [];
    if (!items.length) {
      host.innerHTML = emptyState({ iconName: 'backtest', title: '还没有保存的统计', desc: '回测后可在旧版页面保存，或等自动统计' });
      return;
    }
    host.innerHTML = `
      <div class="list">
        ${items.slice(0, 30).map((it) => {
          const win = Number(it.win_rate || 0);
          return `
            <div class="stat-row">
              <div class="cell-main">
                <div class="quote-name" style="font-size:14px">${esc(it.name || it.code || '')}</div>
                <div class="quote-code">${esc(it.code || '')} · ${it.trade_count || 0} 笔</div>
              </div>
              <div class="win-bar"><i style="width:${Math.max(0, Math.min(100, win))}%"></i></div>
              <div class="quote-num" style="min-width:52px">
                <div class="num ${win >= 50 ? 'up' : 'down'}" style="font-weight:700">${win.toFixed(0)}%</div>
                <div class="caption dim">胜率</div>
              </div>
            </div>`;
        }).join('')}
      </div>`;
  } catch (e) {
    host.innerHTML = emptyState({ iconName: 'backtest', title: '读取失败', desc: e.message });
  }
}
