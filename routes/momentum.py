# -*- coding: utf-8 -*-
"""动量轮动域路由 — 策略/信号/回测/数据同步/推送配置。

与 routes/stats.py 的分工：
  stats    —— 单标的共振策略回测（B/S 点位）
  momentum —— 三策略 ETF 轮动（组合信号 + 组合回测）
"""
from __future__ import annotations

from flask import Blueprint, jsonify, request

from routes.common import arg_int, arg_str_or_default, logger
from services.auth import require_role

bp = Blueprint("momentum", __name__)


@bp.route("/api/momentum/strategies")
def api_strategies():
    """三策略元信息（页面初始化用，无需数据即可渲染）。"""
    from services.momentum_engine import STRATEGIES
    from data_sources.momentum import UNIVERSE
    return jsonify({
        "success": True,
        "strategies": list(STRATEGIES.values()),
        "universe": [{"code": a["code"], "name": a["name"],
                      "category": a["category"], "listed": a["listed"]} for a in UNIVERSE],
    })


@bp.route("/api/momentum/status")
def api_status():
    """数据状态：日线行数 / 最新日期 / 钉钉配置（布尔，不回传密钥）。"""
    from services.momentum_db import daily_row_count, last_daily_date
    from services.notify_dingtalk import available
    return jsonify({
        "success": True,
        "daily_rows": daily_row_count(),
        "last_date": last_daily_date(),
        "dingtalk_ready": available(),
    })


@bp.route("/api/momentum/sync", methods=["POST"])
@require_role("admin")
def api_sync():
    """手动同步日线。body: {full: bool}（全量约 2 分钟，默认增量 120 天）。"""
    from services.momentum_service import sync_universe
    body = request.get_json(silent=True) or {}
    full = bool(body.get("full"))
    if not full:
        from services.momentum_db import daily_row_count
        if daily_row_count() <= 0:
            full = True  # 首次自动全量
    try:
        r = sync_universe(full=full)
        failed = [k for k, v in r.items() if not isinstance(v, int) or v < 0]
        return jsonify({"success": True, "full": full, "result": r, "failed": failed})
    except Exception as e:
        logger.exception("momentum 同步失败")
        return jsonify({"success": False, "msg": f"同步失败: {e}"}), 500


@bp.route("/api/momentum/signal/run", methods=["POST"])
@require_role("admin")
def api_signal_run():
    """手动生成信号（与每日定时任务同一逻辑，push=body.push 默认 true）。"""
    from services.momentum_service import run_signals
    body = request.get_json(silent=True) or {}
    push = bool(body.get("push", True))
    try:
        sigs = run_signals(push=push)
        return jsonify({"success": True, "signals": sigs, "count": len(sigs)})
    except Exception as e:
        logger.exception("momentum 信号生成失败")
        return jsonify({"success": False, "msg": f"生成失败: {e}"}), 500


@bp.route("/api/momentum/signals/<sid>")
def api_signals_list(sid: str):
    """历史信号（按信号日倒序）。sid: s1/s2/s3。"""
    if sid not in ("s1", "s2", "s3"):
        return jsonify({"success": False, "msg": "sid 必须为 s1/s2/s3"}), 400
    from services.momentum_db import latest_signals
    limit = arg_int("limit", 30, 1, 200)
    return jsonify({"success": True, "signals": latest_signals(sid, limit)})


@bp.route("/api/momentum/backtest/<sid>")
def api_backtest(sid: str):
    """组合回测。查询参数: start(默认2016-01-01) / end(默认2026-10-31) / fee(默认1.2bp)。"""
    if sid not in ("s1", "s2", "s3"):
        return jsonify({"success": False, "msg": "sid 必须为 s1/s2/s3"}), 400
    start = arg_str_or_default("start", "2016-01-01")
    end = arg_str_or_default("end", "2026-10-31")
    # fee_bp 单位是「基点」(1bp = 0.01% = 0.0001)。
    # 默认 1.2bp = 0.012% = 0.00012，与策略回测口径一致。
    raw_fee = request.args.get("fee_bp", "1.2")
    try:
        fee = max(0.0, min(float(raw_fee), 100.0)) * 0.0001
    except (TypeError, ValueError):
        fee = 0.00012

    from data_sources.momentum import load_panel_from_db
    panel = load_panel_from_db()
    if panel is None:
        return jsonify({"success": False, "msg": "日线数据未同步，请先在页面点「同步历史数据」"}), 503
    from services.momentum_engine import DataPanel
    prices, idx = panel
    P = DataPanel(prices)

    from services.momentum_backtest import perf_stats, run_backtest, yearly_returns
    try:
        res = run_backtest(P, idx, sid, start, end, fee)
    except Exception as e:
        logger.exception("momentum 回测失败 %s", sid)
        return jsonify({"success": False, "msg": f"回测失败: {e}"}), 500

    nav = res["nav"]
    weekly = nav.resample("W-FRI").last().dropna()
    return jsonify({
        "success": True,
        "strategy": sid,
        "stats": perf_stats(nav),
        "yearly": {str(k): v for k, v in yearly_returns(nav).items()},
        "nav": {"dates": [str(d.date()) for d in weekly.index],
                "values": [round(float(v), 6) for v in weekly.values]},
        "trades": res["trades"][-30:],
        "params": {"start": start, "end": end, "fee": fee},
    })


@bp.route("/api/momentum/dingtalk/test", methods=["POST"])
@require_role("admin")
def api_dingtalk_test():
    """钉钉通道自检（发一条测试消息）。"""
    from services.notify_dingtalk import self_test
    ok, msg = self_test()
    return jsonify({"success": ok, "msg": msg})


@bp.route("/api/momentum/daily-push", methods=["POST"])
@require_role("admin")
def api_daily_push():
    """手动触发每日研判/信号汇总钉钉推送（忽略当日去重）。

    body: {"kind": "pre" | "post" | "signals"}，缺省 post。
    用于验证推送链路；正常情况下由调度器自动推送。
    """
    from services import daily_push
    body = request.get_json(silent=True) or {}
    kind = (body.get("kind") or "post").strip()
    if kind not in ("pre", "post", "signals"):
        return jsonify({"success": False, "msg": "kind 只能是 pre / post / signals"}), 400
    if kind == "signals":
        ok, msg = daily_push.push_daily_signals(force=True)
    else:
        ok, msg = daily_push.push_phase_brief(kind, force=True)
    return jsonify({"success": ok, "msg": msg})


@bp.route("/api/momentum/daily-push/status")
def api_daily_push_status():
    """每日推送状态（今天推过哪些、钉钉是否配置）。不回传密钥。"""
    from services import daily_push
    from services.notify_dingtalk import available
    state = daily_push._load_state()
    return jsonify({
        "success": True,
        "enabled": daily_push.DAILY_PUSH_ENABLED,
        "dingtalk_ready": available(),
        "pushed": state,
    })
