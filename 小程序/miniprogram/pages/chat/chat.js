/**
 * AI 助手
 *
 * 走 /api/agent/chat（非流式）。小程序端不做 SSE —— 一是 wx.request 不支持
 * 流式读取，二是后端本身在没有 LLM Key 时会走规则模式，响应通常 1~3 秒，
 * 一次返回比逐字渲染更稳。
 *
 * 会话：
 *   · session_id 存本地，后端据此保留多轮上下文
 *   · 聊天记录存本地（最多 40 条），冷启动恢复
 */
const app = getApp();
const { post } = require('../../utils/request');
const fmt = require('../../utils/format');
const { QUICK_QUESTIONS, STORAGE } = require('../../config/index');

const MAX_LOG = 40;

/** 轻量 markdown 清理：小程序 text 不渲染 markdown，去掉符号保留内容 */
function plain(text) {
  if (!text) return '';
  return String(text)
    .replace(/```[\s\S]*?```/g, function (m) {
      return m.replace(/```[a-z]*\n?/gi, '').replace(/```/g, '');
    })
    .replace(/`([^`]+)`/g, '$1')
    .replace(/^#{1,6}\s+/gm, '')
    .replace(/\*\*([^*]+)\*\*/g, '$1')
    .replace(/^\s*[-*]\s+/gm, '· ')
    .replace(/^\s*---+\s*$/gm, '')
    .replace(/\n{3,}/g, '\n\n')
    .trim();
}

Page({
  data: {
    messages: [],
    input: '',
    sending: false,
    quick: QUICK_QUESTIONS,
    intoView: '',
    llmEnabled: true,
    showQuick: true
  },

  onLoad() {
    this.sessionId = wx.getStorageSync(STORAGE.SESSION_ID) || 'mp_' + Date.now();
    wx.setStorageSync(STORAGE.SESSION_ID, this.sessionId);

    const log = wx.getStorageSync(STORAGE.CHAT_LOG);
    if (log && log.length) {
      this.setData({ messages: log, showQuick: false });
      this.scrollToBottom();
    }

    const cfg = app.globalData.config || {};
    this.setData({ llmEnabled: cfg.llm_enabled !== false });
  },

  onShow() {
    const q = app.globalData.pendingQuestion;
    if (q) {
      app.globalData.pendingQuestion = '';
      this.setData({ input: q });
      this.send();
    }
  },

  onInput(e) {
    this.setData({ input: e.detail.value });
  },

  onQuick(e) {
    const q = e.currentTarget.dataset.q;
    this.setData({ input: q });
    this.send();
  },

  scrollToBottom() {
    const msgs = this.data.messages;
    if (!msgs.length) return;
    this.setData({ intoView: 'm' + (msgs.length - 1) });
  },

  async send() {
    const question = (this.data.input || '').trim();
    if (!question || this.data.sending) return;

    const messages = this.data.messages.concat([
      { role: 'user', text: question, time: this.now() }
    ]);

    this.setData({
      messages: messages,
      input: '',
      sending: true,
      showQuick: false
    });
    this.scrollToBottom();

    try {
      const res = await post('/api/agent/chat', {
        question: question,
        session_id: this.sessionId,
        context: {
          page: 'chat',
          symbol: app.globalData.focusSymbol || ''
        }
      }, { timeout: 90000 });

      const cards = (res.cards || []).map(fmt.cardVM);
      const actions = (res.actions || []).slice(0, 4).map(function (a) {
        return { label: a.label || '', action: a.action || null };
      });

      const msg = {
        role: 'ai',
        text: plain(res.answer) || '（没有拿到内容，换个问法试试）',
        cards: cards,
        actions: actions,
        llm: !!res.llm_used,
        time: this.now()
      };
      this.pushAI(msg);
    } catch (e) {
      this.pushAI({
        role: 'ai',
        text: '出错了：' + (e.message || '未知错误'),
        error: true,
        time: this.now()
      });
    }

    this.setData({ sending: false });
  },

  pushAI(msg) {
    const messages = this.data.messages.concat([msg]);
    this.setData({ messages: messages });
    this.persist();
    this.scrollToBottom();
  },

  persist() {
    const msgs = this.data.messages.slice(-MAX_LOG).map(function (m, i, arr) {
      // 卡片体积大：只保留最近 6 条消息的卡片，其余仅存文本
      if (i < arr.length - 6 && m.cards) {
        return { role: m.role, text: m.text, time: m.time, llm: m.llm };
      }
      return m;
    });
    try {
      wx.setStorageSync(STORAGE.CHAT_LOG, msgs);
    } catch (e) {
      // 存储超限：退化为只存文本
      try {
        wx.setStorageSync(STORAGE.CHAT_LOG, msgs.map(function (m) {
          return { role: m.role, text: m.text, time: m.time };
        }));
      } catch (e2) {}
    }
  },

  now() {
    const d = new Date();
    const pad = function (v) {
      return v < 10 ? '0' + v : '' + v;
    };
    return pad(d.getHours()) + ':' + pad(d.getMinutes());
  },

  onCardOpen(e) {
    const code = e.detail && e.detail.code;
    if (!code) return;
    app.globalData.focusSymbol = code;
    wx.navigateTo({ url: '/pages/detail/detail?code=' + code });
  },

  onAction(e) {
    const raw = e.currentTarget.dataset.action;
    if (!raw || !raw.type) return;

    if (raw.type === 'open_symbol' && raw.code) {
      app.globalData.focusSymbol = raw.code;
      wx.navigateTo({ url: '/pages/detail/detail?code=' + raw.code });
      return;
    }

    if (raw.type === 'navigate') {
      const params = raw.params || {};
      if (params.code) {
        app.globalData.focusSymbol = params.code;
        wx.navigateTo({ url: '/pages/detail/detail?code=' + params.code });
        return;
      }
      if (raw.page === 'money' || raw.page === 'market' || raw.page === 'monitor') {
        wx.switchTab({ url: '/pages/' + raw.page + '/' + raw.page });
      }
      return;
    }

    wx.showToast({ title: '暂不支持该操作', icon: 'none' });
  },

  onCopy(e) {
    const text = e.currentTarget.dataset.text;
    if (!text) return;
    wx.setClipboardData({ data: text });
  },

  onClear() {
    const self = this;
    wx.showModal({
      title: '清空对话',
      content: '将清空本地记录并开始新的会话，确定？',
      success(res) {
        if (!res.confirm) return;
        self.sessionId = 'mp_' + Date.now();
        wx.setStorageSync(STORAGE.SESSION_ID, self.sessionId);
        wx.removeStorageSync(STORAGE.CHAT_LOG);
        self.setData({ messages: [], showQuick: true });
      }
    });
  },

  goSettings() {
    wx.navigateTo({ url: '/pages/settings/settings' });
  }
});
