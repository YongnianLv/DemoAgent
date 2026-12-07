/**
 * 财经快讯 —— 财联社 7×24 + 华尔街见闻快讯聚合
 * 接口：GET /api/news?limit=30
 */
const { get } = require('../../utils/request');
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
      const res = await get('/api/news', { limit: 30 }, { timeout: 25000 });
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
