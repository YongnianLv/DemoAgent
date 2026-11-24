/**
 * 设置
 *
 * 主要用途：改后端地址（真机调试 / 正式环境换域名时不用改代码重编译）。
 * 其余是运行状态自检，方便判断「是网络问题还是后端问题」。
 */
const app = getApp();
const { get, post, getBase, setBase, clearCookie } = require('../../utils/request');
const { API_BASE, VERSION } = require('../../config/index');

Page({
  data: {
    baseUrl: '',
    defaultBase: API_BASE,
    version: VERSION,

    testing: false,
    testMsg: '',
    testOk: false,

    cfg: null,
    llm: false,
    trading: false,
    authEnabled: false,
    user: null,
    roleText: ''
  },

  onLoad() {
    this.setData({ baseUrl: getBase() });
    this.refresh();
  },

  async refresh() {
    try {
      const cfg = await get('/api/config', {}, { timeout: 12000, noAuthRedirect: true });
      const user = cfg.user || null;
      this.setData({
        cfg: cfg,
        llm: !!cfg.llm_enabled,
        trading: !!cfg.trading_session,
        authEnabled: !!cfg.auth_enabled,
        user: user,
        roleText: user ? (user.role === 'admin' ? '管理员' : '只读') : (cfg.auth_enabled ? '未登录' : '免登录')
      });
    } catch (e) {
      this.setData({ testMsg: e.message || '连接失败', testOk: false });
    }
  },

  onInput(e) {
    this.setData({ baseUrl: e.detail.value });
  },

  async onTest() {
    const url = (this.data.baseUrl || '').trim();
    if (!url) {
      this.setData({ testMsg: '请先填写服务器地址', testOk: false });
      return;
    }
    this.setData({ testing: true, testMsg: '正在连接…', testOk: false });

    // 临时切换地址测试，失败则回滚
    const prev = getBase();
    setBase(url);
    try {
      const cfg = await get('/api/config', {}, { timeout: 10000, noAuthRedirect: true });
      this.setData({
        testing: false,
        testOk: true,
        testMsg: '连接成功 · 版本 ' + (cfg.version || '?') + (cfg.llm_enabled ? ' · 已接入大模型' : ' · 规则模式')
      });
      this.refresh();
    } catch (e) {
      setBase(prev);
      this.setData({ testing: false, testOk: false, testMsg: '连接失败：' + (e.message || '') });
    }
  },

  async onSave() {
    const url = (this.data.baseUrl || '').trim();
    if (!url) {
      wx.showToast({ title: '地址不能为空', icon: 'none' });
      return;
    }
    setBase(url);
    clearCookie();
    wx.showLoading({ title: '保存中…', mask: true });
    await app.reload();
    wx.hideLoading();
    wx.showToast({ title: '已保存', icon: 'none' });
    this.refresh();
  },

  onReset() {
    const self = this;
    wx.showModal({
      title: '恢复默认地址',
      content: '将使用代码里的默认地址：' + API_BASE,
      success(res) {
        if (!res.confirm) return;
        setBase('');
        clearCookie();
        self.setData({ baseUrl: API_BASE });
        app.reload();
        self.refresh();
      }
    });
  },

  onCopy() {
    wx.setClipboardData({ data: this.data.baseUrl || '' });
  },

  onLogout() {
    const self = this;
    wx.showModal({
      title: '退出登录',
      content: '确认退出当前账号？',
      success: async function (res) {
        if (!res.confirm) return;
        try {
          await post('/api/auth/logout', {}, { timeout: 10000, noAuthRedirect: true });
        } catch (e) {}
        clearCookie();
        await app.reload();
        wx.reLaunch({ url: '/pages/login/login' });
      }
    });
  }
});
