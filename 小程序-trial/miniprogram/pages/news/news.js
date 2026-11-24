/**
 * 财经快讯 —— 东方财富 7×24 快讯
 * 数据来源：services/eastmoney.news()（前端直连 np-listapi.eastmoney.com）
 */
const em = require('../../services/eastmoney');
const fmt = require('../../utils/format');

Page({
  data: {
    items: [],
    loading: true,
    error: ''
  },

  onLoad() {
    this.load();
  },

  onPullDownRefresh() {
    this.load().then(function () {
      wx.stopPullDownRefresh();
    });
  },

  async load() {
    this.setData({ loading: !this.data.items.length, error: '' });
    try {
      const res = await em.news(30);
      this.setData({
        items: (res.data || []).map(fmt.newsVM),
        loading: false
      });
    } catch (e) {
      this.setData({ loading: false, error: e.message || '加载失败' });
    }
  },

  onTap(e) {
    const i = e.currentTarget.dataset.index;
    const it = this.data.items[i];
    if (!it) return;
    wx.showModal({
      title: it.source || '快讯',
      content: (it.time ? it.time + '\n\n' : '') + (it.content || it.title),
      showCancel: true,
      cancelText: '关闭',
      confirmText: '复制',
      success(res) {
        if (res.confirm) {
          wx.setClipboardData({ data: it.title + '\n' + (it.content || '') });
        }
      }
    });
  }
});
