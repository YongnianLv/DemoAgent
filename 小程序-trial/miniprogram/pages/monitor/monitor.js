/**
 * 监控 —— 自选池 / 本地信号
 *
 * 改造后没有后端：
 *   · 池子存在手机本地（services/store.js），可增删，最多 50 个
 *   · 行情用腾讯接口批量取（一次请求拿全部自选，省流量）
 *   · 「扫描」= 在本地跑一套可解释的规则，命中就写进本地信号日志
 *
 * 和原来的差别要说清楚：原版是后端的 K 线共振策略（双阳 + MA50 + 5 分钟放量），
 * 需要分钟级 K 线和全市场扫描，前端做不了。现在的规则只用当日快照：
 *
 *   surge      涨幅 ≥ 3%，或量比 ≥ 2 且上涨        → 放量上攻
 *   breakdown  跌幅 ≤ -3%                          → 破位下跌
 *
 * 规则写在 judge() 里，想改阈值直接改那一个函数。
 */
const app = getApp();
const tx = require('../../services/tencent');
const agent = require('../../services/agent');
const store = require('../../services/store');
const em = require('../../services/eastmoney');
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
    error: ''
  },

  onLoad() {
    this.load();
  },

  onShow() {
    // 回到本页时如果距上次加载超过 30 秒，刷新一次行情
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

  /* ---------------- 加载 ---------------- */

  async load() {
    this._lastLoad = Date.now();
    const pool = store.listWatch();
    this.setData({
      trading: app.isTrading(),
      poolCount: pool.length,
      loading: !pool.length,
      error: ''
    });

    if (!pool.length) {
      this.setData({ stocks: [], etfs: [], loading: false });
      return;
    }

    try {
      const symbols = pool.map(function (s) { return agent.tencentSymbol(s.code); });
      const quotes = await tx.fetchQuotes(symbols);

      const rows = pool.map(function (s) {
        const q = quotes[agent.tencentSymbol(s.code).toLowerCase()] || {};
        const pct = Number(q.change_percent) || 0;
        return {
          code: s.code,
          name: s.name || q.code || s.code,
          asset: s.asset === 'etf' ? 'etf' : 'stock',
          // 池子里没有「评分」这回事，直接把当日涨跌幅放进右侧圆圈，信息量更大
          score: q.price ? fmt.pct(pct, { sign: true }) : '--',
          sources: ['custom']
        };
      });

      this.setData({
        stocks: rows.filter(function (r) { return r.asset !== 'etf'; }).map(fmt.poolVM),
        etfs: rows.filter(function (r) { return r.asset === 'etf'; }).map(fmt.poolVM),
        poolUpdated: em.nowText().slice(5, 16),
        loading: false,
        error: ''
      });
      this._loaded = true;
    } catch (e) {
      this.setData({
        loading: false,
        error: (e && e.message) || '行情加载失败'
      });
    }

    this.refreshSignals();
  },

  /** 从本地读信号日志并转成视图模型 */
  refreshSignals() {
    this.setData({
      signals: store.listSignals().slice(0, 40).map(fmt.signalVM)
    });
  },

  /* ---------------- 扫描 ---------------- */

  /**
   * 单条标的的规则判定
   * @param {object} q 腾讯行情
   * @returns {object|null} {signal_type, detail} 或 null
   */
  judge(q) {
    const pct = Number(q.change_percent) || 0;
    const vr = Number(q.volume_ratio) || 0;

    if (pct <= -3) {
      return { signal_type: 'breakdown', detail: '跌 ' + Math.abs(pct).toFixed(2) + '%，跌破日内强弱线' };
    }
    if (pct >= 3) {
      return { signal_type: 'surge', detail: '涨 ' + pct.toFixed(2) + '%' + (vr >= 2 ? '，量比 ' + vr.toFixed(2) : '') };
    }
    if (vr >= 2 && pct > 0) {
      return { signal_type: 'surge', detail: '量比 ' + vr.toFixed(2) + '，涨 ' + pct.toFixed(2) + '%' };
    }
    return null;
  },

  async onScan() {
    if (this.data.scanning) return;

    const pool = store.listWatch();
    if (!pool.length) {
      wx.showToast({ title: '自选池是空的，先添加标的', icon: 'none' });
      return;
    }

    this.setData({ scanning: true });
    wx.showLoading({ title: '扫描中…', mask: true });

    try {
      const symbols = pool.map(function (s) { return agent.tencentSymbol(s.code); });
      const quotes = await tx.fetchQuotes(symbols);

      const hits = [];
      const self = this;
      pool.forEach(function (s) {
        const q = quotes[agent.tencentSymbol(s.code).toLowerCase()];
        if (!q || !q.price) return;
        const r = self.judge(q);
        if (!r) return;
        hits.push({
          code: s.code,
          name: s.name || q.code || s.code,
          signal_type: r.signal_type,
          price: q.price,
          detail: r.detail
        });
      });

      const added = store.appendSignals(hits);
      wx.hideLoading();
      this.refreshSignals();
      this.setData({ tab: added ? 'sig' : this.data.tab });

      wx.showToast({
        title: hits.length
          ? (added ? '命中 ' + hits.length + ' 个信号' : '命中的信号今天已记过')
          : '本次无新信号',
        icon: 'none',
        duration: 2200
      });
    } catch (e) {
      wx.hideLoading();
      wx.showModal({
        title: '扫描失败',
        content: (e && e.message) || '行情接口不通，去「设置 → 数据源诊断」看看',
        showCancel: false
      });
    }

    this.setData({ scanning: false });
  },

  /* ---------------- 池子维护 ---------------- */

  onRefreshPool() {
    this.load().then(function () {
      wx.showToast({ title: '已刷新', icon: 'none' });
    });
  },

  onAdd() {
    const self = this;
    wx.showModal({
      title: '添加标的',
      editable: true,
      placeholderText: '输入 6 位代码，如 600519 / 510300',
      success(res) {
        if (!res.confirm || !res.content) return;
        self.addStock(res.content.trim());
      }
    });
  },

  async addStock(code) {
    const c = String(code || '').trim();
    if (!/^\d{6}$/.test(c)) {
      wx.showToast({ title: '请输入 6 位代码', icon: 'none' });
      return;
    }
    if (store.hasWatch(c)) {
      wx.showToast({ title: '已经在自选里了', icon: 'none' });
      return;
    }

    wx.showLoading({ title: '添加中…', mask: true });
    let name = c;
    try {
      // 顺手查一下名称，省得池子里一直显示裸代码
      const s = await em.search(c, 1);
      if (s.data && s.data[0]) name = s.data[0].name;
    } catch (e) {
      // 查名失败不影响加入
    }
    wx.hideLoading();

    const res = store.addWatch(c, name);
    wx.showToast({ title: res.msg, icon: 'none' });
    if (res.ok) this.load();
  },

  onLongPress(e) {
    const code = e.currentTarget.dataset.code;
    const name = e.currentTarget.dataset.name || code;
    const self = this;
    wx.showActionSheet({
      itemList: ['从自选移除', '查看详情'],
      success(res) {
        if (res.tapIndex === 0) self.removeStock(code, name);
        if (res.tapIndex === 1) self.goDetailByCode(code, name);
      }
    });
  },

  removeStock(code, name) {
    const self = this;
    wx.showModal({
      title: '移除标的',
      content: '确认把 ' + name + ' 移出自选？',
      success(res) {
        if (!res.confirm) return;
        store.removeWatch(code);
        wx.showToast({ title: '已移除', icon: 'none' });
        self.load();
      }
    });
  },

  goDetail(e) {
    this.goDetailByCode(e.currentTarget.dataset.code, e.currentTarget.dataset.name || '');
  },

  goDetailByCode(code, name) {
    if (!code) return;
    app.globalData.focusSymbol = code;
    wx.navigateTo({ url: '/pages/detail/detail?code=' + code + '&name=' + encodeURIComponent(name || '') });
  }
});
