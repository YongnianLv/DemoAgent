/* ==========================================================================
 * 游龙 Agent v3 · 数据中心（二级页）
 *
 * 同花顺 31 个模块按 4 组平铺，点进去看表格。
 * 手机上没有「宽表格」这回事：表格横向滚动 + 首列冻结（.dtable 已处理）。
 * ========================================================================== */

import { api } from '../core/api.js';
import { esc } from '../core/dom.js';
import { icon } from '../core/icons.js';
import { openPage } from '../core/router.js';
import { emptyState, toast } from '../core/ui.js';

const GROUP_NAMES = {
  funds: '资金流向',
  market: '市场数据',
  finance: '财务数据',
  rank: '数据排行',
};

let modulesCache = null;

export async function open() {
  openPage({
    name: 'datacenter',
    title: '数据中心',
    render: renderHome,
  });
}

async function renderHome(body) {
  body.innerHTML = `<div class="skeleton sk-card"></div>${'<div class="skeleton sk-row"></div>'.repeat(4)}`;

  try {
    if (!modulesCache) {
      const res = await api.get('/api/datacenter/modules');
      modulesCache = {
        modules: res.modules || {},
        groups: res.module_keys || {},
      };
    }
    const { modules, groups } = modulesCache;

    body.innerHTML = Object.entries(groups).map(([g, keys]) => `
      <div class="dc-group">
        <div class="dc-group-title">${esc(GROUP_NAMES[g] || g)}</div>
        <div class="dc-grid">
          ${keys.map((k) => `
            <button class="dc-item" data-module="${esc(k)}">${esc(modules[k]?.name || k)}</button>
          `).join('')}
        </div>
      </div>
    `).join('') + `
      <div class="center dim small" style="padding:8px 0 4px">
        共 ${Object.keys(modules).length} 个模块 · 数据来自同花顺
      </div>
      <div class="center dim small" style="padding:0 16px 12px;line-height:1.5">
        资金流为盘中实时；两融、龙虎榜、业绩类按日更新（T+1），
        每个模块底部标注「数据日期」，与刷新时间区分
      </div>
    `;

    body.querySelectorAll('[data-module]').forEach((btn) => {
      btn.addEventListener('click', () => openModule(btn.dataset.module, modules[btn.dataset.module]?.name || ''));
    });
  } catch (e) {
    body.innerHTML = emptyState({ iconName: 'datacenter', title: '加载失败', desc: e.message });
  }
}

const BOARDS = [
  { key: '', label: '即时' },
  { key: '3', label: '3日' },
  { key: '5', label: '5日' },
  { key: '10', label: '10日' },
  { key: '20', label: '20日' },
];

function openModule(module, name) {
  openPage({
    name: 'dc:' + module,
    title: name || module,
    params: { module },
    render: (body, params) => renderModule(body, params.module),
  });
}

async function renderModule(body, module) {
  const isFund = ['ggzjl', 'hyzjl', 'gnzjl'].includes(module);

  body.innerHTML = `
    ${isFund ? `
      <div class="seg mb-3" data-board style="margin-bottom:12px">
        ${BOARDS.map((b) => `<button class="seg-item ${b.key === '' ? 'is-active' : ''}" data-b="${b.key}">${b.label}</button>`).join('')}
      </div>` : ''}
    <div data-table>${'<div class="skeleton sk-row"></div>'.repeat(6)}</div>
  `;

  let board = '';

  const load = async () => {
    const host = body.querySelector('[data-table]');
    host.innerHTML = '<div class="skeleton sk-row"></div>'.repeat(6);
    try {
      const res = await api.get('/api/datacenter', { module, board }, { timeout: 30000 });
      if (!res.ok) throw new Error(res.msg || '该模块暂无数据');
      renderTable(host, res);
    } catch (e) {
      host.innerHTML = emptyState({ iconName: 'datacenter', title: '取不到数据', desc: e.message });
    }
  };

  body.querySelector('[data-board]')?.addEventListener('click', (e) => {
    const btn = e.target.closest('[data-b]');
    if (!btn || btn.dataset.b === board) return;
    board = btn.dataset.b;
    body.querySelectorAll('[data-b]').forEach((b) => b.classList.toggle('is-active', b.dataset.b === board));
    load();
  });

  await load();
}

function renderTable(host, res) {
  const rawCols = (res.columns || []).filter((c, i, arr) => arr.indexOf(c) === i);
  let rows = res.rows || [];

  if (!rows.length) {
    host.innerHTML = emptyState({ iconName: 'datacenter', title: '暂无数据', desc: '该模块当前没有可展示的记录' });
    return;
  }

  // 同花顺的表里常有「稀疏列」（如"序号"只有个别行有值）和全空列，
  // 直接渲染会出现一片空列、看起来像错位。按填充率收敛列。
  const filled = (c) => rows.reduce((n, r) => {
    const v = String(r[c] ?? '').trim();
    return n + (v && v !== '--' && v !== '-' ? 1 : 0);
  }, 0);

  const cols = rawCols.filter((c) => filled(c) >= Math.max(rows.length * 0.3, 2));

  const usefulRows = rows.filter((r) => cols.filter((c) => {
    const v = String(r[c] ?? '').trim();
    return v && v !== '--' && v !== '-';
  }).length >= 2);

  if (!cols.length || !usefulRows.length) {
    host.innerHTML = emptyState({ iconName: 'datacenter', title: '暂无数据', desc: '该模块当前没有可展示的记录' });
    return;
  }

  const useCols = cols.slice(0, 8);

  // 涨跌 / 资金类列按 A 股规范着色（红涨绿跌），否则整张表全是白字难扫读
  const numOf = (v) => {
    const s = String(v ?? '').replace(/[^\d.\-]/g, '');
    const x = Number(s);
    return Number.isFinite(x) ? x : null;
  };
  const colClass = (name, raw) => {
    if (!/涨跌|涨幅|跌幅|净额|净买|净流|净利|比率|换手/.test(name)) return '';
    const x = numOf(raw);
    if (x === null) return '';
    return x > 0 ? 'up' : x < 0 ? 'down' : '';
  };

  host.innerHTML = `
    <div class="table-wrap" style="max-height:calc(100vh - 148px);overflow:auto">
      <table class="dtable">
        <thead>
          <tr>${useCols.map((c) => `<th>${esc(c)}</th>`).join('')}</tr>
        </thead>
        <tbody>
          ${usefulRows.slice(0, 60).map((r) => `
            <tr>${useCols.map((c) => `<td class="${colClass(c, r[c])}">${esc(r[c] ?? '--')}</td>`).join('')}</tr>
          `).join('')}
        </tbody>
      </table>
    </div>
    <div class="center dim small" style="padding:10px 0">
      共 ${res.count || rows.length} 条
      · ${res.data_date ? `数据日期 ${esc(res.data_date)}` : '盘中实时'}
      · 更新于 ${esc(String(res.updated_at || '').slice(5))}
      ${usefulRows.length > 60 ? ' · 仅显示前 60 条' : ''}
    </div>
  `;
}
