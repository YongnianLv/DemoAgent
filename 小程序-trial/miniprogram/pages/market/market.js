/**
 * 行情 —— A 股 ETF / 美股 ETF 双市场列表
 *
 * 数据来源（全部前端直连，无后端）：
 *   A 股 ETF  东方财富 clist 榜单（services/eastmoney.etfList）
 *   美股 ETF  腾讯行情 + 本地清单（services/tencent.usEtfList）
 */
const app = getApp();
const em = require('../../services/eastmoney');
const tx = require('../../services/tencent');
const fmt = require('../../utils/format');

const PAGE_SIZE = 20;

const SORTS = {
  a: [
    { key: '', label: '默认' },
    { key: 'change_percent', label: '涨幅' },
    { key: 'main_net_flow', label: '主力资金' },
    { key: 'turnover_rate', label: '换手' },
    { key: 'volume_ratio', label: '量比' },
    { key: 'wb_ratio', label: '委比' }
  ],
  us: [
    { key: '', label: '默认' },
    { key: 'change_percent', label: '涨幅' },
    { key: 'volume_ratio', label: '量比' },
    { key: 'amplitude', label: '振幅' }
  ]
};

Page({
  data: {
    market: 'a',
    sorts: SORTS.a,
    sort: '',
    asc: false,
    search: '',

    list: [],
    total: 0,
    hasMore: false,
    flowReady: true,

    loading: true,
    loadingMore: false,
    error: ''
  },

  onLoad() {
    this.load(true);
  },

  onPullDownRefresh() {
    this.load(true).then(function () {
      wx.stopPullDownRefresh();
    });
  },

  onReachBottom() {
    if (this.data.market === 'a' && this.data.hasMore && !this.data.loadingMore) {
      this.load(false);
    }
  },

  onSwitchMarket(e) {
    const market = e.currentTarget.dataset.market;
    if (market === this.data.market) return;
    this.setData({
      market: market,
      sorts: SORTS[market],
      sort: '',
      asc: false,
      list: [],
      total: 0,
      hasMore: false,
      loading: true,
      error: ''
    });
    this.load(true);
  },

  onSort(e) {
    const key = e.currentTarget.dataset.key;
    let asc = false;
    if (key === this.data.sort) {
      // 再次点击同一列 → 切换升/降序
      asc = !this.data.asc;
    }
    this.setData({ sort: key, asc: asc, list: [], loading: true });
    this.load(true);
  },

  onSearchInput(e) {
    const v = e.detail.value;
    this.setData({ search: v });
    clearTimeout(this._searchTimer);
    const self = this;
    this._searchTimer = setTimeout(function () {
      self.setData({ list: [], loading: true });
      self.load(true);
    }, 450);
  },

  onSearchConfirm(e) {
    this.setData({ search: e.detail.value, list: [], loading: true });
    this.load(true);
  },

  onClearSearch() {
    this.setData({ search: '', list: [], loading: true });
    this.load(true);
  },

  async load(reset) {
    const isA = this.data.market === 'a';
    const offset = reset ? 0 : this.data.list.length;
    const limit = isA ? PAGE_SIZE : 100;

    this.setData(reset ? { loading: true, error: '' } : { loadingMore: true });

    const params = { limit: limit, offset: offset, asc: !!this.data.asc };
    if (this.data.sort) params.sort = this.data.sort;
    if (this.data.search) params.search = this.data.search;

    try {
      const res = isA ? await em.etfList(params) : await tx.usEtfList(params);
      const rows = (res.data || []).map(isA ? fmt.etfVM : fmt.usEtfVM);
      const list = reset ? rows : this.data.list.concat(rows);
      const total = res.total || list.length;

      this.setData({
        list: list,
        total: total,
        hasMore: isA && list.length < total,
        flowReady: res.flow_ready === undefined ? true : !!res.flow_ready,
        loading: false,
        loadingMore: false,
        error: ''
      });
    } catch (e) {
      this.setData({
        loading: false,
        loadingMore: false,
        error: e.message || '加载失败'
      });
    }
  },

  goDetail(e) {
    const code = e.currentTarget.dataset.code;
    const name = e.currentTarget.dataset.name || '';
    if (!code) return;
    app.globalData.focusSymbol = code;
    wx.navigateTo({ url: '/pages/detail/detail?code=' + code + '&name=' + encodeURIComponent(name) });
  }
});
