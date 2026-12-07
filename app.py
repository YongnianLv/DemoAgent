# -*- coding: utf-8 -*-
"""
股票 AI Agent 网站 — Flask 应用外壳。

v3.0 起前端换成 iOS PWA 优先的重构版（static/v3/），旧版保留在 /legacy。

本文件只保留「应用级」职责：
  1. 运行环境与路径准备（含 PyInstaller 打包兼容）
  2. 应用初始化：JSON 序列化、CORS、响应压缩
  3. 全局中间件：登录校验（before_request）、缓存控制（after_request）
  4. 静态页与基础接口：/、/legacy、/sw.js、/static/manifest.json、/favicon.ico、/api/health、/api/config
  5. 注册各域 Blueprint（见 routes/）与启动后台调度器

业务接口按域拆分在 routes/ 下：
  routes/auth.py     登录 / 登出 / 登录态
  routes/settings.py 设置中心（LLM / 用户权限 / 监控策略 / 运行日志）
  routes/market.py   ETF / 资金流向 / 新闻 / 大盘概览 / 同花顺数据中心
  routes/monitor.py  监控池 / 信号日志 / 手动扫描
  routes/stats.py    回测 / 策略统计
  routes/agent.py    AI 问答 / 财经简报 / 每日行情总结 / 工具清单

Agent 引擎（v3 重构）：
  agent/registry.py      工具协议与注册表（JSON Schema + handler）
  agent/tools_market.py  行情域工具      agent/tools_flow.py    资金域工具
  agent/tools_monitor.py 监控域工具      agent/tools_info.py    资讯/导航工具
  agent/orchestrator.py  多轮 function-calling 编排 + SSE 事件流
  agent/brain.py         对外稳定接口（兼容层）
"""
from __future__ import annotations

import json
import logging
import os
import sys
import threading
from datetime import datetime
from pathlib import Path

from flask import Flask, Response, jsonify, request, send_from_directory, session

# 确保包路径可用
BASE_DIR = Path(__file__).resolve().parent
if getattr(sys, "frozen", False):
    # PyInstaller 打包环境
    import config as _cfg
    BASE_DIR = _cfg.BASE_DIR
    for p in (str(BASE_DIR), str(BASE_DIR / "data_sources"), str(BASE_DIR / "services"), str(BASE_DIR / "agent")):
        if p not in sys.path:
            sys.path.insert(0, p)
sys.path.insert(0, str(BASE_DIR))

# 静态资源目录：打包环境在解压目录（_MEIPASS），开发环境在项目目录
if getattr(sys, "_MEIPASS", None):
    STATIC_DIR = Path(sys._MEIPASS) / "static"
else:
    STATIC_DIR = BASE_DIR / "static"

from config import APP_DEBUG, APP_HOST, APP_PORT, AUTH_ENABLED, ETF_TOP_N  # noqa: E402
from data_sources.kline import is_trading_session  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(name)s - %(message)s",
)
logger = logging.getLogger("stock-agent")

APP_VERSION = "3.3.3"            # 应用版本（前端页脚 / 打包 exe 属性可见，用于区分新旧版）
APP_BUILD = "2026-11-10"         # 构建日期

app = Flask(__name__, static_folder=str(STATIC_DIR), static_url_path="/static")


# 日期序列化统一：Flask 默认用 http_date() 把 date/datetime 转成 RFC1123
# （如 "Wed, 16 Sep 2026 00:00:00 GMT"），前端展示冗长、且无法与 'YYYY-MM-DD'
# 的字典键对齐。这里统一改成紧凑的 "YYYY-MM-DD" / "YYYY-MM-DD HH:MM:SS"。
try:
    import datetime as _dt
    from flask.json.provider import DefaultJSONProvider

    class _CompactJSONProvider(DefaultJSONProvider):
        @staticmethod
        def default(o):
            if isinstance(o, datetime):
                return o.strftime("%Y-%m-%d %H:%M:%S")
            if isinstance(o, _dt.date):
                return o.strftime("%Y-%m-%d")
            return DefaultJSONProvider.default(o)

    app.json = _CompactJSONProvider(app)
except Exception as _json_err:  # pragma: no cover - Flask < 2.2 无 provider API
    logger.warning("自定义 JSON provider 未启用（日期仍可能是 RFC1123）: %s", _json_err)


# CORS：同源 SPA 不需要跨域。仅在显式配置 CORS_ORIGINS 时才开启白名单跨域，
# 避免 supports_credentials=True + 通配来源导致的 CSRF / 凭证泄露。
_CORS_ORIGINS = [o.strip() for o in os.getenv("CORS_ORIGINS", "").split(",") if o.strip()]
if _CORS_ORIGINS:
    from flask_cors import CORS
    CORS(app, supports_credentials=True, origins=_CORS_ORIGINS)
    logger.info("CORS 已开启，允许来源: %s", _CORS_ORIGINS)

# 响应压缩：行情类接口返回大量 JSON，gzip 后体积通常下降 70%+（移动端收益最明显）
try:
    from flask_compress import Compress
    app.config["COMPRESS_MIN_SIZE"] = 500
    app.config["COMPRESS_ALGORITHM"] = ["br", "gzip", "deflate"]
    # 关键：必须关掉「流式响应压缩」。默认 COMPRESS_STREAMS=True 会把 SSE
    # （generator → response.is_streamed=True）也 gzip 掉，而 gzip 需要攒够一块
    # 才吐数据，逐字输出会被完全缓冲掉。flask-compress 不提供按 endpoint 排除，
    # 只能整体关闭流式压缩；本项目的静态文件压缩走 COMPRESS_MIN_SIZE 的常规路径，
    # 不受影响（见 flask_compress.py:240 streaming_compressed 判定）。
    app.config["COMPRESS_STREAMS"] = False
    Compress(app)
except ImportError:
    logger.info("未安装 flask-compress，跳过响应压缩（pip install flask-compress 可启用）")


# 认证配置（必须在任何请求处理前设置）
from services.auth import (  # noqa: E402
    current_user,
    get_required_secret_key,
    is_public_path,
    login as auth_login,       # noqa: F401  由 routes/auth.py 使用
    logout as auth_logout,     # noqa: F401  由 routes/auth.py 使用
    require_login,             # noqa: F401  供外部按需引用
    require_role,              # noqa: F401  由各域路由使用
)
app.secret_key = get_required_secret_key()

# 安全告警：认证关闭且对外监听时，任何人都能读写全部接口（含清空数据）
if not AUTH_ENABLED and APP_HOST not in ("127.0.0.1", "localhost", "::1"):
    logger.warning("=" * 66)
    logger.warning("⚠  安全警告：AUTH_ENABLED=false，且服务绑定在 %s", APP_HOST)
    logger.warning("   当前所有接口（含监控池、策略统计清空、设置读写）均无需登录即可访问。")
    logger.warning("   若通过公网隧道 / 反向代理暴露，请在 .env 中设置 AUTH_ENABLED=true。")
    logger.warning("=" * 66)

# 安全告警：口令未配置或过于简单
from config import AUTH_PASSWORD, AUTH_USERS_JSON, WEAK_PASSWORDS  # noqa: E402
if AUTH_ENABLED and not AUTH_USERS_JSON:
    if not AUTH_PASSWORD:
        logger.warning("=" * 66)
        logger.warning("⚠  安全警告：AUTH_ENABLED=true 但 AUTH_PASSWORD 为空")
        logger.warning("   所有登录都会被拒绝（空口令不视为合法凭据）。")
        logger.warning("   请在 .env 中设置 AUTH_PASSWORD=<强口令> 后重启。")
        logger.warning("=" * 66)
    elif AUTH_PASSWORD.lower() in WEAK_PASSWORDS:
        logger.warning("=" * 66)
        logger.warning("⚠  安全警告：AUTH_PASSWORD 使用了常见弱口令")
        logger.warning("   公网隧道下极易被暴力破解，建议改为 12 位以上随机串。")
        logger.warning("=" * 66)


@app.before_request
def auth_middleware():
    """开启认证时，所有非公开路由要求登录。"""
    if not is_public_path(request.path):
        user = current_user()
        if not user:
            return jsonify({"success": False, "msg": "未登录", "code": 401}), 401


# 延迟导入（agent 模块依赖 requests 等）
from agent.llm import llm_available  # noqa: E402


# ---------- 静态页与基础接口 ----------

def _sw_build_id() -> str:
    """Service Worker 缓存名用的构建标识（过滤掉可能破坏 JS 字符串的字符）。"""
    import re as _re
    return _re.sub(r"[^A-Za-z0-9._-]", "", APP_VERSION) or "dev"


@app.route("/")
def index():
    """v3 前端（iOS PWA 优先，static/v3/）。

    旧版单页仍保留在 /legacy，用于出问题时的快速回退；
    两套 UI 共用同一批 /api/* 接口，切回旧版不影响数据。
    """
    return send_from_directory(str(STATIC_DIR / "v3"), "index.html")


@app.route("/legacy")
def legacy_index():
    """旧版前端（v2.0.x），保留一个版本周期后删除。"""
    return send_from_directory(app.static_folder, "index.html")


@app.route("/sw.js")
def service_worker():
    """从根路径提供 Service Worker，并注入构建版本。

    放在 /static/ 下时，SW 的默认作用域会被限制为 /static/，无法接管首页
    "/" 的导航请求（离线回退因此失效）。根路径提供 → 作用域天然为 "/"。

    另外把 sw.js 里的 __BUILD_ID__ 占位符替换成 APP_VERSION：SW 的缓存名由
    版本派生，发版时无需手动改 CACHE_NAME（漏改会让用户一直拿旧前端）。
    """
    try:
        text = (Path(app.static_folder) / "sw.js").read_text(encoding="utf-8")
        text = text.replace("__BUILD_ID__", _sw_build_id())
    except OSError:
        return send_from_directory(app.static_folder, "sw.js")
    resp = Response(text, content_type="application/javascript; charset=utf-8")
    resp.headers["Service-Worker-Allowed"] = "/"
    resp.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    return resp


@app.route("/static/manifest.json")
def manifest_json():
    """PWA manifest：同样注入构建版本，保持与 APP_VERSION 单一来源。

    manifest 的 version 字段浏览器不用于缓存判定（真正管缓存的是 sw.js 的
    CACHE_NAME），这里注入只是为了让「版本号」在全项目只有一处可改。
    """
    try:
        text = (Path(app.static_folder) / "manifest.json").read_text(encoding="utf-8")
        text = text.replace("__BUILD_ID__", _sw_build_id())
    except OSError:
        return send_from_directory(app.static_folder, "manifest.json")
    resp = Response(text, content_type="application/manifest+json; charset=utf-8")
    resp.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    return resp


@app.route("/favicon.ico")
def favicon():
    # 浏览器会默认探测 /favicon.ico，指到已有图标，避免 404 噪音
    return send_from_directory(app.static_folder, "icon-192.png", mimetype="image/png")


@app.after_request
def no_cache_page(response):
    """首页与关键静态资源禁用缓存，确保 PWA/浏览器刷新即拿到最新版本。

    前端脚本已按域拆到 /static/app/*.js（见 routes/ 对应的前端模块划分），
    这里一并禁用其 HTTP 缓存：SW 本身是「网络优先」策略，配合 no-store 可避免
    旧 JS 与旧 index.html 混用导致的接口错配。
    """
    p = request.path
    if p in ("/", "/legacy", "/static/index.html", "/static/sw.js", "/static/manifest.json") \
            or p.startswith("/static/app/") or p.startswith("/static/v3/"):
        response.headers["Cache-Control"] = "no-store, max-age=0, must-revalidate"
    return response


@app.route("/api/health")
def health():
    return jsonify({"success": True, "status": "ok"})


@app.route("/api/config")
def api_config():
    """前端所需运行配置（不含任何密钥）。"""
    from config import AUTH_ENABLED
    user = current_user()
    return jsonify({
        "success": True,
        "llm_enabled": llm_available(),
        "trading_session": is_trading_session(),
        "etf_top_n": ETF_TOP_N,
        "version": APP_VERSION,
        "build_time": APP_BUILD,
        "auth_enabled": AUTH_ENABLED,
        "user": user,
    })


# ---------- 业务路由（Blueprint） ----------

from routes import register_blueprints  # noqa: E402

register_blueprints(app)


def _bootstrap_background_services() -> None:
    """启动后台自动扫描调度器。

    必须放在模块导入期而不是 `__main__`：Docker 用 `gunicorn app:app` 启动，
    `__main__` 分支根本不会执行，旧写法导致容器里自动扫描从未生效。
    scheduler 内部有跨进程文件锁 + 进程内单例，多 worker / 调试重载下不会重复扫描。
    """
    try:
        from services.scheduler import start_scheduler
        start_scheduler()
    except Exception as e:
        logger.warning("后台调度器启动失败: %s", e)


_bootstrap_background_services()


if __name__ == "__main__":
    logger.info("股票 AI Agent 网站启动: http://%s:%d", APP_HOST, APP_PORT)
    app.run(host=APP_HOST, port=APP_PORT, debug=APP_DEBUG)
