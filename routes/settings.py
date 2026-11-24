# -*- coding: utf-8 -*-
"""设置中心路由：LLM 配置、用户与权限、监控策略、运行日志。"""
from __future__ import annotations

from flask import Blueprint, jsonify, request

from routes.common import arg_int
from services.auth import current_user, require_role

bp = Blueprint("settings", __name__)


@bp.route("/api/settings")
@require_role("admin")
def api_settings():
    """读取设置：LLM 配置状态（不回显密钥）+ 用户列表（不回显密码）+ 监控策略。"""
    from config import AUTH_ENABLED
    from services.settings import get_llm, get_monitor, get_review_prompts, get_users
    llm_cfg = get_llm()
    return jsonify({
        "success": True,
        "auth_enabled": AUTH_ENABLED,
        "user": current_user(),
        "llm": {
            "has_api_key": bool(llm_cfg.get("api_key")),
            "base_url": llm_cfg.get("base_url"),
            "model": llm_cfg.get("model"),
            "timeout": llm_cfg.get("timeout"),
            "temperature": llm_cfg.get("temperature"),
            "max_tokens": llm_cfg.get("max_tokens"),
        },
        "monitor": get_monitor(),
        "review_prompts": get_review_prompts(),
        "users": [{"username": u["username"], "role": u["role"]} for u in get_users()],
    })


@bp.route("/api/settings/review", methods=["POST"])
@require_role("admin")
def api_settings_review():
    """保存每日行情总结自定义提示词（留空=恢复内置模板）。"""
    from services.settings import update_review_prompts
    body = request.get_json(silent=True) or {}
    prompts = update_review_prompts(
        system_prompt=str(body.get("system_prompt") or ""),
        user_prompt=str(body.get("user_prompt") or ""),
    )
    return jsonify({"success": True, "msg": "行情总结提示词已保存", "review_prompts": prompts})


@bp.route("/api/settings/llm", methods=["POST"])
@require_role("admin")
def api_settings_llm():
    """更新 LLM 配置。api_key 传空/省略表示不修改。"""
    from services.settings import update_llm
    body = request.get_json(silent=True) or {}
    patch = {k: body.get(k) for k in ("api_key", "base_url", "model", "timeout", "temperature", "max_tokens")}
    # 数值参数转换
    for k in ("timeout", "max_tokens"):
        if patch.get(k) not in (None, ""):
            try:
                patch[k] = int(patch[k])
            except (TypeError, ValueError):
                return jsonify({"success": False, "msg": f"{k} 必须是整数"}), 400
    for k in ("temperature",):
        if patch.get(k) not in (None, ""):
            try:
                patch[k] = float(patch[k])
            except (TypeError, ValueError):
                return jsonify({"success": False, "msg": "temperature 必须是数字"}), 400
    cfg = update_llm(patch)
    return jsonify({
        "success": True,
        "msg": "LLM 配置已保存，即时生效",
        "llm": {
            "has_api_key": bool(cfg.get("api_key")),
            "base_url": cfg.get("base_url"),
            "model": cfg.get("model"),
            "timeout": cfg.get("timeout"),
            "temperature": cfg.get("temperature"),
            "max_tokens": cfg.get("max_tokens"),
        },
    })


@bp.route("/api/settings/llm/test", methods=["POST"])
@require_role("admin")
def api_settings_llm_test():
    """测试 LLM 连接：发送一条极短消息。"""
    from agent.llm import chat as llm_chat
    try:
        reply = llm_chat(
            [{"role": "user", "content": "回复「连接成功」四个字"}],
            max_tokens=20, timeout=20,
        )
    except Exception as e:
        return jsonify({"success": False, "msg": f"请求异常: {e}"})
    if reply is None:
        return jsonify({"success": False, "msg": "连接失败（无 Key 或请求未成功，请查看服务日志）"})
    return jsonify({"success": True, "msg": "连接成功", "reply": reply[:100]})


@bp.route("/api/settings/users")
@require_role("admin")
def api_settings_users():
    """用户列表（不含密码）。"""
    from services.settings import get_users
    return jsonify({
        "success": True,
        "users": [{"username": u["username"], "role": u["role"]} for u in get_users()],
    })


@bp.route("/api/settings/users", methods=["POST"])
@require_role("admin")
def api_settings_users_add():
    """新增或更新用户。body: {username, password?, role?}"""
    from services.settings import get_users, update_users
    body = request.get_json(silent=True) or {}
    username = (body.get("username") or "").strip()
    password = (body.get("password") or "").strip()
    role = (body.get("role") or "viewer").strip()
    if not username:
        return jsonify({"success": False, "msg": "用户名不能为空"}), 400
    if role not in ("admin", "viewer"):
        return jsonify({"success": False, "msg": "角色只能是 admin 或 viewer"}), 400

    users = get_users()
    existed = next((u for u in users if u["username"] == username), None)
    if existed:
        # 更新：密码留空则保留原密码
        existed["role"] = role
        if password:
            existed["password"] = password
    else:
        if not password:
            return jsonify({"success": False, "msg": "新用户必须设置密码"}), 400
        users.append({"username": username, "password": password, "role": role})
    update_users(users)
    return jsonify({
        "success": True,
        "msg": "用户已保存",
        "users": [{"username": u["username"], "role": u["role"]} for u in get_users()],
    })


@bp.route("/api/settings/users/<username>", methods=["DELETE"])
@require_role("admin")
def api_settings_users_del(username):
    """删除用户（不能删除自己，不能删除最后一个 admin）。"""
    from services.settings import get_users, update_users
    me = current_user()
    if me and me.get("username") == username:
        return jsonify({"success": False, "msg": "不能删除当前登录账号"}), 400
    users = get_users()
    target = next((u for u in users if u["username"] == username), None)
    if not target:
        return jsonify({"success": False, "msg": "用户不存在"}), 404
    admins = [u for u in users if u["role"] == "admin"]
    if target["role"] == "admin" and len(admins) <= 1:
        return jsonify({"success": False, "msg": "至少保留一个 admin 账号"}), 400
    update_users([u for u in users if u["username"] != username])
    return jsonify({
        "success": True,
        "msg": "用户已删除",
        "users": [{"username": u["username"], "role": u["role"]} for u in get_users()],
    })


@bp.route("/api/settings/monitor", methods=["POST"])
@require_role("admin")
def api_settings_monitor():
    """更新监控策略配置（问财语句/TopN/监控池上限/MA周期/放量倍数/自动扫描）。"""
    from services.settings import update_monitor
    body = request.get_json(silent=True) or {}
    patch = {k: body.get(k) for k in (
        "wencai_question", "wencai_question_loose", "wencai_top_n", "watchlist_max",
        "kline_ma_period", "volume_min_multiple", "auto_scan_enabled",
        "kline_scan_interval", "volume_scan_interval",
        "resonance_p75", "resonance_min_ratio", "resonance_breakout_mode",
        "resonance_momentum_days", "resonance_momentum_min",
        "resonance_volume_enabled", "resonance_volume_multiple",
        "resonance_ma20_enabled", "resonance_ma20_mode",
        "resonance_weak_days", "resonance_stop_loss",
        "resonance_weak_use_p75", "resonance_weak_pct",
    )}
    # 数值参数转换与范围校验
    for k, (lo, hi) in {
        "wencai_top_n": (1, 50), "watchlist_max": (5, 200),
        "kline_ma_period": (5, 250),
        "kline_scan_interval": (5, 240), "volume_scan_interval": (1, 60),
        "resonance_p75": (5, 99),
        "resonance_momentum_days": (2, 30),
        "resonance_weak_days": (1, 10),
        "resonance_stop_loss": (1, 20),
    }.items():
        if patch.get(k) not in (None, ""):
            try:
                patch[k] = int(patch[k])
            except (TypeError, ValueError):
                return jsonify({"success": False, "msg": f"{k} 必须是整数"}), 400
            if not (lo <= patch[k] <= hi):
                return jsonify({"success": False, "msg": f"{k} 需在 {lo}-{hi} 之间"}), 400
    # 浮点数参数（放量倍数 / 保底阈值 / 动量下限 / 共振放量倍数 / 固定转弱阈值）
    for k, (lo, hi) in {
        "volume_min_multiple": (1.0, 20.0),
        "resonance_min_ratio": (0.0, 50.0),
        "resonance_momentum_min": (0.0, 30.0),
        "resonance_volume_multiple": (0.1, 5.0),
        "resonance_weak_pct": (0.0, 30.0),
    }.items():
        if patch.get(k) not in (None, ""):
            try:
                patch[k] = float(patch[k])
            except (TypeError, ValueError):
                return jsonify({"success": False, "msg": f"{k} 必须是数字"}), 400
            if not (lo <= patch[k] <= hi):
                return jsonify({"success": False, "msg": f"{k} 需在 {lo}-{hi} 之间"}), 400
    # 模式类参数
    if patch.get("resonance_breakout_mode") not in (None, "") and \
            patch["resonance_breakout_mode"] not in ("high", "both"):
        return jsonify({"success": False, "msg": "resonance_breakout_mode 仅支持 high/both"}), 400
    if patch.get("resonance_ma20_mode") not in (None, "") and \
            patch["resonance_ma20_mode"] not in ("rising", "above"):
        return jsonify({"success": False, "msg": "resonance_ma20_mode 仅支持 rising/above"}), 400
    # 开关类参数统一转布尔
    for k in ("auto_scan_enabled", "resonance_volume_enabled", "resonance_ma20_enabled",
              "resonance_weak_use_p75"):
        if patch.get(k) not in (None, ""):
            patch[k] = str(patch[k]).lower() in ("1", "true", "yes", "on")
    mon = update_monitor(patch)
    # 策略参数变更后清空 B/S 标记缓存，下次请求按新参数重算
    from data_sources.resonance import _marks_cache
    _marks_cache.clear()
    return jsonify({"success": True, "msg": "监控策略已保存，即时生效", "monitor": mon})


@bp.route("/api/logs")
@require_role("admin")
def api_logs():
    """读取最近运行日志（供设置页查看，便于排查数据源/策略问题）。"""
    from config import DATA_DIR
    from collections import deque
    lines = arg_int("lines", 80, 1, 500)
    log_file = DATA_DIR / "logs" / "app.log"
    text = ""
    if log_file.exists():
        try:
            # 流式只保留尾部 N 行，避免把整个日志读进内存
            with log_file.open("r", encoding="utf-8", errors="ignore") as f:
                text = "".join(deque(f, maxlen=lines)).strip()
        except Exception as e:
            text = f"读取日志失败: {e}"
    tail = text or "（暂无日志）"
    return jsonify({"success": True, "lines": lines, "log": tail})
