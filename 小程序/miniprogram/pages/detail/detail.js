/**
 * 标的详情（二级页）
 *
 * 数据来源（不新增后端接口，全部复用现有 API）：
 *   /api/fund-flow?code=     今日四档资金、累计净额、历史明细、B/S 信号标记
 *   /api/etf-data?search=    最新价与涨跌幅（ETF / 个股都走这个搜索）
 *
 * 图表用原生 Canvas 2D 画：上半价格折线，下半主力净流入柱。
 */
const app = getApp();
const { get, post } = require('../../utils/request');
const fmt = require('../../utils/format');
const chart = require('../../utils/chart');

Page({
  data: {
    code: '',
    name: '',
    loading: true,
    error: '',
    degraded: false,

    priceText: '--',
    pctText: '--',
    cls: 'flat',
    isEtf: false,

    mainNetText: '--',
    mainNetCls: 'flat',
    mainRatioText: '--',
    mainRatioCls: 'flat',

    accum: [],
    tiers: [],
    rows: [],
    chartRows: [],
    hasFlow: false,
    updatedAt: ''
  },

  onLoad(options) {
    const code = options.code || '';
    const name = options.name ? decodeURIComponent(options.name) : '';
    this.setData({ code: code, name: name });
    wx.setNavigationBarTitle({ title: name || code || '标的详情' });
    this.load();
  },

  onPullDownRefresh() {
    this.load().then(function () {
      wx.stopPullDownRefresh();
    });
  },

  async load() {
    const code = this.data.code;
    if (!code) {
      this.setData({ loading: false, error: '缺少标的代码' });
      return;
    }
    this.setData({ loading: !this.data.hasFlow, error: '' });

    const flowP = get('/api/fund-flow', { code: code }, { timeout: 30000 })
      .then(function (v) { return { ok: true, v: v }; })
      .catch(function (e) { return { ok: false, e: e }; });

    const quoteP = get('/api/etf-data', { search: code, limit: 5 }, { timeout: 20000 })
      .then(function (v) { return { ok: true, v: v }; })
      .catch(function (e) { return { ok: false, e: e }; });

    const results = await Promise.all([flowP, quoteP]);
    const flow = results[0].ok ? results[0].v : null;
    const quoteRes = results[1].ok ? results[1].v : null;

    const quoteRow = quoteRes
      ? ((quoteRes.data || []).filter(function (r) {
          return String(r.code) === String(code);
        })[0] || (quoteRes.data || [])[0])
      : null;

    const today = (flow && flow.today) || {};
    const accum = (flow && flow.accum) || {};
    const history = ((flow && flow.history) || []).slice();       // 新 → 旧
    const signals = (flow && flow.signals) || {};

    const displayName = (flow && flow.name) || (quoteRow && quoteRow.name) || this.data.name || code;
    if (displayName && displayName !== this.data.name) {
      wx.setNavigationBarTitle({ title: displayName });
    }

    const px = quoteRow && quoteRow.price !== undefined ? quoteRow.price : today.close;
    const chg = quoteRow && quoteRow.change_percent !== undefined ? quoteRow.change_percent : today.change_pct;

    // 四档资金
    const tiers = [
      { label: '超大单', value: fmt.wanToYi(today.super_net_wan), ratio: today.super_ratio },
      { label: '大单', value: Number(today.big_net_yi || 0), ratio: today.big_ratio },
      { label: '中单', value: fmt.wanToYi(today.mid_net_wan), ratio: today.mid_ratio },
      { label: '小单', value: fmt.wanToYi(today.small_net_wan), ratio: today.small_ratio }
    ].map(function (t) {
      return {
        label: t.label,
        valueText: fmt.yi(t.value) + '亿',
        cls: fmt.cls(t.value),
        ratioText: fmt.pct(t.ratio, { sign: true }),
        bar: Math.min(100, Math.round(Math.abs(Number(t.ratio) || 0) * 4))
      };
    });

    // 历史明细（取最近 20 个交易日）
    const rows = history.slice(0, 20).map(function (h) {
      const mark = signals[h.date] || '';
      return {
        date: h.date,
        closeText: fmt.price(h.close),
        pctText: fmt.pct(h.change_pct, { sign: true }),
        cls: fmt.cls(h.change_pct),
        netText: fmt.yi(h.main_net_yi),
        netCls: fmt.cls(h.main_net_yi),
        mark: mark,
        markCls: mark === 'B' ? 'tag--up' : (mark === 'S' ? 'tag--down' : '')
      };
    });

    // 图表：取最近 60 日，反转成 旧 → 新
    const chartRows = history.slice(0, 60).reverse().map(function (h) {
      return { date: h.date, close: h.close, main_net_yi: h.main_net_yi };
    });

    this.setData({
      name: displayName,
      isEtf: !!(flow && flow.is_etf),
      priceText: fmt.price(px),
      pctText: fmt.pct(chg, { sign: true }),
      cls: fmt.cls(chg),

      hasFlow: !!flow,
      degraded: !!(flow && flow.degraded),
      updatedAt: (flow && flow.updated_at) || '',

      mainNetText: flow ? fmt.yi(today.main_net_yi) : '--',
      mainNetCls: flow ? fmt.cls(today.main_net_yi) : 'flat',
      mainRatioText: flow ? fmt.pct(today.main_ratio, { sign: true }) : '--',
      mainRatioCls: flow ? fmt.cls(today.main_ratio) : 'flat',

      accum: [
        { label: '3日', valueText: fmt.yi(accum['3d']), cls: fmt.cls(accum['3d']) },
        { label: '5日', valueText: fmt.yi(accum['5d']), cls: fmt.cls(accum['5d']) },
        { label: '20日', valueText: fmt.yi(accum['20d']), cls: fmt.cls(accum['20d']) },
        { label: '60日', valueText: fmt.yi(accum['60d']), cls: fmt.cls(accum['60d']) }
      ],

      tiers: tiers,
      rows: rows,
      chartRows: chartRows,
      loading: false,
      error: flow || quoteRow ? '' : ((results[0].e && results[0].e.message) || '暂无该标的数据')
    });

    if (chartRows.length > 3) {
      const self = this;
      wx.nextTick(function () {
        chart.drawFlowChart(self, '#detailChart', { rows: chartRows });
      });
    }
  },

  async onAddPool() {
    const code = this.data.code;
    const name = this.data.name;
    wx.showLoading({ title: '添加中…', mask: true });
    try {
      await post('/api/watchlist/manual', { code: code, name: name }, { timeout: 20000 });
      wx.hideLoading();
      wx.showToast({ title: '已加入监控池', icon: 'none' });
    } catch (e) {
      wx.hideLoading();
      wx.showModal({ title: '加入失败', content: e.message || '需要管理员权限', showCancel: false });
    }
  },

  onAsk() {
    app.globalData.focusSymbol = this.data.code;
    app.globalData.pendingQuestion = '帮我看下 ' + (this.data.name || this.data.code) + '（' + this.data.code + '）的资金和走势';
    wx.switchTab({ url: '/pages/chat/chat' });
  },

  onCopyCode() {
    wx.setClipboardData({ data: this.data.code });
  }
});
