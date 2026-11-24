# -*- coding: utf-8 -*-
"""
认证与权限模块 —— 基于 Flask session 的简单登录鉴权。
用户表来源：运行时设置（settings.json）优先，其次 .env 单用户 / AUTH_USERS_JSON；
关闭 AUTH_ENABLED 时所有接口放行。
"""
from __future__ import annotations

import logging
import os
import threading
import time
from collections import deque
from functools import wraps
from typing import Any

from flask import session, request, jsonify

from config import AUTH_ENABLED, AUTH_ROLE, AUTH_SECRET_KEY, AUTH_USERNAME, DATA_DIR
from services.passwords import verify_password
from services.settings import get_users

logger = logging.getLogger(__name__)

# 公开路由前缀（即使开启认证也无需登录）
PUBLIC_PATHS = {
    "/",
    "/api/health",
    "/api/config",
    "/api/auth/login",
    "/api/auth/me",
    "/static/",
    "/favicon.ico",
    "/manifest.json",
    "/sw.js",
}


SECRET_KEY_FILE = DATA_DIR / ".secret_key"


def get_required_secret_key() -> str:
    """返回 Flask secret key。

    优先级：``AUTH_SECRET_KEY`` 环境变量 > ``data/.secret_key`` 中持久化的随机密钥。

    不再回落到硬编码常量 —— 旧实现任何拿到源码的人都能伪造 session。首次启动时
    自动生成 32 字节随机密钥并落盘（权限 600），因此重启后登录态不会失效。
    仅在无法写盘时才退化为进程内随机密钥（重启后需重新登录）。
    """
    if AUTH_SECRET_KEY:
        return AUTH_SECRET_KEY
    try:
        if SECRET_KEY_FILE.exists():
            cached = SECRET_KEY_FILE.read_text(encoding="utf-8").strip()
            if len(cached) >= 32:
                return cached
        generated = os.urandom(32).hex()
        SECRET_KEY_FILE.write_text(generated, encoding="utf-8")
        try:
            os.chmod(SECRET_KEY_FILE, 0o600)
        except OSError:
            pass
        logger.warning(
            "未配置 AUTH_SECRET_KEY，已自动生成随机密钥并持久化到 %s（建议在 .env 中显式配置）",
            SECRET_KEY_FILE,
        )
        return generated
    except Exception as e:  # 只读文件系统等极端情况
        logger.warning("无法持久化 secret key（%s），本次使用进程内随机密钥，重启后需重新登录", e)
        return os.urandom(32).hex()


def is_public_path(path: str) -> bool:
    """判断路径是否属于公开路由。

    注意：`/` 只能精确匹配根路径，不能作为前缀；目录类前缀必须带尾部 `/`
    （如 `/static/`），避免把任意 `/api/...` 误判为公开。
    """
    if path in PUBLIC_PATHS:
        return True
    for p in PUBLIC_PATHS:
        if p != "/" and p.endswith("/") and path.startswith(p):
            return True
    return False


def current_user() -> dict[str, Any]:
    """获取当前登录用户信息；未登录返回 None。"""
    if not AUTH_ENABLED:
        return {"username": AUTH_USERNAME, "role": "admin", "enabled": False}
    user = session.get("user")
    if not user:
        return None
    return {"username": user.get("username"), "role": user.get("role", "viewer"), "enabled": True}


def require_login(view_func):
    """装饰器：开启认证时要求已登录，否则返回 401。"""
    @wraps(view_func)
    def wrapper(*args, **kwargs):
        if not AUTH_ENABLED:
            return view_func(*args, **kwargs)
        path = request.path
        if is_public_path(path):
            return view_func(*args, **kwargs)
        if not current_user():
            return jsonify({"success": False, "msg": "未登录", "code": 401}), 401
        return view_func(*args, **kwargs)
    return wrapper


def require_role(role: str):
    """装饰器工厂：要求指定角色（如 admin）。"""
    def decorator(view_func):
        @wraps(view_func)
        def wrapper(*args, **kwargs):
            if not AUTH_ENABLED:
                return view_func(*args, **kwargs)
            user = current_user()
            if not user:
                return jsonify({"success": False, "msg": "未登录", "code": 401}), 401
            if user.get("role") != role:
                return jsonify({"success": False, "msg": "权限不足", "code": 403}), 403
            return view_func(*args, **kwargs)
        return wrapper
    return decorator


def login(username: str, password: str) -> dict[str, Any] | None:
    """验证用户名密码，成功返回用户信息。

    口令比对支持哈希（pbkdf2/scrypt/argon2）与历史明文两种形式；
    明文口令登录成功后会立即惰性升级为哈希存储。

    安全兜底：若命中用户的密码为空（即 .env 未配置 AUTH_PASSWORD，也没有
    AUTH_USERS_JSON / 运行时用户表），直接拒绝 —— 防止"忘配口令 → 用内置
    默认值登录"。空口令永远不应被视为合法凭据。
    """
    for u in get_users():
        if u.get("username") != username:
            continue
        stored = u.get("password")
        if not stored:
            logger.error(
                "用户 %s 未配置口令（AUTH_PASSWORD 为空）。请设置口令后重启，登录已被拒绝。",
                username,
            )
            return None
        if not verify_password(stored, password):
            return None
        # 惰性升级：把运行时用户表里的明文口令改写为哈希
        try:
            from services.settings import upgrade_user_password
            upgrade_user_password(username, password)
        except Exception as e:
            logger.warning("口令哈希升级失败（不影响本次登录）: %s", e)
        return {"username": u["username"], "role": u.get("role", "viewer")}
    return None


def logout() -> None:
    """清除 session。"""
    session.pop("user", None)


# ---------------- 登录失败限流 ----------------
# 目的：公网隧道（cloudflared）下 /api/auth/login 是唯一的口令入口，
# 无限制的失败尝试可以被用于暴力破解（默认口令 yet 为弱口令）。
# 策略：按「来源 IP + 用户名」滑动窗口统计失败次数，超阈值则短期锁定。
#   - 窗口内失败 >= LOGIN_MAX_FAILS → 锁定 LOGIN_LOCK_SECONDS
#   - 成功登录立即清零该 key 的失败记录
# 纯内存实现：与项目既有的进程内缓存一致（单 worker 部署），不引入新依赖。
LOGIN_WINDOW_SECONDS = 300   # 统计窗口：5 分钟
LOGIN_MAX_FAILS = 8          # 窗口内允许的失败次数
LOGIN_LOCK_SECONDS = 300     # 触发后锁定 5 分钟

_fail_lock = threading.Lock()
_fails: dict[str, deque[float]] = {}
_locked_until: dict[str, float] = {}


def _client_ip() -> str:
    """取客户端 IP（兼容 cloudflared / 反代：优先 X-Forwarded-For 首段）。"""
    fwd = request.headers.get("X-Forwarded-For", "")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.headers.get("CF-Connecting-IP") or (request.remote_addr or "unknown")


def _throttle_key(username: str) -> str:
    return f"{_client_ip()}|{username.lower()}"


def login_locked_for(username: str) -> int:
    """若当前处于锁定期，返回剩余秒数；否则返回 0。"""
    key = _throttle_key(username)
    now = time.time()
    with _fail_lock:
        until = _locked_until.get(key, 0)
        if until > now:
            return int(until - now) + 1
        if until:
            _locked_until.pop(key, None)
    return 0


def record_login_failure(username: str) -> None:
    """记录一次失败；达到阈值则锁定该 (IP, 用户)。"""
    key = _throttle_key(username)
    now = time.time()
    with _fail_lock:
        dq = _fails.setdefault(key, deque())
        dq.append(now)
        while dq and now - dq[0] > LOGIN_WINDOW_SECONDS:
            dq.popleft()
        if len(dq) >= LOGIN_MAX_FAILS:
            _locked_until[key] = now + LOGIN_LOCK_SECONDS
            dq.clear()
            logger.warning("登录失败次数过多，已锁定 %s 秒（key=%s）", LOGIN_LOCK_SECONDS, key)


def record_login_success(username: str) -> None:
    """登录成功：清空该 key 的失败计数与锁定。"""
    key = _throttle_key(username)
    with _fail_lock:
        _fails.pop(key, None)
        _locked_until.pop(key, None)
