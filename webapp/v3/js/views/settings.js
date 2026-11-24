/* ==========================================================================
 * 游龙 Agent v3 · 设置（二级页）
 *
 * 只做四件事：换主题、配 LLM、看账户、看版本。
 * 非管理员进入时自动隐藏「AI 引擎」与「账户管理」两块，不做无效点击。
 * ========================================================================== */

import { api, apiBase, setApiBase } from '../core/api.js';
import { esc } from '../core/dom.js';
import { icon } from '../core/icons.js';
import { openPage } from '../core/router.js';
import { toast, confirmDialog } from '../core/ui.js';
import { store } from '../core/store.js';

export function open() {
  openPage({
    name: 'settings',
    title: '设置',
    render: renderSettings,
  });
}

function applyTheme(mode) {
  const t = mode === 'system'
    ? (matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark')
    : mode;
  document.documentElement.setAttribute('data-theme', t);
  localStorage.setItem('yl-theme', mode);
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.content = t === 'light' ? '#f2f4f8' : '#0a0e16';
}

function currentThemeMode() {
  return localStorage.getItem('yl-theme') || 'system';
}

async function renderSettings(body) {
  const cfg = store.get('config') || {};
  const user = store.get('user');
  const isAdmin = user?.role === 'admin';

  let settings = null;
  if (isAdmin) {
    try {
      settings = await api.get('/api/settings');
    } catch (e) {
      console.warn('[settings]', e);
    }
  }

  const mode = currentThemeMode();
  const llm = settings?.llm || {};

  body.innerHTML = `
    <div class="dc-group">
      <div class="dc-group-title">服务器</div>
      <div class="list">
        <div class="form-field">
          <div class="form-label">后端地址</div>
          <input class="form-input" data-api-base value="${esc(apiBase())}" placeholder="https://xxx.trycloudflare.com" autocapitalize="off" autocorrect="off">
          <div class="form-hint">网页版和接口不同源，必须填公网能访问的地址。地址变了在这里改，不用重新发版。</div>
        </div>
        <div class="form-field">
          <div class="row" style="gap:8px">
            <button class="btn btn--primary grow" data-save-base>保存并重载</button>
            <button class="btn" data-test-base>测试连接</button>
          </div>
        </div>
      </div>
    </div>

    <div class="dc-group">
      <div class="dc-group-title">外观</div>
      <div class="list">
        <div class="form-field">
          <div class="form-label">主题</div>
          <div class="seg" data-theme-seg>
            <button class="seg-item ${mode === 'dark' ? 'is-active' : ''}" data-mode="dark">深色</button>
            <button class="seg-item ${mode === 'light' ? 'is-active' : ''}" data-mode="light">浅色</button>
            <button class="seg-item ${mode === 'system' ? 'is-active' : ''}" data-mode="system">跟随系统</button>
          </div>
        </div>
      </div>
    </div>

    ${isAdmin ? `
    <div class="dc-group">
      <div class="dc-group-title">AI 引擎</div>
      <div class="list">
        <div class="form-field">
          <div class="form-label">API 地址</div>
          <input class="form-input" data-llm="base_url" value="${esc(llm.base_url || '')}" placeholder="https://api.deepseek.com" autocapitalize="off" autocorrect="off">
        </div>
        <div class="form-field">
          <div class="form-label">模型</div>
          <input class="form-input" data-llm="model" value="${esc(llm.model || '')}" placeholder="deepseek-v4-flash" autocapitalize="off" autocorrect="off">
        </div>
        <div class="form-field">
          <div class="form-label">API Key</div>
          <input class="form-input" data-llm="api_key" type="password" placeholder="${llm.has_api_key ? '已配置（留空则不修改）' : '未配置'}" autocomplete="off">
          <div class="form-hint">留空表示沿用现有 Key。保存后即时生效，无需重启。</div>
        </div>
        <div class="form-field">
          <div class="form-label">超时（秒）</div>
          <input class="form-input" data-llm="timeout" type="number" inputmode="numeric" value="${esc(String(llm.timeout || 60))}">
        </div>
        <div class="form-field">
          <div class="row" style="gap:8px">
            <button class="btn btn--primary grow" data-save-llm>保存</button>
            <button class="btn" data-test-llm>测试连接</button>
          </div>
        </div>
      </div>
    </div>` : ''}

    <div class="dc-group">
      <div class="dc-group-title">账户</div>
      <div class="list">
        <div class="cell">
          <div class="cell-icon">${icon('star')}</div>
          <div class="cell-main">
            <div class="cell-label">${esc(user?.username || '未登录')}</div>
            <div class="cell-desc">${user?.role === 'admin' ? '管理员' : user ? '访客' : '当前未开启登录'}</div>
          </div>
        </div>
        ${user ? `
        <div class="cell" data-logout style="cursor:pointer">
          <div class="cell-icon" style="color:var(--up)">${icon('close')}</div>
          <div class="cell-main"><div class="cell-label" style="color:var(--up)">退出登录</div></div>
        </div>` : ''}
      </div>
    </div>

    <div class="dc-group">
      <div class="dc-group-title">关于</div>
      <div class="list">
        <div class="cell">
          <div class="cell-main">
            <div class="cell-label">版本</div>
            <div class="cell-desc">${esc(cfg.version || '--')} · ${esc(cfg.build_time || '')}</div>
          </div>
        </div>
        <div class="cell">
          <div class="cell-main">
            <div class="cell-label">AI 状态</div>
            <div class="cell-desc">${cfg.llm_enabled ? '已接入大模型' : '未配置 Key（使用规则回答）'}</div>
          </div>
          <span class="badge ${cfg.llm_enabled ? 'badge--accent' : ''}">${cfg.llm_enabled ? '在线' : '离线'}</span>
        </div>
      </div>
    </div>

    <div class="center dim small" style="padding:8px 0 20px">
      游龙 Agent · 数据来自公开行情接口，不构成投资建议
    </div>
  `;

  // 服务器地址：保存后重载，让 api.js 用新地址
  body.querySelector('[data-save-base]')?.addEventListener('click', () => {
    const input = body.querySelector('[data-api-base]');
    setApiBase(input ? input.value : '');
    location.reload();
  });

  body.querySelector('[data-test-base]')?.addEventListener('click', async (e) => {
    const btn = e.currentTarget;
    const input = body.querySelector('[data-api-base]');
    const url = String((input && input.value) || '').trim().replace(/\/+$/, '');
    if (!url) {
      toast('请先填后端地址', { type: 'danger' });
      return;
    }
    btn.disabled = true;
    btn.textContent = '测试中…';
    try {
      const res = await fetch(url + '/api/config', { credentials: 'include' });
      const json = await res.json();
      toast('连接成功 · 版本 ' + (json.version || '?'));
    } catch (err) {
      toast('连接失败：' + (err.message || ''), { type: 'danger' });
    } finally {
      btn.disabled = false;
      btn.textContent = '测试连接';
    }
  });

  // 主题
  body.querySelector('[data-theme-seg]')?.addEventListener('click', (e) => {
    const btn = e.target.closest('[data-mode]');
    if (!btn) return;
    const m = btn.dataset.mode;
    applyTheme(m);
    body.querySelectorAll('[data-mode]').forEach((b) => b.classList.toggle('is-active', b.dataset.mode === m));
  });

  // 退出登录
  body.querySelector('[data-logout]')?.addEventListener('click', async () => {
    if (!(await confirmDialog('确定退出登录？', { okText: '退出', danger: true }))) return;
    try { await api.post('/api/auth/logout', {}); } catch (e) { /* ignore */ }
    location.reload();
  });

  // LLM 保存
  body.querySelector('[data-save-llm]')?.addEventListener('click', async () => {
    const payload = {};
    body.querySelectorAll('[data-llm]').forEach((input) => {
      const v = input.value.trim();
      if (v) payload[input.dataset.llm] = v;
    });
    try {
      const res = await api.post('/api/settings/llm', payload);
      toast(res.msg || '已保存');
    } catch (e) {
      toast(e.message || '保存失败', { type: 'danger' });
    }
  });

  // 测试连接
  body.querySelector('[data-test-llm]')?.addEventListener('click', async (e) => {
    const btn = e.currentTarget;
    btn.disabled = true;
    btn.textContent = '测试中…';
    try {
      const res = await api.post('/api/settings/llm/test', {}, { timeout: 45000 });
      toast(res.success ? '模型连接正常' : (res.msg || '连接失败'), { type: res.success ? '' : 'danger' });
    } catch (err) {
      toast(err.message || '测试失败', { type: 'danger' });
    } finally {
      btn.disabled = false;
      btn.textContent = '测试连接';
    }
  });
}
