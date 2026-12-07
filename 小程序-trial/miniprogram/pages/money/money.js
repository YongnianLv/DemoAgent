/**
 * 资金 —— 主力净流入榜（个股 / ETF）+ 标的搜索
 *
 * 数据来源（前端直连东财）：
 *   services/eastmoney.hotMoney()  主力资金榜（stocks / etfs）
 *   services/eastmoney.search()    名称/代码搜索（东财 suggest）
 */
const app = getApp();
const em = require('../../services/eastmoney');
const fmt = require('../../utils/format');

Page({
  data: {
    tab: 'stock',
    stocks: [],
    etfs: [],
    /** 当前 tab 对应的榜单，WXML 直接 wx:for 它 */
    list: [],
    /** 榜单是否为空（派生值，见 view() 注释） */
    listEmpty: false,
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

  /**
   * 派生榜单视图
   *
   * 为什么不写在模板里：WXML 表达式解析器不支持在括号表达式后取属性，
   * `{{!(tab === 'stock' ? stocks : etfs).length}}` 会报
   * `Bad attr wx:if with message: unexpected token .`。
   * 所以凡是「三元 + .length」这类派生值，统一在 JS 里算好再交给模板，
   * 模板只负责渲染。
   *
   * @param {object} patch 本次要一起 setData 的字段，未提供的沿用 this.data
   */
  view(patch) {
    const p = patch || {};
    const tab = p.tab !== undefined ? p.tab : this.data.tab;
    const stocks = p.stocks !== undefined ? p.stocks : this.data.stocks;
    const etfs = p.etfs !== undefined ? p.etfs : this.data.etfs;
    const list = tab === 'stock' ? stocks : etfs;
    return Object.assign(
      { tab: tab, stocks: stocks, etfs: etfs, list: list, listEmpty: !list.length },
      p
    );
  },

  async load() {
    this._lastLoad = Date.now();
    this.setData({ loading: !this.data.stocks.length, error: '' });
    try {
      const res = await em.hotMoney(12);
      this.setData(
        this.view({
          stocks: (res.stocks || []).map(fmt.hotVM),
          etfs: (res.etfs || []).map(fmt.hotVM),
          updatedAt: res.updated_at || '',
          loading: false
        })
      );
      this._loaded = true;
    } catch (e) {
      this.setData({ loading: false, error: e.message || '加载失败' });
    }
  },

  onTab(e) {
    const tab = e.currentTarget.dataset.tab;
    if (tab !== this.data.tab) this.setData(this.view({ tab: tab }));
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
      const res = await em.search(q, 12);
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
