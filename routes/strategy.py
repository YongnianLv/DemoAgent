# -*- coding: utf-8 -*-
"""策略域路由：B/S 机会榜（全市场每日买卖点扫描）。

与 routes/market.py 的分工：
  market   —— 单只标的的资金流明细（含 B/S 标记）
  strategy —— 跨标的的机会聚合（谁今天出了买点/卖点、和哪些策略共振）
"""
from __future__ import annotations

from flask import Blueprint, jsonify, request

from routes.common import arg_int, logger

bp = Blueprint("strategy", __name__)


@bp.route("/api/bs-board")
def api_bs_board():
    """近 N 日出现 B/S 买卖点的标的榜（含与其他策略的共振标记）。

    查询参数：
      days  回看自然日数，默认 3，最大 7
      limit 返回条数，默认 20
      refresh=1 强制重扫（后台线程，立即返回）
    """
    from services.bs_board import get_board

    days = arg_int("days", 3, 1, 7)
    limit = arg_int("limit", 20, 1, 50)
    force = request.args.get("refresh", "false").lower() in ("1", "true", "yes")

    try:
        return jsonify({"success": True, **get_board(days=days, limit=limit, force=force)})
    except Exception as e:
        logger.exception("B/S 机会榜获取失败")
        return jsonify({"success": False, "msg": f"获取失败: {e}", "rows": [], "total": 0})


@bp.route("/api/opportunities")
def api_opportunities():
    """每日机会榜：B/S + K线做多 + 5分钟放量 + ETF 涨幅榜（资金方向）。

    查询参数：
      days   B/S 回看自然日数，默认 3，最大 7
      limit  每组返回条数，默认 30
      refresh=1 强制重扫（后台线程，立即返回）
    """
    from services.opportunities import get_opportunities

    days = arg_int("days", 3, 1, 7)
    limit = arg_int("limit", 30, 1, 60)
    force = request.args.get("refresh", "false").lower() in ("1", "true", "yes")

    try:
        return jsonify({"success": True, **get_opportunities(days=days, limit=limit, force=force)})
    except Exception as e:
        logger.exception("每日机会榜获取失败")
        return jsonify({"success": False, "msg": f"获取失败: {e}", "items": [], "counts": {}})
