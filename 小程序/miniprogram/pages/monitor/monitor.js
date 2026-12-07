/**
 * 监控 —— 监控池 / 信号日志 / 手动扫描
 *
 * 接口：
 *   GET    /api/watchlist            监控池（refresh=true 需 admin）
 *   POST   /api/scan                 执行扫描（需 admin）
 *   GET    /api/signals?limit=        信号日志
 *   POST   /api/watchlist/manual     添加标的（需 admin）
 *   DELETE /api/watchlist/manual     移除标的（需 admin）
 */
const app = getApp();
const { get, post, del } = require('../../utils/request');
const fmt = require('../../utils/format');

Page({
  data: {
    tab: 'pool',
    stocks: [],
    etfs: [],
    poolCount: 0,
    poolUpdated: '',
    signals: [],
    trading: false,
    loading: true,
    scanning: false,
    error: '',
    isAdmin: false
  },

  onLoad() {
    this.load();
    const self = this;
    // 配置是异步拉的，登录态/角色要等 app.ready() 之后再判断
    app.ready().then(function (cfg) {
      const c = cfg || {};
      const isAdmin = (c.user && c.user.role === 'admin') || !c.auth_enabled;
      self.setData({ isAdmin: !!isAdmin });
    });
  },

  onShow() {
    if (this._loaded && Date.now() - (this._lastLoad || 0) > 30000) this.load();
  },

  onPullDownRefresh() {
    this.load().then(function () {
      wx.stopPullDownRefresh();
    });
  },

  onTab(e) {
    const tab = e.currentTarget.dataset.tab;
    if (tab !== this.data.tab) this.setData({ tab: tab });
  },

  async load(force) {
    this._lastLoad = Date.now();
    this.setData({ loading: !this.data.poolCount, error: '' });

    const poolP = get('/api/watchlist' + (force ? '?refresh=true' : ''), {}, { timeout: 40000 })
      .then(function (v) { return { ok: true, v: v }; })
      .catch(function (e) { return { ok: false, e: e }; });

    const sigP = get('/api/signals', { limit: 40 }, { timeout: 15000 })
      .then(function (v) { return { ok: true, v: v }; })
      .catch(function (e) { return { ok: false, e: e }; });

    const results = await Promise.all([poolP, sigP]);
    const pool = results[0].ok ? results[0].v : null;
    const sig = results[1].ok ? results[1].v : null;

    const patch = { loading: false };
    if (pool) {
      const list = pool.stocks || [];
      patch.stocks = list.filter(function (s) { return s.asset !== 'etf'; }).map(fmt.poolVM);
      patch.etfs = list.filter(function (s) { return s.asset === 'etf'; }).map(fmt.poolVM);
      patch.poolCount = pool.count || list.length;
      patch.poolUpdated = pool.updated_at || '';
      this._loaded = true;
    }
    if (sig) {
      patch.signals = (sig.data || []).map(fmt.signalVM);
      patch.trading = !!sig.trading_session;
    }
    if (!pool && !sig) {
      const e = results[0].e || results[1].e;
      patch.error = (e && e.message) || '加载失败';
    }
    this.setData(patch);
  },

  async onScan() {
    if (this.data.scanning) return;
    this.setData({ scanning: true });
    wx.showLoading({ title: '扫描中…', mask: true });
    try {
      const res = await post('/api/scan', {}, { timeout: 120000 });
      wx.hideLoading();
      const hits = (res.hits || []).length;
      wx.showToast({
        title: hits ? '命中 ' + hits + ' 个信号' : '本次无新信号',
        icon: 'none',
        duration: 2200
      });
      if (res.msg) {
        setTimeout(function () {
          wx.showModal({ title: '扫描说明', content: res.msg, showCancel: false, confirmText: '知道了' });
        }, 600);
      }
      this.load();
    } catch (e) {
      wx.hideLoading();
      wx.showModal({ title: '扫描失败', content: e.message || '请稍后重试', showCancel: false });
    }
    this.setData({ scanning: false });
  },

  async onRefreshPool() {
    wx.showLoading({ title: '重建监控池…', mask: true });
    try {
      await this.load(true);
      wx.hideLoading();
      wx.showToast({ title: '已刷新', icon: 'none' });
    } catch (e) {
      wx.hideLoading();
      wx.showToast({ title: '刷新失败', icon: 'none' });
    }
  },

  onAdd() {
    const self = this;
    wx.showModal({
      title: '添加标的',
      editable: true,
      placeholderText: '输入代码，如 600519 / 510300',
      success(res) {
        if (!res.confirm || !res.content) return;
        self.addStock(res.content.trim());
      }
    });
  },

  async addStock(code) {
    wx.showLoading({ title: '添加中…', mask: true });
    try {
      await post('/api/watchlist/manual', { code: code }, { timeout: 20000 });
      wx.hideLoading();
      wx.showToast({ title: '已添加', icon: 'none' });
      this.load();
    } catch (e) {
      wx.hideLoading();
      wx.showModal({ title: '添加失败', content: e.message || '请检查代码', showCancel: false });
    }
  },

  onLongPress(e) {
    const code = e.currentTarget.dataset.code;
    const name = e.currentTarget.dataset.name || code;
    const self = this;
    wx.showActionSheet({
      itemList: ['从监控池移除', '查看详情'],
      success(res) {
        if (res.tapIndex === 0) self.removeStock(code, name);
        if (res.tapIndex === 1) self.goDetailByCode(code, name);
      }
    });
  },

  async removeStock(code, name) {
    const self = this;
    wx.showModal({
      title: '移除标的',
      content: '确认把 ' + name + ' 移出监控池？',
      success: async function (res) {
        if (!res.confirm) return;
        try {
          await del('/api/watchlist/manual', { code: code }, { timeout: 20000 });
          wx.showToast({ title: '已移除', icon: 'none' });
          self.load();
        } catch (e) {
          wx.showModal({ title: '移除失败', content: e.message || '', showCancel: false });
        }
      }
    });
  },

  goDetail(e) {
    const code = e.currentTarget.dataset.code;
    const name = e.currentTarget.dataset.name || '';
    this.goDetailByCode(code, name);
  },

  goDetailByCode(code, name) {
    if (!code) return;
    app.globalData.focusSymbol = code;
    wx.navigateTo({ url: '/pages/detail/detail?code=' + code + '&name=' + encodeURIComponent(name || '') });
  }
});
