/**
 * 游龙 Agent 小程序 · 应用入口
 *
 * 职责很薄：
 *   1. 启动时拉一次 /api/config（版本、交易时段、是否开启登录）
 *   2. 需要登录时跳登录页
 *   3. 暴露 app.ready() 给页面等待启动完成
 *
 * 业务全部在 pages/ 里，接口调用统一走 utils/request.js。
 */
const { request } = require('./utils/request');

App({
  globalData: {
    config: null,
    bootError: '',
    /** 最近一次进入的标的（供 AI 追问时带上下文） */
    focusSymbol: ''
  },

  onLaunch() {
    this.bootPromise = this.boot();
  },

  async boot() {
    try {
      const cfg = await request('/api/config', { timeout: 12000 });
      this.globalData.config = cfg || {};
      this.globalData.bootError = '';
      this.maybeGotoLogin();
      return this.globalData.config;
    } catch (e) {
      this.globalData.bootError = e && e.message ? e.message : '连接服务失败';
      return null;
    }
  },

  /** 页面里 `await app.ready()` 拿配置；已启动过则立即返回缓存 */
  ready() {
    if (!this.bootPromise) this.bootPromise = this.boot();
    return this.bootPromise;
  },

  /** 重新拉配置（设置页改完地址后调用） */
  reload() {
    this.bootPromise = this.boot();
    return this.bootPromise;
  },

  maybeGotoLogin() {
    const cfg = this.globalData.config || {};
    const logged = !!(cfg.user && cfg.user.username);
    if (!cfg.auth_enabled || logged) return;
    const pages = getCurrentPages();
    const cur = pages.length ? pages[pages.length - 1].route : '';
    if (cur === 'pages/login/login') return;
    // 启动阶段页面栈还没就绪，稍等一拍再跳，避免 reLaunch 落空
    setTimeout(() => {
      wx.reLaunch({ url: '/pages/login/login' });
    }, 60);
  },

  /** 交易时段（后端按 A 股时间判定，前端只做展示） */
  isTrading() {
    const cfg = this.globalData.config || {};
    return !!cfg.trading_session;
  }
});
