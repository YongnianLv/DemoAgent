/**
 * 今日（首页）
 *
 * 信息优先级和 Web 版一致：
 *   ① AI 研判（盘前/盘中/盘后自动切换）—— 打开就有结论
 *   ② 全球指数 —— 3 秒判断环境
 *   ③ 今日机会 —— B/S 买点 / K线做多 / 5分钟放量
 *   ④ 涨幅榜资金 —— 涨得好的有没有主力跟上
 *   ⑤ 主力资金榜 + 快捷入口
 *
 * 性能约束：分块渲染，谁先回来谁先画，首屏不等 LLM。
 */
const app = getApp();
const { get } = require('../../utils/request');
const fmt = require('../../utils/format');

const OPP_TABS = [
  { key: 'all', label: '全部' },
  { key: 'bs_buy', label: '买点' },
  { key: 'bs_sell', label: '卖点' },
  { key: 'kline', label: 'K线' },
  { key: 'volume', label: '放量' }
];

const settle = function (p) {
  return p.then(function (v) {
    return { ok: true, v: v };
  }).catch(function (e) {
    return { ok: false, e: e };
  });
};

Page({
  data: {
    dateText: '',
    weekday: '',
    trading: false,
    loading: true,
    error: '',

    briefPhase: '',
    briefStatus: '',
    briefHeadline: '',
    briefPoints: [],
    briefActions: [],
    briefNarrative: '',
    briefTime: '',

    indexes: [],

    oppTabs: OPP_TABS,
    oppTab: 'all',
    oppRows: [],
    oppCounts: {},
    oppUpdated: '',
    oppWarming: false,
    oppSession: '',

    gainers: [],
    flowText: '',
    hotStocks: [],

    refreshing: false
  },

  onLoad() {
    this.setDate();
    this.load(false);
  },

  onShow() {
    // 交易时段内切回来自动刷新一次（30 秒内的重复进入不重复请求）
    const last = this._lastLoad || 0;
    if (this.data.indexes.length && Date.now() - last > 30000) {
      this.load(false);
    }
  },

  onPullDownRefresh() {
    this.load(true).then(function () {
      wx.stopPullDownRefresh();
    });
  },

  setDate() {
    const now = new Date();
    const wk = ['日', '一', '二', '三', '四', '五', '六'][now.getDay()];
    const pad = function (v) {
      return v < 10 ? '0' + v : '' + v;
    };
    this.setData({ dateText: pad(now.getMonth() + 1) + '-' + pad(now.getDate()), weekday: '周' + wk });
  },

  async load(force) {
    const self = this;
    this._lastLoad = Date.now();
    if (force) this.setData({ refreshing: true });
    if (!this.data.indexes.length) this.setData({ loading: true, error: '' });

    const cfgP = app.ready();
    const briefP = get('/api/agent/daily-brief' + (force ? '?refresh=true' : ''), {}, { timeout: 15000 });
    const overviewP = get('/api/market-overview', {}, { timeout: 15000 });
    const oppP = get('/api/opportunities', { days: 3, limit: 20 }, { timeout: 20000 });
    const hotP = get('/api/hot-money', { top: 6 }, { timeout: 15000 });

    const results = await Promise.all([settle(cfgP), settle(briefP), settle(overviewP), settle(oppP), settle(hotP)]);

    const cfg = results[0].ok ? results[0].v : null;
    const brief = results[1].ok ? results[1].v : null;
    const overview = results[2].ok ? results[2].v : null;
    const opp = results[3].ok ? results[3].v : null;
    const hot = results[4].ok ? results[4].v : null;

    const patch = { loading: false, refreshing: false };

    if (cfg) {
      patch.trading = !!cfg.trading_session;
    }

    // ---- 研判 ----
    if (brief) {
      patch.briefPhase = brief.phase_label || '';
      patch.briefStatus = brief.status || '';
      patch.briefHeadline = brief.headline || '';
      patch.briefPoints = (brief.points || []).slice(0, 5);
      patch.briefActions = (brief.actions || []).slice(0, 4);
      patch.briefNarrative = brief.narrative || '';
      patch.briefTime = brief.generated_at || '';
    }

    // ---- 指数 ----
    if (overview && overview.data) {
      patch.indexes = overview.data.map(fmt.quoteVM);
    }

    // ---- 机会 ----
    if (opp) {
      const groups = {};
      const src = opp.groups || {};
      Object.keys(src).forEach(function (k) {
        groups[k] = (src[k] || []).map(fmt.oppVM);
      });
      const all = (opp.items || []).map(fmt.oppVM);
      patch.oppGroups = groups;
      patch.oppAll = all;
      patch.oppCounts = opp.counts || {};
      patch.oppUpdated = opp.updated_at || '';
      patch.oppWarming = !!opp.warming;
      patch.oppSession = opp.session_label || '';
      const tab = this.data.oppTab;
      patch.oppRows = tab === 'all' ? all : (groups[tab] || []);

      const mv = opp.movers || {};
      patch.flowText = mv.flow_text || '';
      patch.gainers = (mv.gainers || []).slice(0, 5).map(function (g) {
        const yi = Number(g.main_net_yi);
        return {
          code: String(g.code || ''),
          name: g.name || g.code || '',
          priceText: fmt.price(g.price),
          pctText: fmt.pct(g.change_pct, { sign: true }),
          cls: fmt.cls(g.change_pct),
          flowText: isFinite(yi) ? (yi > 0 ? '+' : '') + yi.toFixed(2) + '亿' : '--',
          flowCls: fmt.cls(yi)
        };
      });
    }

    // ---- 主力资金榜 ----
    if (hot) {
      patch.hotStocks = (hot.stocks || []).slice(0, 6).map(fmt.hotVM);
    }

    // 首屏全失败才提示错误
    if (!cfg && !overview && !opp) {
      const e = results[2].e || results[3].e || results[0].e;
      patch.error = (e && e.message) || '数据加载失败';
    }

    this.setData(patch);

    // 研判还在后台生成 → 轮询补齐
    if (brief && (brief.status === 'generating' || brief.status === 'refreshing')) {
      this.pollBrief(0);
    }
  },

  pollBrief(times) {
    const self = this;
    if (times >= 3) return;
    clearTimeout(this._briefTimer);
    this._briefTimer = setTimeout(async function () {
      try {
        const brief = await get('/api/agent/daily-brief', {}, { timeout: 12000 });
        if (brief && brief.headline) {
          self.setData({
            briefPhase: brief.phase_label || '',
            briefStatus: brief.status || '',
            briefHeadline: brief.headline,
            briefPoints: (brief.points || []).slice(0, 5),
            briefActions: (brief.actions || []).slice(0, 4),
            briefNarrative: brief.narrative || '',
            briefTime: brief.generated_at || ''
          });
        }
        if (brief && (brief.status === 'generating' || brief.status === 'refreshing')) {
          self.pollBrief(times + 1);
        }
      } catch (e) {
        self.pollBrief(times + 1);
      }
    }, 3000);
  },

  onUnload() {
    clearTimeout(this._briefTimer);
  },

  onRefresh() {
    this.load(true);
    wx.showToast({ title: '已刷新', icon: 'none' });
  },

  onTabOpp(e) {
    const key = e.currentTarget.dataset.key;
    if (key === this.data.oppTab) return;
    const rows = key === 'all' ? (this.data.oppAll || []) : ((this.data.oppGroups || {})[key] || []);
    this.setData({ oppTab: key, oppRows: rows });
  },

  /** 指数没有资金流明细，点了给个明确提示，别跳进空页面 */
  onIndexTap(e) {
    const name = e.currentTarget.dataset.name || '该指数';
    wx.showToast({ title: name + '：指数无资金明细', icon: 'none' });
  },

  goDetail(e) {
    const code = e.currentTarget.dataset.code;
    const name = e.currentTarget.dataset.name || '';
    if (!code) return;
    app.globalData.focusSymbol = code;
    wx.navigateTo({ url: '/pages/detail/detail?code=' + code + '&name=' + encodeURIComponent(name) });
  },

  goNews() {
    wx.navigateTo({ url: '/pages/news/news' });
  },

  goReview() {
    wx.navigateTo({ url: '/pages/review/review' });
  },

  goSettings() {
    wx.navigateTo({ url: '/pages/settings/settings' });
  },

  askAI(e) {
    const q = e.currentTarget.dataset.q || '';
    // switchTab 不能带参数，用全局变量把待发送的问题交给 chat 页
    app.globalData.pendingQuestion = q;
    wx.switchTab({ url: '/pages/chat/chat' });
  }
});
