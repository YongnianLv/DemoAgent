/**
 * 登录页
 *
 * 后端默认 AUTH_ENABLED=false（本机开发模式），此时直接放行；
 * 一旦在 .env 里开启认证，未登录访问会 401，这里负责收口。
 */
const app = getApp();
const { get, post } = require('../../utils/request');

Page({
  data: {
    username: '',
    password: '',
    loading: false,
    error: '',
    needAuth: true
  },

  onLoad() {
    this.check();
  },

  async check() {
    try {
      const cfg = await get('/api/config', {}, { timeout: 12000 });
      if (!cfg.auth_enabled) {
        wx.reLaunch({ url: '/pages/home/home' });
        return;
      }
      if (cfg.user && cfg.user.username) {
        wx.reLaunch({ url: '/pages/home/home' });
        return;
      }
      this.setData({ needAuth: true });
    } catch (e) {
      this.setData({ error: e.message || '连不上服务' });
    }
  },

  onUser(e) {
    this.setData({ username: e.detail.value });
  },

  onPass(e) {
    this.setData({ password: e.detail.value });
  },

  async onSubmit() {
    const username = (this.data.username || '').trim();
    const password = (this.data.password || '').trim();
    if (!username || !password) {
      this.setData({ error: '请输入用户名和密码' });
      return;
    }
    this.setData({ loading: true, error: '' });
    try {
      await post('/api/auth/login', { username: username, password: password }, { timeout: 20000, noAuthRedirect: true });
      await app.reload();
      wx.reLaunch({ url: '/pages/home/home' });
    } catch (e) {
      this.setData({ loading: false, error: e.message || '登录失败' });
    }
  },

  goSettings() {
    wx.navigateTo({ url: '/pages/settings/settings' });
  }
});
