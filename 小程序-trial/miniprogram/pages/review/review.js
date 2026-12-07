/**
 * 每日行情总结
 *
 * 数据来源：services/agent.marketReview()（本地规则引擎，读东财/腾讯公开数据）
 * 返回：{title, article, source, updated_at}
 *
 * 本地生成，秒出，不需要等模型；三档风格只是行文结构不同。
 */
const agent = require('../../services/agent');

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
      const res = await agent.marketReview(this.data.style);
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
