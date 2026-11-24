/**
 * AI 卡片组件
 *
 * 后端 /api/agent/chat 会返回结构化 cards（quotes / rank / signals / news /
 * metrics / table / note）。这里不追求 1:1 还原 Web 版，只把信息按「左标题 +
 * 右数值」的统一形态呈现，保证手机上一眼能扫。
 *
 * 卡片数据由 utils/format.js 的 cardVM() 预先转成视图模型后传入。
 */
Component({
  properties: {
    card: {
      type: Object,
      value: null
    }
  },

  methods: {
    onRowTap(e) {
      const code = e.currentTarget.dataset.code;
      if (code) this.triggerEvent('open', { code: code });
    }
  }
});
