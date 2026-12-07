/* ==========================================================================
 * 游龙 Agent v3 · Agent 桥
 *
 * 职责（页面不直接处理 SSE）：
 *   1. streamChat()：发问 + 解析 SSE 事件流；
 *   2. renderCard()：把工具结果渲染成原生卡片（8 种通用类型）；
 *   3. runAction()：执行 Agent 下发的动作（navigate 等）——「Agent 驱动 UI」的落点；
 *   4. markdown()：安全渲染回答（escape-first）。
 *
 * 新增卡片类型只需在 CARD_RENDERERS 里加一个函数，后端 card_* 同步即可。
 * ========================================================================== */

import { esc, el, safeUrl } from './core/dom.js';
import { apiBase } from './core/api.js';
import { icon } from './core/icons.js';
import { pct, price, yi, cls, has, dateTime, compact, sigName } from './core/format.js';
import { getContext } from './core/store.js';
import { toast } from './core/ui.js';

/* ==========================================================================
 * SSE 流式对话
 * ========================================================================== */

/**
 * 发送一条消息并消费事件流。
 * @param {object} opts
 * @param {string} opts.question
 * @param {object} opts.context   { page, symbol }
 * @param {Function} opts.onEvent 每个事件回调（可选，用于外部显示状态）
 * @returns {Promise<{answer:string, cards:Array, actions:Array, llmUsed:boolean}>}
 */
export async function streamChat({ question, context, onEvent, signal }) {
  const ctx = { ...getContext(), ...(context || {}) };

  const res = await fetch(apiBase() + '/api/agent/chat-stream', {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ question, context: ctx }),
    signal,
  });

  if (res.status === 401) {
    window.dispatchEvent(new CustomEvent('yl:auth-expired'));
    throw new Error('登录已过期');
  }
  if (!res.ok) throw new Error('请求失败（' + res.status + '）');
  if (!res.body?.getReader) throw new Error('当前浏览器不支持流式响应');

  const reader = res.body.getReader();
  const decoder = new TextDecoder('utf-8');
  let buffer = '';
  let answer = '';
  const cards = [];
  const actions = [];
  let llmUsed = false;

  const handle = (payload) => {
    if (payload === '[DONE]') return;
    let ev;
    try { ev = JSON.parse(payload); } catch (e) { return; }

    onEvent?.(ev);

    switch (ev.type) {
      case 'delta':
        answer += ev.text || '';
        break;
      case 'reset':
        answer = '';
        break;
      case 'tool_end':
        if (ev.card) cards.push(ev.card);
        (ev.actions || []).forEach((a) => a && actions.push(a));
        break;
      case 'done':
        answer = ev.answer || answer;
        llmUsed = !!ev.llm_used;
        break;
      case 'error':
        throw new Error(ev.msg || '处理失败');
    }
  };

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    let idx;
    while ((idx = buffer.search(/\r?\n\r?\n/)) >= 0) {
      const chunk = buffer.slice(0, idx);
      buffer = buffer.slice(idx).replace(/^\r?\n\r?\n/, '');
      for (const line of chunk.split(/\r?\n/)) {
        if (line.startsWith('data:')) handle(line.slice(5).trim());
      }
    }
  }
  if (buffer.trim()) {
    for (const line of buffer.split(/\r?\n/)) {
      if (line.startsWith('data:')) handle(line.slice(5).trim());
    }
  }

  return { answer, cards, actions, llmUsed };
}

/* ==========================================================================
 * 动作执行（Agent → UI）
 * ========================================================================== */

export async function runAction(action) {
  if (!action || !action.type) return;

  if (action.type === 'navigate') {
    const { switchTab, openPage } = await import('./core/router.js');
    const page = action.page;
    const params = action.params || {};

    // 主 tab 直接切
    if (['home', 'market', 'money', 'monitor', 'chat'].includes(page)) {
      await switchTab(page);
      if (params.code) {
        const mod = await import(`./views/${page}.js`).catch(() => null);
        mod?.focusSymbol?.(params.code);
      }
      return;
    }

    // 次级页：交给对应视图模块
    const mod = await import(`./views/${page}.js`).catch(() => null);
    if (mod?.open) {
      mod.open(params);
    } else {
      toast('该页面暂未开放');
    }
    return;
  }

  if (action.type === 'open_symbol') {
    const { openSymbolDetail } = await import('./views/detail.js');
    openSymbolDetail(action.code, action.name || '');
  }
}

/* ==========================================================================
 * 卡片渲染
 * ========================================================================== */

const chgBadge = (v) => `<span class="badge ${cls(v) === 'up' ? 'badge--up' : cls(v) === 'down' ? 'badge--down' : ''}">${pct(v, { sign: true })}</span>`;

function quotesCard(card) {
  const all = card.rows || [];
  // 卡片里最多 8 行：再多就会把整条回答顶出屏幕
  const rows = all.slice(0, 8).map((r) => `
    <div class="quote-row" data-code="${esc(r.code)}" data-name="${esc(r.name)}">
      <div class="quote-id">
        <div class="quote-name">${esc(r.name || r.code)}</div>
        <div class="quote-code">${esc(r.code || '')}${r.sub ? ' · ' + esc(r.sub) : ''}</div>
      </div>
      <div class="quote-num">
        <div class="quote-price num">${price(r.price)}</div>
        <div class="quote-chg ${cls(r.change_pct)}">${pct(r.change_pct, { sign: true })}</div>
      </div>
    </div>
  `).join('');

  return `
    <div class="agent-card">
      <div class="agent-card-head">${icon('market')}<span>${esc(card.title || '行情')}</span></div>
      <div class="quote-list">${rows || `<div class="empty"><div class="empty-desc">暂无数据</div></div>`}</div>
      ${all.length > 8 ? `<div class="center dim caption" style="padding:6px 0 8px">另有 ${all.length - 8} 条，可打开列表页查看</div>` : ''}
    </div>`;
}

function metricsCard(card) {
  const items = (card.items || []).map((m) => `
    <div class="metric">
      <div class="metric-label">${esc(m.label)}</div>
      <div class="metric-value ${m.trend === 'up' ? 'up' : m.trend === 'down' ? 'down' : ''}">
        ${esc(String(m.value ?? '--'))}<span class="metric-unit">${esc(m.unit || '')}</span>
      </div>
      ${m.hint ? `<div class="metric-hint">${esc(m.hint)}</div>` : ''}
    </div>
  `).join('');

  return `
    <div class="agent-card">
      <div class="agent-card-head">${icon('layers')}<span>${esc(card.title || '指标')}</span></div>
      <div class="metric-grid" style="grid-template-columns:repeat(2,1fr)">${items}</div>
    </div>`;
}

function rankCard(card) {
  const all = card.rows || [];
  const rows = all.slice(0, 8).map((r, i) => `
    <div class="quote-row quote-row--rank" data-code="${esc(r.code)}" data-name="${esc(r.name)}" style="min-height:52px">
      <div style="font-size:12px;color:var(--text-3);text-align:center">${i + 1}</div>
      <div class="quote-id">
        <div class="quote-name">${esc(r.name || r.code)}${r.kind ? ` <span class="badge" style="margin-left:4px">${esc(r.kind)}</span>` : ''}</div>
        <div class="quote-code">${esc(r.code || '')}</div>
      </div>
      <div class="quote-num">
        <div class="quote-price num ${cls(r.value)}" style="font-size:15px">${esc(r.value_text || yi(r.value))}</div>
        <div class="quote-chg ${cls(r.change_pct)}">${pct(r.change_pct, { sign: true })}</div>
      </div>
    </div>
  `).join('');

  return `
    <div class="agent-card">
      <div class="agent-card-head">${icon('trendUp')}<span>${esc(card.title || '排行')}</span></div>
      <div class="quote-list">${rows}</div>
      ${all.length > 8 ? `<div class="center dim caption" style="padding:6px 0 8px">另有 ${all.length - 8} 条</div>` : ''}
    </div>`;
}

function signalsCard(card) {
  const rows = (card.rows || []).map((r) => `
    <div class="sig-row" data-code="${esc(r.code)}" data-name="${esc(r.name)}">
      <div class="sig-time">${esc(dateTime(r.time).slice(-5) || '--')}</div>
      <div class="grow">
        <div class="row" style="gap:6px">
          <span class="quote-name">${esc(r.name || r.code)}</span>
          <span class="badge badge--up">${esc(sigName(r.type))}</span>
        </div>
        <div class="quote-code">${esc(r.code || '')}${r.price ? ` · ${price(r.price)}` : ''}</div>
      </div>
      <div class="cell-chevron">${icon('chevronRight')}</div>
    </div>
  `).join('');

  return `
    <div class="agent-card">
      <div class="agent-card-head">${icon('zap')}<span>${esc(card.title || '信号')}</span></div>
      ${rows ? `<div>${rows}</div>` : '<div class="empty"><div class="empty-desc">暂无信号</div></div>'}
    </div>`;
}

function newsCard(card) {
  const rows = (card.rows || []).map((r) => {
    const url = safeUrl(r.url);
    return `
      <a class="cell" href="${esc(url || 'javascript:void(0)')}" ${url ? 'target="_blank" rel="noopener"' : ''} style="align-items:flex-start">
        <div class="cell-main">
          <div class="cell-label" style="line-height:1.5;font-size:14px">${esc(r.title)}</div>
          <div class="cell-desc">${esc(r.source || '')}${r.time ? ' · ' + esc(dateTime(r.time)) : ''}</div>
        </div>
      </a>`;
  }).join('');

  return `
    <div class="agent-card">
      <div class="agent-card-head">${icon('news')}<span>${esc(card.title || '快讯')}</span></div>
      <div>${rows}</div>
    </div>`;
}

function tableCard(card) {
  const rows = card.rows || [];
  // 按填充率丢弃稀疏/全空列（同花顺表头常带「序号」但多数行为空）
  const filled = (c) => rows.reduce((n, r) => {
    const v = String(r[c.key] ?? '').trim();
    return n + (v && v !== '--' && v !== '-' ? 1 : 0);
  }, 0);
  const cols = (card.columns || []).filter((c) => filled(c) >= Math.max(rows.length * 0.3, 2));
  const head = cols.map((c) => `<th style="text-align:${c.align || 'right'}">${esc(c.label || c.key)}</th>`).join('');
  const body = rows.map((r) => `<tr>${cols.map((c) => {
    const v = r[c.key];
    const cl = c.type === 'num' ? cls(v) : '';
    return `<td class="${cl}" style="text-align:${c.align || 'right'}">${esc(v ?? '--')}</td>`;
  }).join('')}</tr>`).join('');

  return `
    <div class="agent-card">
      <div class="agent-card-head">${icon('datacenter')}<span>${esc(card.title || '数据')}</span></div>
      <div class="table-wrap" style="max-height:320px;overflow:auto">
        <table class="dtable">
          <thead><tr>${head}</tr></thead>
          <tbody>${body}</tbody>
        </table>
      </div>
    </div>`;
}

function noteCard(card) {
  return `
    <div class="agent-card" style="padding:12px 14px">
      <div class="md">${markdown(card.text || '')}</div>
    </div>`;
}

function chartCard(card) {
  const id = 'chart_' + Math.random().toString(36).slice(2, 9);
  // 实际初始化在挂载后由 mountCharts() 完成（innerHTML 插入时还拿不到尺寸）
  CHART_QUEUE.push({ id, card });
  return `
    <div class="agent-card">
      <div class="agent-card-head">${icon('market')}<span>${esc(card.title || '走势')}</span></div>
      <div class="chart-box" id="${id}" data-chart></div>
    </div>`;
}

const CARD_RENDERERS = {
  quotes: quotesCard,
  metrics: metricsCard,
  rank: rankCard,
  signals: signalsCard,
  news: newsCard,
  table: tableCard,
  note: noteCard,
  chart: chartCard,
};

const CHART_QUEUE = [];

/** 卡片 → HTML 字符串 */
export function renderCard(card) {
  if (!card || !card.type) return '';
  const fn = CARD_RENDERERS[card.type];
  return fn ? fn(card) : '';
}

/** 把 innerHTML 之后需要 JS 初始化的部分补齐（目前只有 ECharts） */
export function mountCharts(root) {
  while (CHART_QUEUE.length) {
    const { id, card } = CHART_QUEUE.shift();
    const node = root.querySelector('#' + id);
    if (!node || !window.echarts) continue;
    try {
      const chart = window.echarts.init(node, null, { renderer: 'canvas' });
      const cs = getComputedStyle(document.documentElement);
      const pick = (k, f) => (cs.getPropertyValue(k) || '').trim() || f;
      const palette = ['#4c8dff', '#ffd60a', '#a78bfa', '#30d158'];

      chart.setOption({
        grid: { left: 8, right: 12, top: 24, bottom: 20, containLabel: true },
        tooltip: { trigger: 'axis', backgroundColor: pick('--surface-2', '#161f30'), borderWidth: 0, textStyle: { color: pick('--text', '#e8eefb'), fontSize: 11 } },
        legend: { top: 0, right: 0, itemWidth: 8, itemHeight: 8, textStyle: { color: pick('--text-2', '#8b98ad'), fontSize: 10 } },
        xAxis: {
          type: 'category', data: card.labels || [], boundaryGap: card.kind === 'bar',
          axisLine: { lineStyle: { color: pick('--border', '#232c3d') } },
          axisLabel: { color: pick('--text-3', '#5f6b7f'), fontSize: 10, interval: 'auto' },
          axisTick: { show: false },
        },
        yAxis: {
          type: 'value', scale: true,
          axisLabel: { color: pick('--text-3', '#5f6b7f'), fontSize: 10 },
          splitLine: { lineStyle: { color: pick('--separator', 'rgba(255,255,255,.06)') } },
        },
        series: (card.series || []).map((s, i) => ({
          name: s.name, type: card.kind === 'bar' ? 'bar' : 'line',
          data: s.data, smooth: card.kind !== 'bar', showSymbol: false,
          lineStyle: { width: i === 0 ? 2 : 1.2, color: s.color || palette[i % palette.length] },
          itemStyle: { color: s.color || palette[i % palette.length] },
        })),
      });
    } catch (e) {
      console.warn('[chart]', e);
    }
  }
}

/* ==========================================================================
 * Markdown（escape-first，绝不先拼 HTML 再转义）
 * ========================================================================== */

export function markdown(text) {
  if (!text) return '';
  let s = esc(String(text));

  // 代码块 → 行内代码
  s = s.replace(/```[\s\S]*?```/g, (m) => `<code>${m.slice(3, -3).replace(/^[a-z]*\n?/, '')}</code>`);
  s = s.replace(/`([^`]+)`/g, '<code>$1</code>');

  // 标题
  s = s.replace(/^######\s+(.*)$/gm, '<h3>$1</h3>');
  s = s.replace(/^#{1,3}\s+(.*)$/gm, (m, t) => `<h${Math.min((m.match(/#/g) || []).length, 3)}>${t}</h${Math.min((m.match(/#/g) || []).length, 3)}>`);

  // 引用
  s = s.replace(/^&gt;\s?(.*)$/gm, '<blockquote>$1</blockquote>');
  s = s.replace(/<\/blockquote>\s*<blockquote>/g, '<br>');

  // 分隔线
  s = s.replace(/^---+$/gm, '<hr>');

  // 粗体 / 斜体
  s = s.replace(/\*\*([^*\n]+)\*\*/g, '<strong>$1</strong>');
  s = s.replace(/(^|[^*])\*([^*\n]+)\*(?!\*)/g, '$1<em>$2</em>');

  // 列表
  s = s.replace(/^\s*[-·•]\s+(.*)$/gm, '<li>$1</li>');
  s = s.replace(/^\s*\d+\.\s+(.*)$/gm, '<li>$1</li>');
  s = s.replace(/(<li>[\s\S]*?<\/li>)(?!\s*<li>)/g, (m) => `<ul>${m}</ul>`);
  s = s.replace(/<\/ul>\s*<ul>/g, '');

  // 段落：连续非块级行包成 <p>
  const blocks = s.split(/\n{2,}/).map((chunk) => {
    if (/^\s*<(h\d|ul|ol|blockquote|hr|pre|table|div)/i.test(chunk)) return chunk;
    return `<p>${chunk.replace(/\n/g, '<br>')}</p>`;
  });

  return blocks.join('\n');
}

/* ==========================================================================
 * 卡片点击：标的跳详情
 * ========================================================================== */

export function bindCardInteractions(root) {
  root.addEventListener('click', (e) => {
    const row = e.target.closest('[data-code]');
    if (!row) return;
    const code = row.dataset.code;
    if (!code) return;
    import('./views/detail.js')
      .then((m) => m.openSymbolDetail(code, row.dataset.name || ''))
      .catch(() => {});
  });
}
