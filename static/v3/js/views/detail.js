/* ==========================================================================
 * 游龙 Agent v3 · 标的详情（二级页）
 *
 * 不用新接口：行情从 /api/etf-data 搜，资金与走势从 /api/fund-flow 拿
 * （fund-flow 的 history 里同时有收盘价与主力净额，足够画一条像样的走势）。
 * ========================================================================== */

import { api } from '../core/api.js';
import { esc } from '../core/dom.js';
import { icon } from '../core/icons.js';
import { lineSVG } from '../core/chart.js';
import { pct, price, cls, yi, has, compact } from '../core/format.js';
import { openPage, switchTab } from '../core/router.js';
import { toast, confirmDialog } from '../core/ui.js';
import { store } from '../core/store.js';

/** 「万」字段 → 亿（实时行单位是元，历史行是万，按数量级判一次） */
const wanToYi = (v) => {
  const x = Number(v || 0);
  return Math.abs(x) > 1e6 ? x / 1e8 : x / 1e4;
};

/**
 * 打开标的详情。
 * @param {string} code
 * @param {string} name
 */
export function openSymbolDetail(code, name = '') {  if (!code) return;
  openPage({
    name: 'symbol:' + code,
    title: name || code,
    params: { code, name },
    render: (body, params) => renderDetail(body, params.code, params.name),
  });
}

async function renderDetail(body, code, name) {
  body.innerHTML = `
    <div class="card"><div class="skeleton sk-line" style="width:40%"></div>
      <div class="skeleton sk-line" style="width:70%;height:28px;margin-top:10px"></div></div>
    <div class="skeleton sk-card" style="height:180px"></div>
  `;

  const [flowRes, quoteRes] = await Promise.allSettled([
    api.get('/api/fund-flow', { code }, { timeout: 25000 }),
    api.get('/api/etf-data', { search: code, limit: 5 }),
  ]);

  const flow = flowRes.status === 'fulfilled' && flowRes.value?.success ? flowRes.value : null;
  const quoteRow = quoteRes.status === 'fulfilled'
    ? (quoteRes.value?.data || []).find((r) => String(r.code) === String(code)) || (quoteRes.value?.data || [])[0]
    : null;

  const displayName = flow?.name || quoteRow?.name || name || code;
  const today = flow?.today || {};
  const accum = flow?.accum || {};
  const history = (flow?.history || []).slice().reverse();   // 旧 → 新

  const px = quoteRow?.price ?? today.close;
  const chg = quoteRow?.change_percent ?? today.change_pct;
  const mainNet = Number(today.main_net_yi || 0);

  body.innerHTML = `
    <div class="card">
      <div class="row-between" style="align-items:flex-start">
        <div>
          <div style="font-size:20px;font-weight:750;letter-spacing:-.3px">${esc(displayName)}</div>
          <div class="small dim mt-1">${esc(code)}${flow?.is_etf ? ' · ETF' : quoteRow ? ' · 个股' : ''}</div>
        </div>
        <div style="text-align:right">
          <div class="num" style="font-size:26px;font-weight:750" >${price(px)}</div>
          <div class="${cls(chg)}" style="font-weight:650">${pct(chg, { sign: true })}</div>
        </div>
      </div>

      ${flow ? `
        <div class="row" style="gap:10px;margin-top:16px;align-items:baseline">
          <div>
            <div class="caption dim">今日主力净流入</div>
            <div class="bignum num ${cls(mainNet)}" style="font-size:26px">${yi(mainNet)}<span style="font-size:14px">亿</span></div>
          </div>
          <span class="ff-ratio ${cls(today.main_ratio)}" style="margin-left:auto">占比 ${pct(today.main_ratio, { sign: true })}</span>
        </div>
      ` : ''}
    </div>

    ${history.length > 3 ? `
      <div class="card">
        <div class="card-head">
          <div class="card-title">近 ${Math.min(history.length, 60)} 日走势</div>
          <div class="card-sub" style="margin-left:auto">收盘价</div>
        </div>
        <div class="chart-box" id="detailChart"></div>
      </div>
    ` : ''}

    ${flow ? `
      <div class="card">
        <div class="card-head"><div class="card-title">资金累计</div></div>
        <div class="accum-grid" style="margin-top:0">
          ${[['3日', accum['3d']], ['5日', accum['5d']], ['20日', accum['20d']], ['60日', accum['60d']]]
            .map(([l, v]) => `<div class="accum-item"><div class="accum-label">${l}</div>
              <div class="accum-value num ${cls(v)}">${yi(v)}</div></div>`).join('')}
        </div>

        <div class="flow-tiers">
          ${tier('超大单', wanToYi(today.super_net_wan), today.super_ratio)}
          ${tier('大单', Number(today.big_net_yi || 0), today.big_ratio)}
          ${tier('中单', wanToYi(today.mid_net_wan), today.mid_ratio)}
          ${tier('小单', wanToYi(today.small_net_wan), today.small_ratio)}
        </div>
      </div>
    ` : `<div class="card"><div class="empty"><div class="empty-desc">该标的暂无资金流数据</div></div></div>`}

    <div class="list">
      <div class="cell" data-act="money">
        <div class="cell-icon">${icon('money')}</div>
        <div class="cell-main"><div class="cell-label">打开资金流向</div>
          <div class="cell-desc">看完整历史与策略信号</div></div>
        <div class="cell-chevron">${icon('chevronRight')}</div>
      </div>
      <div class="cell" data-act="monitor">
        <div class="cell-icon">${icon('star')}</div>
        <div class="cell-main"><div class="cell-label">加入监控池</div>
          <div class="cell-desc">盘中触发信号时提醒</div></div>
        <div class="cell-chevron">${icon('chevronRight')}</div>
      </div>
      <div class="cell" data-act="ask">
        <div class="cell-icon">${icon('sparkles')}</div>
        <div class="cell-main"><div class="cell-label">问 AI</div>
          <div class="cell-desc">让 Agent 解读这只标的</div></div>
        <div class="cell-chevron">${icon('chevronRight')}</div>
      </div>
    </div>
  `;

  // 走势图（纯 SVG，不依赖图表库）
  const chartNode = body.querySelector('#detailChart');
  if (chartNode && history.length > 3) {
    const rows = history.slice(-60);
    const closes = rows.map((r) => Number(r.close || 0));
    const rising = closes[closes.length - 1] >= closes[0];
    chartNode.innerHTML = lineSVG({
      values: closes,
      labels: rows.map((r) => String(r.date || '').slice(5)),
      height: 190,
      color: rising ? 'var(--up)' : 'var(--down)',
    });
  }

  body.addEventListener('click', async (e) => {
    const cell = e.target.closest('[data-act]');
    if (!cell) return;
    const act = cell.dataset.act;

    if (act === 'money') {
      const { back } = await import('../core/router.js');
      back();
      setTimeout(() => switchTab('money'), 60);
      const moneyMod = await import('./money.js').catch(() => null);
      moneyMod?.focusSymbol?.(code);
      return;
    }

    if (act === 'monitor') {
      const ok = await confirmDialog(`把 ${displayName}（${code}）加入监控池？`, { okText: '加入' });
      if (!ok) return;
      try {
        await api.post('/api/watchlist/manual', { code, name: displayName });
        toast('已加入监控池');
      } catch (err) {
        toast(err.message || '加入失败', { type: 'danger' });
      }
      return;
    }

    if (act === 'ask') {
      sessionStorage.setItem('yl_ask_once', `${displayName}（${code}）现在怎么样？资金面如何？`);
      const { back } = await import('../core/router.js');
      back();
      setTimeout(() => switchTab('chat'), 60);
    }
  });
}

function tier(label, value, ratio) {
  const v = Number(value || 0);
  const r = Number(ratio || 0);
  const w = Math.min(Math.abs(r) * 4, 48);
  return `
    <div class="tier">
      <div class="tier-label">${label}</div>
      <div class="tier-track"><div class="tier-fill ${v >= 0 ? 'up' : 'down'}" style="width:${w}%"></div></div>
      <div class="tier-value num ${cls(v)}">${yi(v)}亿</div>
    </div>`;
}
