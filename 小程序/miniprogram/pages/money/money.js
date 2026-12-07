/**
 * 资金 —— 主力净流入榜（个股 / ETF）+ 标的搜索
 *
 * 接口：
 *   /api/hot-money?top=10          主力资金榜（stocks / etfs）
 *   /api/fund-flow/search?q=&limit  名称/代码搜索（空 q 返回热门 ETF）
 */
const app = getApp();
const { get } = require('../../utils/request');
const fmt = require('../../utils/format');

Page({
  data: {
    tab: 'stock',
    stocks: [],
    etfs: [],
    updatedAt: '',
    loading: true,
    error: '',

    keyword: '',
    searching: false,
    results: []
  },

  onLoad() {
    this.load();
  },

  onShow() {
    if (this._loaded && Date.now() - (this._lastLoad || 0) > 60000) this.load();
  },

  onPullDownRefresh() {
    this.load().then(function () {
      wx.stopPullDownRefresh();
    });
  },

  async load() {
    this._lastLoad = Date.now();
    this.setData({ loading: !this.data.stocks.length, error: '' });
    try {
      const res = await get('/api/hot-money', { top: 12 }, { timeout: 20000 });
      this.setData({
        stocks: (res.stocks || []).map(fmt.hotVM),
        etfs: (res.etfs || []).map(fmt.hotVM),
        updatedAt: res.updated_at || '',
        loading: false
      });
      this._loaded = true;
    } catch (e) {
      this.setData({ loading: false, error: e.message || '加载失败' });
    }
  },

  onTab(e) {
    const tab = e.currentTarget.dataset.tab;
    if (tab !== this.data.tab) this.setData({ tab: tab });
  },

  onKeyword(e) {
    const v = e.detail.value;
    this.setData({ keyword: v });
    clearTimeout(this._t);
    const self = this;
    if (!v.trim()) {
      this.setData({ results: [], searching: false });
      return;
    }
    this.setData({ searching: true });
    this._t = setTimeout(function () {
      self.search(v);
    }, 450);
  },

  async search(q) {
    try {
      const res = await get('/api/fund-flow/search', { q: q, limit: 12 }, { timeout: 15000 });
      if (q !== this.data.keyword) return; // 输入已变化，丢弃旧结果
      this.setData({
        results: (res.data || []).map(function (r) {
          return {
            code: String(r.code || ''),
            name: r.name || r.code || '',
            asset: fmt.isEtfCode(r.code) ? 'ETF' : '股票',
            category: r.category || ''
          };
        }),
        searching: false
      });
    } catch (e) {
      this.setData({ searching: false, results: [] });
    }
  },

  onClear() {
    this.setData({ keyword: '', results: [], searching: false });
  },

  goDetail(e) {
    const code = e.currentTarget.dataset.code;
    const name = e.currentTarget.dataset.name || '';
    if (!code) return;
    app.globalData.focusSymbol = code;
    wx.navigateTo({ url: '/pages/detail/detail?code=' + code + '&name=' + encodeURIComponent(name) });
  }
});
