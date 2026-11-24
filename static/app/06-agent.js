/* ==========================================================================
 * 游龙 Agent · 前端模块 06 · AI 助手 / 主题与图表配色
 * 由 static/index.html 的内联脚本按域拆分而来；加载顺序敏感，请勿调整顺序。
 * ========================================================================== */
/* ---------- AI 助手 ---------- */
function addMsg(role, text) {
  const wrap = document.createElement("div");
  wrap.className = "msg " + role;
  const meta = document.createElement("div");
  meta.className = "meta";
  meta.textContent = role === "user" ? "我" : "游龙 Agent · " + new Date().toLocaleTimeString();
  const bubble = document.createElement("div");
  bubble.className = "bubble";
  bubble.textContent = text;
  const avatar = document.createElement("div");
  avatar.className = "avatar";
  avatar.textContent = role === "user" ? "我" : "AI";
  wrap.append(meta, bubble, avatar);
  $("chatList").appendChild(wrap);
  $("chatList").scrollTop = $("chatList").scrollHeight;
  return bubble;
}
/* 发送锁：单次回答可能耗时数十秒，期间必须禁止并发发送，
   否则会连续轰炸后端、并在聊天区堆叠多个「思考中…」气泡。 */
let _chatSending = false;

/* 流式渲染时的节流：每 ~80ms 重排一次，避免逐字重排整段 DOM 造成掉帧。
   注意气泡内只在流式过程中用 textContent 累积（快、无 XSS 风险），
   结束后再用既有 mdRender 做一次最终渲染。 */
function _makeStreamRenderer(bubble) {
  let raw = "";
  let timer = null, dirty = false;
  const flush = () => {
    timer = null;
    if (!dirty) return;
    dirty = false;
    bubble.textContent = raw;                       // 流式中：纯文本，够快
    const list = $("chatList");
    if (list) list.scrollTop = list.scrollHeight;
  };
  return {
    push(text) {
      raw += text;
      dirty = true;
      if (timer) return;
      timer = setTimeout(flush, 80);
    },
    finish() {
      if (timer) { clearTimeout(timer); timer = null; }
      const final = raw;
      raw = "";
      dirty = false;
      return final;
    },
  };
}

/* SSE 流式问答。返回 {ok:true, answer} 或 {ok:false, reason}。
   用 fetch + ReadableStream 而非 EventSource：EventSource 不支持 POST，
   也无法沿用项目的 session cookie / 401 处理路径。 */
async function chatStreamInto(question, bubble, onMeta) {
  const res = await fetch(API + "/api/agent/chat-stream", {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question }),
  });
  if (res.status === 401 && authEnabled) { showLogin("登录已过期，请重新登录"); throw new Error("未登录"); }
  if (!res.ok) throw new Error("HTTP " + res.status);
  if (!res.body || !res.body.getReader) return { ok: false, reason: "no-stream" };   // 老浏览器降级

  const renderer = _makeStreamRenderer(bubble);
  const reader = res.body.getReader();
  const dec = new TextDecoder("utf-8");
  let buf = "";
  let gotDelta = false;
  let finalAnswer = "";

  const handleEvent = (payload) => {
    if (payload === "[DONE]") return;
    let ev;
    try { ev = JSON.parse(payload); } catch (e) { return; }
    if (ev.type === "meta") { if (onMeta) onMeta(ev); }
    else if (ev.type === "delta") { gotDelta = true; renderer.push(ev.text || ""); }
    else if (ev.type === "done") { finalAnswer = ev.answer || ""; }
    else if (ev.type === "error") { throw new Error(ev.msg || "处理失败"); }
  };

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    // SSE 以空行分隔事件；\n\n 或 \r\n\r\n 都要兼容
    let idx;
    while ((idx = buf.search(/\r?\n\r?\n/)) >= 0) {
      const chunk = buf.slice(0, idx);
      buf = buf.slice(idx).replace(/^\r?\n\r?\n/, "");
      chunk.split(/\r?\n/).forEach(line => {
        if (line.startsWith("data:")) handleEvent(line.slice(5).trim());
      });
    }
  }
  // 处理结尾可能残留的最后一个事件（没有以空行收尾时）
  if (buf.trim()) {
    buf.split(/\r?\n/).forEach(line => {
      if (line.startsWith("data:")) handleEvent(line.slice(5).trim());
    });
  }

    const raw = renderer.finish();
  if (!gotDelta) return { ok: false, reason: "no-delta" };
  return { ok: true, answer: finalAnswer || raw };
}

async function sendChat() {
  if (_chatSending) return;
  const q = $("chatInput").value.trim();
  if (!q) return;
  _chatSending = true;
  $("chatSend").disabled = true;
  $("chatInput").value = "";
  addMsg("user", q);
  const bubble = addMsg("ai", "");
  bubble.classList.add("typing");
  bubble.textContent = "思考中…";
  try {
    const r = await chatStreamInto(q, bubble, (meta) => {
      // 工具已取数完成 → 把「思考中…」换成更诚实的阶段提示
      if (meta && meta.tool) bubble.textContent = "正在整理" + (meta.tool_ok === false ? "（数据未取到）" : "") + "…";
    });
    bubble.classList.remove("typing");
    if (r.ok) {
      // 结束后用既有 mdRender 做一次最终渲染（escape-first，无 XSS 风险）
      bubble.classList.add("markdown-body");
      bubble.innerHTML = mdRender(r.answer || "");
    } else {
      // 流式不可用（老内核 / 代理剥离 body）→ 退回非流式，行为与旧版一致
      const res = await api("/api/agent/chat", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ question: q }) });
      if (res.success) { bubble.classList.add("markdown-body"); bubble.innerHTML = mdRender(res.answer || ""); }
      else bubble.textContent = "出错了：" + (res.msg || "");
    }
  } catch (e) {
    bubble.classList.remove("typing");
    bubble.textContent = "网络错误：" + e.message;
  } finally {
    _chatSending = false;
    $("chatSend").disabled = false;
  }
}
$("chatSend").addEventListener("click", sendChat);
/* 输入法组合中（拼音按 Enter 确认候选词）不发送，否则消息会被截断送出。 */
$("chatInput").addEventListener("keydown", e => {
  if (e.key === "Enter" && !e.isComposing && e.keyCode !== 229) sendChat();
});
$("aiReset").addEventListener("click", async () => {
  /* 清空不可恢复，与同页其他删除操作保持一致，先二次确认。 */
  if (!(await uiConfirm("确定清空当前会话？历史消息将不可恢复。", { okText: "清空", danger: true }))) return;
  await api("/api/agent/reset", {method:"POST"});
  $("chatList").innerHTML = "";
  addMsg("ai", "会话已清空。我是游龙 Agent，可以帮你查全球行情、看资金、读新闻、盯监控。试试下面的快捷问题 👇");
});
$("quickQ").addEventListener("click", e => {
  if (e.target.classList.contains("chip")) { $("chatInput").value = e.target.textContent; sendChat(); }
});

/* ---------- 主题切换 ---------- */
/* ---------- 图表主题：颜色统一从 CSS 变量读取 ----------
   旧实现把轴文字/网格线写成硬编码深色（#7d8590 / #2d3648 / #c9d1d9），
   切到亮色主题后图表仍是深色配色，对比度极差。
   这里统一走 CSS 变量，并在主题切换时对存活图表重设 option。 */
function chartColors() {
  const cs = getComputedStyle(document.documentElement);
  const pick = (name, fallback) => (cs.getPropertyValue(name) || "").trim() || fallback;
  return {
    axis: pick("--text2", "#7d8590"),          // 轴标签
    split: pick("--border", "#2d3648"),        // 网格线
    text: pick("--text", "#c9d1d9"),           // 图例/文字
    up: pick("--up", "#f43f5e"),               // 红涨
    down: pick("--down", "#00b96b"),           // 绿跌
    accent: pick("--accent2", "#f0a93a"),      // 折线主色
    tooltipBg: pick("--bg3", "#1c2430"),
  };
}
/* 移动端（触屏）适配：
   - 十字准星需要精确落点，触屏上很难对准 → 改 shadow 指示器
   - dataZoom inside 支持双指缩放/拖动平移 */
function _isTouch() {
  return (window.matchMedia && window.matchMedia("(pointer: coarse)").matches) || IS_MOBILE();
}
function chartTouchBase() {
  if (!_isTouch()) return {};
  return {
    tooltip: { axisPointer: { type: "shadow" } },
    dataZoom: [
      // zoomLock: 触屏下锁定双指缩放（iOS Safari/PWA 上双指缩放会与页面上下滚动
      // 手势抢占，导致图表难以滚动浏览），只保留单指水平平移。
      { type: "inside", xAxisIndex: 0, zoomOnMouseWheel: false, moveOnMouseMove: true, moveOnMouseWheel: false, zoomLock: true },
    ],
  };
}
/* 记录所有存活图表，供主题切换时统一重绘 */
const _liveCharts = new Set();
function _trackChart(ch) { if (ch) _liveCharts.add(ch); return ch; }
function _rethemeCharts() {
  const c = chartColors();
  _liveCharts.forEach(ch => {
    try {
      if (!ch || ch.isDisposed && ch.isDisposed()) return;
      ch.setOption({
        textStyle: { color: c.text },
        legend: { textStyle: { color: c.text } },
        xAxis: Array.isArray(ch.getOption().xAxis)
          ? ch.getOption().xAxis.map(() => ({ axisLabel: { color: c.axis }, splitLine: { lineStyle: { color: c.split } } }))
          : { axisLabel: { color: c.axis }, splitLine: { lineStyle: { color: c.split } } },
        yAxis: Array.isArray(ch.getOption().yAxis)
          ? ch.getOption().yAxis.map(() => ({ axisLabel: { color: c.axis }, splitLine: { lineStyle: { color: c.split } } }))
          : { axisLabel: { color: c.axis }, splitLine: { lineStyle: { color: c.split } } },
      });
    } catch (e) { /* 单个图表重绘失败不影响其他 */ }
  });
}

function setTheme(t) {
  document.documentElement.setAttribute("data-theme", t);
  document.body.setAttribute("data-theme", t);
  localStorage.setItem("zt-theme", t);
  const btn = $("themeBtn");
  if (btn) btn.textContent = t === "light" ? "🌙 切换深色主题" : "🌗 切换亮色主题";
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.content = t === "light" ? "#f3f5f9" : "#0b0e14";
  // 存活图表跟随主题（颜色取自 CSS 变量，切换后需重设一次）
  setTimeout(_rethemeCharts, 0);
}
(function initTheme() {
  const saved = localStorage.getItem("zt-theme");
  const sysLight = window.matchMedia && matchMedia("(prefers-color-scheme: light)").matches;
  const t = saved === "light" || saved === "dark" ? saved : (sysLight ? "light" : "dark");
  setTheme(t);
})();
$("themeBtn").addEventListener("click", () => {
  const cur = document.documentElement.getAttribute("data-theme") || "dark";
  setTheme(cur === "light" ? "dark" : "light");
});

