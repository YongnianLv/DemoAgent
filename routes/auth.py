# -*- coding: utf-8 -*-
"""认证路由：登录 / 登出 / 当前登录态。"""
from __future__ import annotations

from flask import Blueprint, jsonify, request, session

from config import AUTH_ENABLED
from services.auth import current_user, login as auth_login, logout as auth_logout

bp = Blueprint("auth", __name__)


@bp.route("/api/auth/login", methods=["POST"])
def api_auth_login():
    """用户名密码登录，写入 Flask session（含失败限流，防公网暴力破解）。"""
    body = request.get_json(silent=True) or {}
    username = (body.get("username") or "").strip()
    password = (body.get("password") or "").strip()
    if not username or not password:
        return jsonify({"success": False, "msg": "用户名或密码不能为空"}), 400
    # 限流：窗口内失败过多则直接拒绝，不再校验口令（避免继续消耗哈希算力）
    from services.auth import login_locked_for, record_login_failure, record_login_success
    wait = login_locked_for(username)
    if wait:
        return jsonify({
            "success": False,
            "msg": f"登录失败次数过多，请 {wait} 秒后重试",
            "code": 429,
            "retry_after": wait,
        }), 429
    user = auth_login(username, password)
    if not user:
        record_login_failure(username)
        return jsonify({"success": False, "msg": "用户名或密码错误"}), 401
    record_login_success(username)
    session["user"] = user
    return jsonify({"success": True, "user": user})


@bp.route("/api/auth/logout", methods=["POST"])
def api_auth_logout():
    """登出，清除 session。"""
    auth_logout()
    return jsonify({"success": True})


@bp.route("/api/auth/me")
def api_auth_me():
    """获取当前登录状态。未开启认证（AUTH_ENABLED=false）时恒为未登录。

    旧实现直接返回 current_user()；认证关闭时它会回一个「伪管理员」，
    于是这里会谎报 logged_in=true。前端不依赖该接口做登录判断（用的是
    /api/config 的 auth_enabled），但返回值应当名副其实。
    """
    if not AUTH_ENABLED:
        return jsonify({"success": True, "logged_in": False, "user": None, "auth_enabled": False})
    user = current_user()
    if not user:
        return jsonify({"success": True, "logged_in": False, "user": None})
    return jsonify({"success": True, "logged_in": True, "user": user})
