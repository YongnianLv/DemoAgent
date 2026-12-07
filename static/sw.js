/* 游龙 Agent PWA Service Worker — 网络优先 + 缓存兜底（保证页面始终最新）
 *
 * 设计要点：
 * - 预缓存「应用外壳 App Shell」（非空列表，防止 iOS 清缓存后离线打开无内容）；
 * - 页面/静态资源一律网络优先 → 服务器一发新版立即生效，离线回退缓存；
 * - 导航请求在「缓存也没有」时回退到 offline.html（而非 Safari 的“无网络”错误页）；
 * - 只读接口白名单做离线兜底，并带 7 天有效期，过期不再返回陈旧行情；
 * - 支持主线程 message 唤醒（应对 iOS 约 24h 不活跃后回收 SW/缓存）。
 */
/* 缓存名由构建版本派生：__BUILD_ID__ 由 Flask 的 /sw.js 路由替换为 APP_VERSION。
   这样发版时不需要手动改这一行 —— 忘记改会导致用户一直命中旧缓存、拿到旧前端。 */
const CACHE_NAME = "youlong-agent-__BUILD_ID__";
const OFFLINE_URL = "/static/offline.html";
const CACHE_MAX_AGE = 7 * 24 * 60 * 60 * 1000;   // 缓存条目最长存活 7 天

// 应用外壳：支撑界面骨架的最小资源集（必须非空）
// v3 用原生 ES Modules，浏览器会按 import 逐个请求 —— 必须显式预缓存全部模块，
// 否则「首页能打开但点任何 tab 都白屏」。新增视图模块时记得同步这里。
const STATIC_ASSETS = [
  "/",
  "/static/v3/index.html",
  "/static/offline.html",
  "/static/manifest.json",
  "/static/icon-192.png",
  "/static/icon-512.png",
  "/static/icon-maskable-512.png",
  "/static/apple-touch-icon-180.png",
  // 样式
  "/static/v3/styles/tokens.css",
  "/static/v3/styles/base.css",
  "/static/v3/styles/components.css",
  "/static/v3/styles/views.css",
  // 入口与桥
  "/static/v3/js/main.js",
  "/static/v3/js/agentbridge.js",
  // 核心
  "/static/v3/js/core/api.js",
  "/static/v3/js/core/dom.js",
  "/static/v3/js/core/format.js",
  "/static/v3/js/core/icons.js",
  "/static/v3/js/core/router.js",
  "/static/v3/js/core/store.js",
  "/static/v3/js/core/ui.js",
  "/static/v3/js/core/chart.js",
  // 视图
  "/static/v3/js/views/home.js",
  "/static/v3/js/views/market.js",
  "/static/v3/js/views/money.js",
  "/static/v3/js/views/monitor.js",
  "/static/v3/js/views/chat.js",
  "/static/v3/js/views/detail.js",
  "/static/v3/js/views/datacenter.js",
  "/static/v3/js/views/news.js",
  "/static/v3/js/views/backtest.js",
  "/static/v3/js/views/settings.js"
];

// 离线兜底可用的只读接口（仅在网络失败时返回上一次结果，避免在线时读到旧行情）
const API_FALLBACK_PATHS = [
  "/api/config",
  "/api/market-overview",
  "/api/datacenter/modules"
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) =>
      // 单个资源缺失不应导致整个 install 失败
      Promise.all(STATIC_ASSETS.map((url) => cache.add(url).catch(() => null)))
    )
  );
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)))
    )
  );
  self.clients.claim();
});

// 主线程可发 { type: "yl-wake" } 唤醒 SW；顺带回一个 pong 便于自检
self.addEventListener("message", (event) => {
  const data = event.data || {};
  if (data.type === "yl-wake") {
    // 顺手刷新一次外壳，抵消 iOS 长时间不活跃后的缓存回收
    event.waitUntil(
      caches.open(CACHE_NAME).then((cache) =>
        Promise.all(STATIC_ASSETS.map((url) => cache.add(url).catch(() => null)))
      )
    );
    if (event.source && event.source.postMessage) {
      event.source.postMessage({ type: "yl-awake", cache: CACHE_NAME });
    }
  }
});

// 写入缓存时附带时间戳响应头，便于读取时判断是否过期
function putWithTime(cache, req, res) {
  try {
    const headers = new Headers(res.headers);
    headers.set("x-sw-cached-at", String(Date.now()));
    const body = res.clone().blob();
    return body.then((b) => cache.put(req, new Response(b, { status: res.status, statusText: res.statusText, headers })));
  } catch (e) {
    return Promise.resolve();
  }
}

// 读取缓存，并检查是否超过有效期
function matchFresh(req) {
  return caches.match(req).then((cached) => {
    if (!cached) return null;
    const at = Number(cached.headers.get("x-sw-cached-at") || 0);
    if (at && Date.now() - at > CACHE_MAX_AGE) return null;   // 过期 → 视为未命中
    return cached;
  });
}

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;

  const url = new URL(req.url);
  if (url.origin !== location.origin) return;

  // 1) 页面导航：网络优先 → 缓存 → offline.html
  if (req.mode === "navigate") {
    event.respondWith(
      fetch(req)
        .then((response) => {
          if (response && response.ok) {
            const clone = response.clone();
            caches.open(CACHE_NAME).then((cache) => cache.put(req, clone));
          }
          return response;
        })
        .catch(() =>
          caches.match(req).then(
            (cached) =>
              cached || caches.match("/") || caches.match("/static/index.html") || caches.match(OFFLINE_URL) || Response.error()
          )
        )
    );
    return;
  }

  // 2) 接口请求：在线一律走网络；仅当网络失败且是只读白名单时回退缓存（并查有效期）
  if (url.pathname.startsWith("/api/")) {
    if (!API_FALLBACK_PATHS.includes(url.pathname)) return;
    event.respondWith(
      fetch(req)
        .then((res) => {
          if (res && res.ok) {
            const clone = res.clone();
            caches.open(CACHE_NAME).then((cache) => putWithTime(cache, req, clone));
          }
          return res;
        })
        .catch(() => matchFresh(req).then((cached) => cached || Response.error()))
    );
    return;
  }

  // 3) 静态资源：网络优先（服务器有新版本立即生效），离线回退缓存
  event.respondWith(
    fetch(req)
      .then((response) => {
        if (response && response.ok) {
          const clone = response.clone();
          caches.open(CACHE_NAME).then((cache) => cache.put(req, clone));
        }
        return response;
      })
      .catch(() =>
        caches.match(req).then(
          (cached) => cached || caches.match("/static/index.html") || caches.match(OFFLINE_URL)
        )
      )
  );
});
