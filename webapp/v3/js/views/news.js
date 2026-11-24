/* ==========================================================================
 * 游龙 Agent v3 · 财经快讯（二级页）
 * 纯列表：来源 + 时间 + 标题，点击去原文。
 * ========================================================================== */

import { api } from '../core/api.js';
import { esc, safeUrl } from '../core/dom.js';
import { icon } from '../core/icons.js';
import { dateTime } from '../core/format.js';
import { openPage } from '../core/router.js';
import { emptyState, attachPullToRefresh } from '../core/ui.js';

export function open() {
  openPage({
    name: 'news',
    title: '财经快讯',
    render: renderNews,
  });
}

async function renderNews(body) {
  body.innerHTML = `${'<div class="skeleton sk-row"></div>'.repeat(8)}`;

  const load = async () => {
    try {
      const res = await api.get('/api/news', { limit: 40 }, { timeout: 20000 });
      const items = res.data || [];
      if (!items.length) {
        body.innerHTML = emptyState({ iconName: 'news', title: '暂无快讯', desc: '数据源暂时没有返回内容' });
        return;
      }

      body.innerHTML = `
        <div class="list">
          ${items.map((n) => {
            const url = safeUrl(n.url);
            const tag = url ? 'a' : 'div';
            return `
              <${tag} class="cell" ${url ? `href="${esc(url)}" target="_blank" rel="noopener"` : ''} style="align-items:flex-start">
                <div class="cell-main">
                  <div class="cell-label" style="line-height:1.55;font-size:15px">${esc(n.title || '')}</div>
                  <div class="cell-desc">
                    ${esc(n.source || '快讯')}${n.time ? ' · ' + esc(dateTime(n.time)) : ''}
                  </div>
                </div>
                ${url ? `<div class="cell-chevron">${icon('arrowUpRight')}</div>` : ''}
              </${tag}>
            `;
          }).join('')}
        </div>
        <div class="center dim small" style="padding:12px 0">来自财联社 / 华尔街见闻</div>
      `;
    } catch (e) {
      body.innerHTML = emptyState({ iconName: 'news', title: '加载失败', desc: e.message });
    }
  };

  attachPullToRefresh(body, load);
  await load();
}
