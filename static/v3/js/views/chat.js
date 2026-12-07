/* ==========================================================================
 * 游龙 Agent v3 · AI 对话
 *
 * 一个消息 = 文本气泡 + 工具过程条 + 结构化卡片 + 建议动作。
 * 流式渲染做了 80ms 节流：逐字改 textContent 会让 iOS 上重排过频、掉帧。
 * ========================================================================== */

import { esc } from '../core/dom.js';
import { icon } from '../core/icons.js';
import { api } from '../core/api.js';
import { setHeroSub, setNavbarActions, switchTab } from '../core/router.js';
import { toast, confirmDialog } from '../core/ui.js';
import { store, getContext } from '../core/store.js';
import { streamChat, renderCard, mountCharts, runAction, markdown, bindCardInteractions } from '../agentbridge.js';

const QUICK = [
  '今天有什么机会',
  '哪些ETF出现买点',
  '今天谁最强，资金跟上了吗',
  '帮我复盘今天',
  '明天关注什么',
];

const state = {
  sending: false,
  started: false,
};

let bodyEl = null;
let listEl = null;
let inputEl = null;
let sendEl = null;

export async function mount(body) {
  bodyEl = body;
  body.style.padding = '0';
  body.innerHTML = `
    <div class="chat-scroll" data-list></div>
    <div class="composer">
      <textarea class="composer-input" rows="1" placeholder="问我任何行情问题…" data-input enterkeyhint="send"></textarea>
      <button class="composer-send" data-send aria-label="发送">${icon('send')}</button>
    </div>
  `;

  listEl = body.querySelector('[data-list]');
  inputEl = body.querySelector('[data-input]');
  sendEl = body.querySelector('[data-send]');

  bindCardInteractions(listEl);

  sendEl.addEventListener('click', send);
  inputEl.addEventListener('input', autoGrow);
  inputEl.addEventListener('keydown', (e) => {
    // 输入法组合中回车是选词，不是发送
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && e.keyCode !== 229) {
      e.preventDefault();
      send();
    }
  });

  setNavbarActions('chat', `
    <button class="icon-btn" data-clear aria-label="清空会话">${icon('trash')}</button>
  `);
  body.querySelector('[data-clear]')?.addEventListener('click', clearChat);

  setHeroSub('chat', '<span>连着实时行情 · 可以直接让我跳页</span>');

  if (!state.started) {
    state.started = true;
    // 带着待发送问题进来（首页「让 AI 找机会」等入口）就不要再念欢迎语
    if (!sessionStorage.getItem('yl_ask_once')) greet();
  }

  // 首次进入只会走 mount、不走 onShow（router 的设计），所以这里也要消费一次
  consumePending();
}

/**
 * 消费「跳转过来时要自动发的问题」。
 * mount 与 onShow 都调用：前者覆盖首次进入，后者覆盖已在 chat 页的情况。
 */
function consumePending() {
  const pending = sessionStorage.getItem('yl_ask_once');
  if (!pending) return;
  sessionStorage.removeItem('yl_ask_once');
  // 清掉欢迎语与快捷问题，避免"欢迎语 + 提问"混在一起
  listEl.querySelector('[data-quick]')?.remove();
  inputEl.value = pending;
  autoGrow();
  setTimeout(() => { if (!state.sending) send(); }, 220);
}

export async function onShow() {
  consumePending();
  scrollToBottom();
}

async function greet() {
  const hour = new Date().getHours();
  const hi = hour < 6 ? '凌晨好' : hour < 11 ? '早上好' : hour < 14 ? '中午好' : hour < 18 ? '下午好' : '晚上好';

  // 主动开场：把系统按时段算好的研判放在第一条，用户不用先问「今天怎么看」
  try {
    const b = await api.get('/api/agent/daily-brief');
    if (b?.headline && b.status !== 'generating' && b.status !== 'idle') {
      const lines = [
        `${hi}。${b.phase_label || ''}研判已更新（${b.generated_at || ''}）：`,
        '',
        b.headline,
      ];
      (b.points || []).slice(0, 3).forEach((p) => lines.push('· ' + p));
      if ((b.actions || []).length) lines.push('', '下一步：' + b.actions[0]);
      lines.push('', '想深入哪一条，直接问我。');
      appendMsg('ai', lines.join('\n'));
      renderQuick();
      return;
    }
  } catch (_) { /* 研判没取到就走普通欢迎语 */ }

  appendMsg('ai', `${hi}，我是游龙 Agent。\n\n我可以查行情、看资金、读快讯、盯监控——也可以直接帮你跳转页面。试试下面这些问题：`);
  renderQuick();
}

function renderQuick() {
  const wrap = document.createElement('div');
  wrap.className = 'chip-row';
  wrap.style.marginBottom = '16px';
  wrap.dataset.quick = '1';
  wrap.innerHTML = QUICK.map((q) => `<button class="chip">${esc(q)}</button>`).join('');
  wrap.addEventListener('click', (e) => {
    const btn = e.target.closest('.chip');
    if (!btn) return;
    inputEl.value = btn.textContent;
    send();
  });
  listEl.appendChild(wrap);
  scrollToBottom();
}

/* ==========================================================================
 * 发送与流式渲染
 * ========================================================================== */

async function send() {
  const q = inputEl.value.trim();
  if (!q || state.sending) return;

  state.sending = true;
  sendEl.disabled = true;
  inputEl.value = '';
  autoGrow();

  // 快捷问题只保留一次
  listEl.querySelector('[data-quick]')?.remove();

  appendMsg('user', q);

  const { bubble, extra } = appendMsg('ai', '');
  bubble.textContent = '思考中…';
  bubble.classList.add('typing');

  let raw = '';
  let dirty = false;
  let timer = null;
  let traceNode = null;
  const cards = [];

  const flush = () => {
    timer = null;
    if (!dirty) return;
    dirty = false;
    bubble.textContent = raw;
    scrollToBottom();
  };

  const push = (text) => {
    raw += text;
    dirty = true;
    if (!timer) timer = setTimeout(flush, 80);
  };

  const resetText = () => {
    raw = '';
    dirty = false;
    if (timer) { clearTimeout(timer); timer = null; }
    bubble.textContent = '';
  };

  try {
    const res = await streamChat({
      question: q,
      context: getContext(),
      onEvent: (ev) => {
        switch (ev.type) {
          case 'step':
            bubble.classList.remove('typing');
            bubble.textContent = '正在思考…';
            break;

          case 'tool_start':
            bubble.classList.remove('typing');
            bubble.textContent = '';
            traceNode = document.createElement('div');
            traceNode.className = 'tool-trace';
            traceNode.innerHTML = `<span class="spin"></span><span>正在查询 ${esc(ev.title || ev.name)}…</span>`;
            extra.appendChild(traceNode);
            scrollToBottom();
            break;

          case 'tool_end':
            if (traceNode) {
              traceNode.classList.add('is-done');
              traceNode.innerHTML = `<span>已获取 ${esc(traceTitle(ev.name))}</span>`;
            }
            if (ev.card) {
              const holder = document.createElement('div');
              holder.innerHTML = renderCard(ev.card);
              extra.appendChild(holder);
              mountCharts(extra);
              cards.push(ev.card);
            }
            scrollToBottom();
            break;

          case 'reset':
            resetText();
            break;

          case 'delta':
            bubble.classList.remove('typing');
            push(ev.text || '');
            break;

          case 'error':
            throw new Error(ev.msg || '处理失败');
        }
      },
    });

    if (timer) { clearTimeout(timer); timer = null; }
    bubble.classList.remove('typing');

    const answer = (res?.answer || raw || '').trim();
    if (answer) {
      bubble.innerHTML = `<div class="md">${markdown(answer)}</div>`;
    } else if (!cards.length) {
      bubble.textContent = '没有取到内容，换个问法试试？';
    } else {
      bubble.remove();
    }

    // Agent 下发的动作按钮
    if (res?.actions?.length) {
      const bar = document.createElement('div');
      bar.className = 'agent-actions';
      bar.innerHTML = res.actions.map((a, i) => {
        const label = actionLabel(a);
        return label ? `<button class="btn btn--sm" data-action="${i}">${esc(label)}</button>` : '';
      }).join('');
      extra.appendChild(bar);
      bar.addEventListener('click', (e) => {
        const btn = e.target.closest('[data-action]');
        if (!btn) return;
        runAction(res.actions[Number(btn.dataset.action)]);
      });
    }

    scrollToBottom();
  } catch (e) {
    if (timer) clearTimeout(timer);
    bubble.classList.remove('typing');
    bubble.textContent = e.message || '出错了，请稍后再试';
    if (!/登录/.test(e.message || '')) toast(e.message || '请求失败', { type: 'danger' });
  } finally {
    state.sending = false;
    sendEl.disabled = false;
    emitTime(extra);
  }
}

function traceTitle(name) {
  return {
    market_overview: '大盘指数', etf_list: 'ETF 行情', quote: '实时报价',
    fund_flow: '资金流向', hot_money: '主力资金榜', sector_flow: '板块资金',
    market_emotion: '市场情绪', news_list: '财经快讯', market_review: '行情复盘',
    watchlist_list: '监控池', signals_list: '信号日志', datacenter_query: '数据中心',
    strategy_stats: '策略统计', help: '能力说明', navigate: '页面',
  }[name] || '数据';
}

function actionLabel(action) {
  if (!action) return '';
  if (action.type === 'navigate') {
    return {
      money: '打开资金流向', market: '打开行情', monitor: '打开监控',
      datacenter: '打开数据中心', news: '打开快讯', backtest: '打开回测', home: '回到今日',
    }[action.page] || '打开页面';
  }
  if (action.type === 'open_symbol') return '查看详情';
  return '';
}

/* ==========================================================================
 * DOM 辅助
 * ========================================================================== */

function appendMsg(role, text) {
  const wrap = document.createElement('div');
  wrap.className = 'msg msg--' + (role === 'user' ? 'user' : 'ai');

  const avatar = document.createElement('div');
  avatar.className = 'msg-avatar';
  avatar.textContent = role === 'user' ? '我' : 'AI';

  const bodyBox = document.createElement('div');
  bodyBox.className = 'msg-body';

  const bubble = document.createElement('div');
  bubble.className = 'msg-bubble';
  if (text) bubble.textContent = text;

  const extra = document.createElement('div');
  extra.className = 'msg-extra';

  bodyBox.append(bubble, extra);
  wrap.append(avatar, bodyBox);
  listEl.appendChild(wrap);
  scrollToBottom();

  return { wrap, bubble, extra };
}

function emitTime(extra) {
  if (!extra || extra.querySelector('.msg-time')) return;
  const t = document.createElement('div');
  t.className = 'msg-time';
  t.textContent = new Date().toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' });
  extra.appendChild(t);
}

function autoGrow() {
  inputEl.style.height = 'auto';
  inputEl.style.height = Math.min(inputEl.scrollHeight, 120) + 'px';
}

function scrollToBottom() {
  requestAnimationFrame(() => {
    if (!listEl) return;
    listEl.scrollTop = listEl.scrollHeight;
  });
}

async function clearChat() {
  if (!(await confirmDialog('清空当前会话？历史消息不可恢复。', { okText: '清空', danger: true }))) return;
  try {
    await fetch('/api/agent/reset', { method: 'POST', credentials: 'include' });
  } catch (e) { /* 后端会话清理失败不影响本地清空 */ }
  listEl.innerHTML = '';
  state.started = false;
  greet();
}
