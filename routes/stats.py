# -*- coding: utf-8 -*-
"""回测与策略统计路由。"""
from __future__ import annotations

import threading
from datetime import datetime

from flask import Blueprint, jsonify, request

from routes.common import logger
from services.auth import require_role

bp = Blueprint("stats", __name__)


@bp.route("/api/backtest")
def api_backtest():
    """策略回测：code 必填，start 可选（YYYY-MM-DD）。返回交易明细、汇总与资金曲线。"""
    from backtest_resonance import backtest_code
    code = (request.args.get("code") or "").strip()
    start = (request.args.get("start") or "").strip()
    if not code:
        return jsonify({"success": False, "msg": "缺少 code 参数"}), 400
    try:
        res = backtest_code(code, start_date=start)
    except Exception as e:
        logger.exception("回测失败 %s", code)
        return jsonify({"success": False, "msg": f"回测失败: {e}"}), 500
    equity = [{"x": t.get("sell_date"), "y": t.get("money")} for t in res.get("trades", [])]
    res["equity"] = equity
    return jsonify({"success": True, **res})


@bp.route("/api/strategy-stats", methods=["POST"])
@require_role("admin")
def api_strategy_stats_save():
    """计算并保存某只 ETF/股票的策略统计（每次搜索自动调用，供【策略统计】页查看/纠错）。"""
    body = request.get_json(silent=True) or {}
    code = (body.get("code") or "").strip()
    if not code:
        return jsonify({"success": False, "msg": "缺少 code 参数"}), 400
    try:
        from backtest_resonance import build_strategy_stats_record
        from services.stats import save_strategy_stats
        record = build_strategy_stats_record(code)
        saved = save_strategy_stats(record)
        return jsonify({"success": True, "msg": "已保存到策略统计", "record": saved})
    except Exception as e:
        logger.exception("策略统计计算失败 %s", code)
        return jsonify({"success": False, "msg": f"策略统计计算失败: {e}"}), 500


@bp.route("/api/strategy-stats")
def api_strategy_stats_list():
    """列出全部已保存的策略统计（列表字段，含摘要）。"""
    from services.stats import list_strategy_stats
    items = list_strategy_stats()
    for it in items:
        s = it.get("summary") or {}
        it["win_rate"] = s.get("win_rate")
        it["total_return_pct"] = s.get("total_return_pct")
        it["total_profit_amount"] = s.get("total_profit_amount")
        it["annual_return_pct"] = s.get("annual_return_pct")
        it["max_drawdown_pct"] = s.get("max_drawdown_pct")
        it["final_capital"] = s.get("final_capital")
        it["trade_count"] = len(it.get("trades") or [])
    return jsonify({"success": True, "data": items})


@bp.route("/api/strategy-stats/<code>")
def api_strategy_stats_get(code: str):
    """读取单只标的的完整策略统计（含逐笔与点位）。"""
    from services.stats import get_strategy_stats
    rec = get_strategy_stats(code)
    if not rec:
        return jsonify({"success": False, "msg": "未找到该标的的策略统计"}), 404
    return jsonify({"success": True, "record": rec})


@bp.route("/api/strategy-stats/<code>", methods=["DELETE"])
@require_role("admin")
def api_strategy_stats_delete(code: str):
    """删除单条策略统计。"""
    from services.stats import delete_strategy_stats
    delete_strategy_stats(code)
    return jsonify({"success": True, "msg": "已删除"})


@bp.route("/api/strategy-stats/clear", methods=["POST"])
@require_role("admin")
def api_strategy_stats_clear():
    """清空全部策略统计。"""
    from services.stats import clear_strategy_stats
    n = clear_strategy_stats()
    return jsonify({"success": True, "msg": f"已清空 {n} 条策略统计"})


_leaderboard_lock = threading.Lock()
_leaderboard_computing = False


@bp.route("/api/strategy-stats/leaderboard")
def api_strategy_stats_leaderboard():
    """首页策略统计天梯：取 ETF 主力净流入榜前 50，后台计算其策略统计，按胜率倒序返回。"""
    import threading
    from concurrent.futures import ThreadPoolExecutor, as_completed

    from data_sources.etf import top_flow_etfs
    from services.stats import list_strategy_stats, save_strategy_stats

    global _leaderboard_computing
    etfs = top_flow_etfs(50)
    saved = {r["code"]: r for r in list_strategy_stats()}
    today = datetime.now().strftime("%Y-%m-%d")
    missing = [
        e for e in etfs
        if e["code"] not in saved or str(saved[e["code"]].get("updated_at") or "")[:10] != today
    ]

    if missing and not _leaderboard_computing:
        with _leaderboard_lock:
            if missing and not _leaderboard_computing:
                _leaderboard_computing = True

                def _bg_compute(codes: list[str]) -> None:
                    global _leaderboard_computing
                    try:
                        from backtest_resonance import build_strategy_stats_record
                        with ThreadPoolExecutor(max_workers=5) as pool:
                            futs = {pool.submit(build_strategy_stats_record, c): c for c in codes}
                            for fut in as_completed(futs):
                                try:
                                    rec = fut.result()
                                    if rec:
                                        save_strategy_stats(rec)
                                except Exception:
                                    pass
                    finally:
                        _leaderboard_computing = False

                threading.Thread(target=_bg_compute, args=([e["code"] for e in missing],), daemon=True).start()

    rows = []
    for e in etfs:
        rec = saved.get(e["code"])
        if not rec:
            continue
        s = rec.get("summary") or {}
        rows.append({
            "code": e["code"],
            "name": rec.get("name") or e["name"],
            "main_net_yi": e.get("main_net_yi"),
            "win_rate": s.get("win_rate"),
            "total_return_pct": s.get("total_return_pct"),
            "total_profit_amount": s.get("total_profit_amount"),
            "trades": s.get("trades"),
            "annual_return_pct": s.get("annual_return_pct"),
            "max_drawdown_pct": s.get("max_drawdown_pct"),
            "final_capital": s.get("final_capital"),
            "updated_at": rec.get("updated_at"),
        })
    rows.sort(
        key=lambda x: (x.get("total_return_pct") if x.get("total_return_pct") is not None else -999),
        reverse=True,
    )
    return jsonify({
        "success": True,
        "total": len(etfs),
        "computed": len(rows),
        "computing": bool(missing),
        "data": rows,
    })
