/**
 * 设置 —— 数据源诊断 + 本地数据
 *
 * 改造后没有服务器地址、没有登录、没有请求通道可选，所以这一页改成
 * 「哪一路接口通不通」：小程序最常见的故障是域名没加进白名单，
 * 这里能直接看出是哪一条挂了、挂在哪。
 */
const tx = require('../../services/tencent');
const em = require('../../services/eastmoney');
const store = require('../../services/store');
const { APP_NAME, VERSION, REQUEST_HOSTS } = require('../../config/index');

/** 诊断项：每项一个能独立跑通的最小请求 */
const PROBES = [
  {
    key: 'quote',
    name: '腾讯行情（指数）',
    host: 'qt.gtimg.cn',
    desc: '全球指数、美股 ETF',
    run: function () { return tx.overview(); }
  },
  {
    key: 'rank',
    name: '东财榜单（资金榜）',
    host: 'push2.eastmoney.com',
    desc: '行情页、资金页、首页',
    run: function () { return em.hotMoney(1); }
  },
  {
    key: 'flow',
    name: '东财资金流（历史）',
    host: 'emdatah5.eastmoney.com',
    desc: '标的详情四档资金',
    run: function () { return em.fundFlow('510300'); }
  },
  {
    key: 'search',
    name: '东财搜索（suggest）',
    host: 'searchapi.eastmoney.com',
    desc: '搜索标的、自选取名',
    run: function () { return em.search('510300', 1); }
  },
  {
    key: 'news',
    name: '东财快讯（7x24）',
    host: 'np-listapi.eastmoney.com',
    desc: '财经快讯页',
    run: function () { return em.news(1); }
  }
];

Page({
  data: {
    appName: APP_NAME,
    version: VERSION,
    hosts: REQUEST_HOSTS,
    probes: [],
    checking: false,
    done: false,
    poolCount: 0,
    signalCount: 0,
    allOk: false
  },

  onLoad() {
    this.refreshStats();
    this.runCheck();
  },

  refreshStats() {
    this.setData({
      poolCount: store.listWatch().length,
      signalCount: store.listSignals().length
    });
  },

  /** 串行执行 —— 并发会让「哪一条慢」失去意义 */
  async runCheck() {
    if (this.data.checking) return;
    this.setData({ checking: true, done: false, probes: [] });

    const rows = [];
    for (let i = 0; i < PROBES.length; i++) {
      const p = PROBES[i];
      const t0 = Date.now();
      let ok = false;
      let msg = '';
      try {
        const r = await p.run();
        ok = !!r;
        if (!ok) msg = '返回为空';
      } catch (e) {
        msg = (e && e.message) || '失败';
      }
      rows.push({
        key: p.key,
        name: p.name,
        host: p.host,
        desc: p.desc,
        ok: ok,
        ms: Date.now() - t0,
        msg: msg
      });
      // 每跑完一项就刷新，用户不用等全部结束
      this.setData({ probes: rows.slice() });
    }

    this.setData({
      checking: false,
      done: true,
      allOk: rows.every(function (r) { return r.ok; })
    });
  },

  onRecheck() {
    this.runCheck();
  },

  onCopyHosts() {
    wx.setClipboardData({
      data: this.data.hosts.join('\n'),
      success: function () {
        wx.showToast({ title: '域名已复制', icon: 'none' });
      }
    });
  },

  onClearSignals() {
    const self = this;
    wx.showModal({
      title: '清空信号',
      content: '本地信号记录会全部删除，不可恢复。确定？',
      success(res) {
        if (!res.confirm) return;
        store.clearSignals();
        self.refreshStats();
        wx.showToast({ title: '已清空', icon: 'none' });
      }
    });
  },

  onClearAll() {
    const self = this;
    wx.showModal({
      title: '清空本地数据',
      content: '自选池、信号、AI 对话记录都会被删除，且无法恢复。确定？',
      confirmText: '全部清空',
      success(res) {
        if (!res.confirm) return;
        store.clearAll();
        self.refreshStats();
        wx.showToast({ title: '已清空', icon: 'none' });
      }
    });
  }
});
