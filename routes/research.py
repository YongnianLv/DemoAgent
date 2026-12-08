# -*- coding: utf-8 -*-
"""研究闭环路由：数据质量门禁 / 信号归因 / 组合目标 / 过拟合检验。

接口对应重构方案的第一~四步，均只读或幂等：
    GET  /api/quality                数据质量报告（含源健康度）
    GET  /api/attribution/signals    信号归因报告（汇总 + 逐条）
    POST /api/attribution/signals    手动重算归因（admin）
    GET  /api/portfolio/target       按当前信号计算目标持仓（预览）
    POST  /api/portfolio/target      确认目标持仓（admin）
    GET  /api/research/walkforward   Walk-Forward 样本外验证（admin）
    GET  /api/research/sensitivity   参数敏感性热力图（admin）
"""
from __future__ import annotations

from flask import Blueprint, jsonify, request

from routes.common import arg_int, logger  # noqa: F401  logger 供本域使用
from services.auth import require_role

bp = Blueprint("research", __name__)


@bp.route("/api/quality")
def api_quality():
    """数据质量门禁报告：K线缺口/异常值/滞后 + 数据源健康度。

    query: codes=510300,512480 （可选，默认监控池）
    """
    from services import quality
    raw = (request.args.get("codes") or "").strip()
    codes = [c.strip() for c in raw.split(",") if c.strip()] or None
    try:
        report = quality.quality_report(codes)
    except Exception as e:
        logger.warning("质量报告失败: %s", e)
        return jsonify({"success": False, "msg": f"质量报告生成失败: {e}"}), 500
    return jsonify({"success": True, **report})


@bp.route("/api/attribution/signals")
def api_attribution():
    """信号归因报告（读取最近一次计算结果）。"""
    from services import signal_attribution
    report = signal_attribution.get_report()
    return jsonify({"success": True, **report})


@bp.route("/api/attribution/signals", methods=["POST"])
@require_role("admin")
def api_attribution_recompute():
    """手动重算信号归因（幂等；force=1 全量重算）。"""
    from services import signal_attribution
    body = request.get_json(silent=True) or {}
    force = bool(body.get("force"))
    try:
        result = signal_attribution.tick(force=force)
    except Exception as e:
        logger.warning("归因重算失败: %s", e)
        return jsonify({"success": False, "msg": f"归因重算失败: {e}"}), 500
    return jsonify({"success": True, **result})


@bp.route("/api/portfolio/target")
def api_portfolio_target():
    """按当前监控池 + 今日信号计算目标持仓（只读预览，不落盘）。

    query: target_vol=0.15&max_weight=0.4&corr_limit=0.7&top_n=5
    """
    from services import portfolio
    cfg = {}
    for k in ("target_vol", "max_weight", "corr_limit", "drawdown_limit"):
        v = request.args.get(k)
        if v:
            try:
                cfg[k] = float(v)
            except ValueError:
                pass
    n = arg_int("top_n", 0, 1, 20)
    if n:
        cfg["top_n"] = n
    try:
        target = portfolio.compute_target_for_watchlist(cfg)
    except Exception as e:
        logger.warning("组合目标计算失败: %s", e)
        return jsonify({"success": False, "msg": f"组合目标计算失败: {e}"}), 500
    return jsonify({"success": True, "target": target})


@bp.route("/api/portfolio/target", methods=["POST"])
@require_role("admin")
def api_portfolio_confirm():
    """确认目标持仓（写入组合状态文件，作为后续净值跟踪的基准）。"""
    from services import portfolio
    try:
        target = portfolio.compute_target_for_watchlist(None)
        state = portfolio.save_target(target)
    except Exception as e:
        logger.warning("组合目标确认失败: %s", e)
        return jsonify({"success": False, "msg": f"组合目标确认失败: {e}"}), 500
    return jsonify({"success": True, "target": state.get("target"),
                    "updated_at": state.get("history", [{}])[-1].get("updated_at") if state.get("history") else None})


# ---------------------------------------------------------------------------
# 过拟合检验（walk-forward / 参数敏感性）— admin：重计算，非幂等缓存友好
# ---------------------------------------------------------------------------

def _load_wf_data(code: str):
    """取 walk-forward/敏感性所需的日K+资金流（优先 DuckDB 仓库，可复现）。"""
    from backtest_resonance import load_resonance_warehouse
    rows, flows = load_resonance_warehouse(code)
    if not rows:
        # 仓库缺数据时回退实时抓取（首次访问会稍慢，同时写回仓库）
        from data_sources.fund_flow import get_fund_flow
        from data_sources.kline import fetch_klines
        rows = fetch_klines(code, scale=240, limit=500)
        flow = get_fund_flow(code) or {}
        flows = {str(h.get("date") or "")[:10]: h
                 for h in (flow.get("history") or [])
                 if h.get("main_ratio") is not None and h.get("main_net_yi") is not None}
        try:
            from services import warehouse
            warehouse.sync_resonance(code)
        except Exception as e:
            logger.debug("仓库同步失败（不影响本次计算）: %s", e)
    return rows, flows


@bp.route("/api/research/walkforward")
@require_role("admin")
def api_walkforward():
    """Walk-Forward 样本外验证。

    query: code（必填） / train_days（默认480） / test_days（默认120）
    """
    from services import walkforward
    code = (request.args.get("code") or "").strip()
    if not code:
        return jsonify({"success": False, "msg": "缺少 code 参数"}), 400
    train_days = arg_int("train_days", 480, 60, 1500)
    test_days = arg_int("test_days", 120, 20, 500)

    try:
        rows, flows = _load_wf_data(code)
    except Exception as e:
        logger.warning("walk-forward 取数失败 %s: %s", code, e)
        return jsonify({"success": False, "msg": f"取数失败: {e}"}), 502

    key = walkforward._fingerprint(rows, flows, {
        "kind": "wf", "code": code, "train": train_days, "test": test_days,
    })
    cached = walkforward.wf_cache.get(key)
    if cached is not None:
        return jsonify({"success": True, "code": code, "cached": True, **cached})

    try:
        result = walkforward.walk_forward(
            rows, flows,
            train_days=train_days, test_days=test_days,
            min_train=max(120, walkforward.WALKFORWARD_DEFAULTS["min_train"]),
        )
    except Exception as e:
        logger.exception("walk-forward 失败 %s", code)
        return jsonify({"success": False, "msg": f"Walk-Forward 失败: {e}"}), 500
    walkforward.wf_cache.set(key, result)
    return jsonify({"success": True, "code": code, "cached": False, **result})


@bp.route("/api/research/sensitivity")
@require_role("admin")
def api_sensitivity():
    """参数敏感性热力图。

    query: code（必填） / x / y（参数名，默认 momentum_days × percentile）
          / metric（ret / sharpe / mdd）
    """
    from services import walkforward
    code = (request.args.get("code") or "").strip()
    if not code:
        return jsonify({"success": False, "msg": "缺少 code 参数"}), 400
    x_key = (request.args.get("x") or "momentum_days").strip()
    y_key = (request.args.get("y") or "percentile").strip()
    metric = (request.args.get("metric") or "ret").strip()
    if metric not in ("ret", "sharpe", "mdd"):
        metric = "ret"
    if x_key == y_key:
        return jsonify({"success": False, "msg": "x 与 y 参数不能相同"}), 400

    # 每个参数的默认取值轴（围绕策略默认值上下探）
    AXES = {
        "momentum_days": [5, 7, 10, 14, 20],
        "momentum_min_pct": [0.0, 2.0, 3.0, 5.0],
        "percentile": [65.0, 70.0, 75.0, 80.0],
        "weak_days": [1, 2, 3, 5],
    }
    if x_key not in AXES or y_key not in AXES:
        return jsonify({"success": False,
                        "msg": f"参数只支持 {', '.join(AXES)}"}), 400
    x_values, y_values = AXES[x_key], AXES[y_key]

    try:
        rows, flows = _load_wf_data(code)
    except Exception as e:
        logger.warning("敏感性取数失败 %s: %s", code, e)
        return jsonify({"success": False, "msg": f"取数失败: {e}"}), 502

    key = walkforward._fingerprint(rows, flows, {
        "kind": "sens", "code": code, "x": x_key, "y": y_key, "metric": metric,
    })
    cached = walkforward.sens_cache.get(key)
    if cached is not None:
        return jsonify({"success": True, "code": code, "cached": True, **cached})

    try:
        result = walkforward.sensitivity_heatmap(
            rows, flows, x_key, y_key, x_values, y_values, metric=metric)
        b = result.get("best") or {}
        cx = x_values.index(b.get("x")) if b.get("x") in x_values else None
        cy = y_values.index(b.get("y")) if b.get("y") in y_values else None
        if cx is not None and cy is not None:
            result["decay"] = walkforward.neighborhood_decay(result["z"], cx, cy)
    except Exception as e:
        logger.exception("敏感性计算失败 %s", code)
        return jsonify({"success": False, "msg": f"敏感性计算失败: {e}"}), 500
    walkforward.sens_cache.set(key, result)
    return jsonify({"success": True, "code": code, "cached": False, **result})
