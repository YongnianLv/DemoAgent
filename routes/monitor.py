# -*- coding: utf-8 -*-
"""监控体系路由：监控池 / 信号日志 / 手动扫描。"""
from __future__ import annotations

from flask import Blueprint, jsonify, request

from data_sources.kline import is_trading_session
from routes.common import arg_int, logger  # noqa: F401
from services.auth import current_user, require_role
from services.journal import clear_signals, list_signals
from services.watchlist import build_watchlist, load_watchlist

bp = Blueprint("monitor", __name__)


@bp.route("/api/watchlist")
def api_watchlist():
    refresh = request.args.get("refresh", "false").lower() in ("1", "true", "yes")
    if refresh:
        user = current_user()
        if not user or user.get("role") != "admin":
            return jsonify({"success": False, "msg": "刷新监控池需要管理员权限", "code": 403}), 403
    pool = build_watchlist() if refresh else (load_watchlist() or build_watchlist())
    return jsonify({"success": True, **pool})


@bp.route("/api/watchlist/manual", methods=["POST"])
@require_role("admin")
def api_watchlist_manual_add():
    """手动向监控池添加标的。body: {code, name?}"""
    from services.watchlist import add_manual_stock
    body = request.get_json(silent=True) or {}
    code = (body.get("code") or "").strip()
    name = (body.get("name") or "").strip()
    if not code:
        return jsonify({"success": False, "msg": "缺少代码"}), 400
    pool = add_manual_stock(code, name)
    if not pool:
        return jsonify({"success": False, "msg": "代码格式不正确"}), 400
    return jsonify({"success": True, "msg": "已添加到监控池", **pool})


@bp.route("/api/watchlist/manual", methods=["DELETE"])
@require_role("admin")
def api_watchlist_manual_del():
    """从监控池移除标的。body: {code}"""
    from services.watchlist import remove_manual_stock
    body = request.get_json(silent=True) or {}
    code = (body.get("code") or "").strip()
    if not code:
        return jsonify({"success": False, "msg": "缺少代码"}), 400
    pool = remove_manual_stock(code)
    if not pool:
        return jsonify({"success": False, "msg": "监控池为空或不存在"}), 404
    return jsonify({"success": True, "msg": "已从监控池移除", **pool})


@bp.route("/api/signals")
def api_signals():
    sig_type = request.args.get("type") or None
    date = (request.args.get("date") or "").strip()  # YYYY-MM-DD，留空=全部（默认仅当日）
    limit = arg_int("limit", 50, 1, 200)
    data = list_signals(sig_type, limit)
    if date:
        data = [s for s in data if (s.get("created_at") or "").startswith(date)]
    # 补充名称（从监控池映射，避免额外请求）
    pool = load_watchlist() or {}
    name_map = {s["code"]: s["name"] for s in (pool.get("stocks") or [])}
    for sig in data:
        sig.setdefault("name", name_map.get(sig.get("code", ""), ""))
    return jsonify({
        "success": True,
        "trading_session": is_trading_session(),
        "data": data,
    })


@bp.route("/api/signals/clear", methods=["POST"])
@require_role("admin")
def api_signals_clear():
    count = clear_signals()
    return jsonify({"success": True, "cleared": count})


@bp.route("/api/scan", methods=["POST"])
@require_role("admin")
def api_scan():
    """对监控池统一扫描：盘中 K线做多 + 5分钟放量；收盘后/盘前 日线情绪共振（股票与 ETF 均覆盖）。"""
    from data_sources.kline import scan_all_signals
    from data_sources.resonance import scan_resonance_signals
    from services.journal import add_signal

    pool = load_watchlist() or {}
    stocks = pool.get("stocks") or []
    if not stocks:
        return jsonify({"success": False, "msg": "监控池为空，请先在监控页刷新监控池"})

    codes = [s["code"] for s in stocks]
    name_map = {s["code"]: s["name"] for s in stocks}
    if is_trading_session():
        hits = scan_all_signals(codes)
        msg = None
    else:
        # 非交易时段：K线/放量为盘中信号无意义，只扫“收盘确认”的日线共振信号
        hits = scan_resonance_signals(codes)
        msg = "当前非交易时段：已扫描日线情绪-形态-趋势共振（收盘确认 · 次日开盘买入）；K线/放量信号仅盘中有效"
    for h in hits:
        h["name"] = h.get("name") or name_map.get(h.get("code", ""), "")
    saved = [add_signal(h) for h in hits]
    return jsonify({"success": True, "msg": msg, "hits": saved, "scanned": len(codes)})
