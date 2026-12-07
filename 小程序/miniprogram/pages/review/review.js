/**
 * 每日行情总结
 *
 * 接口：POST /api/agent/market-review?style=professional|vivid|concise
 * 返回：{title, article, source, llm_ok, updated_at}
 *
 * 生成较慢（要采指数/技术面/新闻/资金，再交给模型写），所以做成显式点击，
 * 不做自动加载。
 */
const { post } = require('../../utils/request');

const STYLES = [
  { key: 'professional', label: '专业简练' },
  { key: 'vivid', label: '自媒体' },
  { key: 'concise', label: '极简要点' }
];

Page({
  data: {
    styles: STYLES,
    style: 'professional',
    title: '',
    paragraphs: [],
    source: '',
    updatedAt: '',
    loading: false,
    error: '',
    generated: false
  },

  onLoad() {
    this.generate();
  },

  onStyle(e) {
    const key = e.currentTarget.dataset.key;
    if (key === this.data.style || this.data.loading) return;
    this.setData({ style: key });
    this.generate();
  },

  async generate() {
    if (this.data.loading) return;
    this.setData({ loading: true, error: '' });
    try {
      const res = await post('/api/agent/market-review?style=' + this.data.style, {}, { timeout: 120000 });
      const article = res.article || '';
      this.setData({
        title: res.title || '每日行情总结',
        paragraphs: article.split(/\n{2,}/).map(function (p) {
          return p.trim();
        }).filter(Boolean),
        source: res.source || '',
        updatedAt: res.updated_at || '',
        loading: false,
        generated: true
      });
    } catch (e) {
      this.setData({ loading: false, error: e.message || '生成失败' });
    }
  },

  onCopy() {
    const text = this.data.title + '\n\n' + this.data.paragraphs.join('\n\n');
    if (!this.data.paragraphs.length) return;
    wx.setClipboardData({ data: text });
  }
});
