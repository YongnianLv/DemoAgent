# -*- coding: utf-8 -*-
"""行情域路由：ETF / 资金流向 / 热门资金 / 新闻 / 大盘概览 / 同花顺数据中心。"""
from __future__ import annotations

from flask import Blueprint, jsonify, request

from config import ETF_TOP_N
from data_sources.etf import merge_etf_data
from data_sources.hot_money import get_hot_money_summary
from data_sources.kline import is_trading_session
from data_sources.news import fetch_all_news
from routes.common import arg_int, logger, safe_float

bp = Blueprint("market", __name__)


@bp.route("/api/fund-flow")
def api_fund_flow():
    """资金流向（主力/超大单/大单/中单/小单）：个股+ETF 通用。
    ----
    数据源：东方财富 push2his（实时）；失败时降级本地 seed（data/fund_flow_seed.json）。
    """
    code = (request.args.get("code") or "").strip()
    if not code:
        return jsonify({"success": False, "msg": "缺少 code 参数"}), 400
    force = request.args.get("force", "false").lower() in ("1", "true", "yes")
    from data_sources.fund_flow import get_fund_flow
    from data_sources.resonance import STRATEGY_VERSION, compute_signal_marks_and_details
    data = get_fund_flow(code, force=force)
    if not data:
        return jsonify({
            "success": False,
            "msg": "暂无该标的资金流向数据（数据源暂不可用，请稍后重试）",
            "code": code,
        }), 404
    # 策略信号标注：{日期: "B"|"S"} + 详情（日K+资金流跑共振策略状态机）
    marks, details = compute_signal_marks_and_details(code)
    data["signals"] = marks
    data["signal_details"] = details
    data["strategy_version"] = STRATEGY_VERSION
    # 降级提示：seed/东财兜底数据可能滞后
    data["degraded"] = data.get("source") in ("seed", "push2_today_fallback")
    return jsonify({"success": True, **data})


@bp.route("/api/fund-flow/search")
def api_fund_flow_search():
    """资金流向标的搜索：支持名称模糊搜索与代码搜索（A 股 + ETF）。
    ----
    q 为空时返回热门 30 个 ETF（供搜索下拉默认展示）。
    数据源：本地内置 ETF 清单 + 东方财富 suggest 搜索建议接口（实时）。
    """
    q = (request.args.get("q") or "").strip()
    limit = arg_int("limit", 10, 1, 50)
    from data_sources.fund_flow import search_fund_flow_symbols, popular_fund_flow_symbols
    if not q:
        data = popular_fund_flow_symbols(top_n=limit)
    else:
        data = search_fund_flow_symbols(q, top_n=limit)
    return jsonify({"success": True, "data": data, "q": q})


@bp.route("/api/etf-data")
def api_etf_data():
    """A 股 ETF 行情（东财资金榜 + 腾讯行情合并）。

    容错约定：取数异常时返回 HTTP 200 + `success: false` + 可读 `msg`，
    而不是让异常冒泡成 500 —— 500 在前端只会表现为笼统的「加载失败」，
    定位不到原因（2026-09-24 的故障正是如此：东财盘前返回 "-" 触发
    TypeError → 500 → 前端只显示「加载失败」）。前端 `loadEtf` 已按
    `success` 分支处理并展示 `msg`。
    """
    limit = arg_int("limit", ETF_TOP_N, 1, 500)
    offset = arg_int("offset", 0, 0)
    sort_field = request.args.get("sort", "")
    sort_asc = request.args.get("asc", "false").lower() == "true"
    search = (request.args.get("search", "") or "").strip().lower()

    try:
        if search:
            # 搜索走内置清单兜底（榜单可能不含目标 ETF）
            from data_sources.etf import get_etf_by_keyword
            data = get_etf_by_keyword(search, top_n=limit)
        else:
            data = merge_etf_data(limit=limit, offset=offset)
    except Exception as e:
        logger.exception("ETF 行情取数失败")
        return jsonify({
            "success": False,
            "msg": f"ETF 行情取数失败：{type(e).__name__}: {e}",
            "total": 0, "offset": offset, "limit": limit,
            "flow_ready": False, "data": [],
        })

    if sort_field and data and sort_field in data[0]:
        data.sort(key=lambda x: safe_float(x.get(sort_field)), reverse=not sort_asc)

    # 资金流是否就绪：盘前东财无当日资金数据，main_net_flow 会全为 0。
    # 前端据此提示「资金流待开盘后更新」，避免用户误以为数据坏了。
    flow_ready = any((x.get("main_net_flow") or 0) for x in data)

    return jsonify({
        "success": True,
        "total": len(data),
        "offset": offset,
        "limit": limit,
        "flow_ready": flow_ready,
        "data": data,
    })


@bp.route("/api/us-etf-data")
def api_us_etf_data():
    """美股 ETF 行情（腾讯行情直连，与 A 股 ETF 独立展示）。

    容错：与 A 股接口一致，异常时返回 200 + success:false + msg，
    避免前端只看到笼统的「加载失败」。
    """
    from config import BUILTIN_US_ETFS
    from data_sources.quotes import fetch_quotes

    sort_field = request.args.get("sort", "")
    sort_asc = request.args.get("asc", "false").lower() == "true"
    search = (request.args.get("search", "") or "").strip().lower()

    try:
        # 拉取全部美股 ETF 行情（us 前缀走腾讯美股接口）
        codes = [f"us{code}" for code, _n, _c in BUILTIN_US_ETFS]
        quotes = fetch_quotes(codes)
    except Exception as e:
        logger.exception("美股 ETF 行情取数失败")
        return jsonify({
            "success": False,
            "msg": f"美股 ETF 行情取数失败：{type(e).__name__}: {e}",
            "total": 0, "data": [],
        })

    name_map = {c.upper(): n for c, n, _t in BUILTIN_US_ETFS}
    cat_map = {c.upper(): t for c, _n, t in BUILTIN_US_ETFS}

    data = []
    for code, _n, _t in BUILTIN_US_ETFS:
        q = quotes.get(f"us{code.lower()}")
        if not q:
            continue
        data.append({
            "code": code,
            "name": q.get("name") or name_map.get(code, code),
            "category": cat_map.get(code, ""),
            "price": q.get("price", 0),
            "change": q.get("change", 0),
            "change_percent": q.get("change_percent", 0),
            "prev_close": q.get("prev_close", 0),
            "open": q.get("open", 0),
            "high": q.get("high", 0),
            "low": q.get("low", 0),
            "volume_hand": q.get("volume_hand", 0),
            "amount_wan": q.get("amount_wan", 0),
            "amplitude": q.get("amplitude", 0),
            "volume_ratio": q.get("volume_ratio", 0),
            "time": q.get("time", ""),
        })

    if search:
        data = [d for d in data if search in d["code"].lower() or search in d["name"].lower()]
    if sort_field and data and sort_field in data[0]:
        data.sort(key=lambda x: safe_float(x.get(sort_field)), reverse=not sort_asc)

    return jsonify({
        "success": True,
        "total": len(data),
        "data": data,
    })


@bp.route("/api/hot-money")
def api_hot_money():
    top = arg_int("top", 10, 1, 20)
    return jsonify({"success": True, **get_hot_money_summary(top_stocks=top, top_etfs=top)})


@bp.route("/api/news")
def api_news():
    limit = arg_int("limit", 20, 1, 40)
    items = fetch_all_news(max_items_per_source=limit)
    return jsonify({"success": True, "total": len(items), "data": items})


@bp.route("/api/market-overview")
def api_market_overview():
    from config import MARKET_INDEXES
    from data_sources.quotes import fetch_quotes
    from data_sources.global_indexes import fetch_global_indexes

    # 两个数据源（腾讯 A股指数 / 新浪+东财 全球指数）彼此无依赖 → 并行。
    # 原实现串行等待，是两个网络往返的耗时之和。
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=2) as pool:
        f_quotes = pool.submit(fetch_quotes, [c for c, _n in MARKET_INDEXES])
        f_global = pool.submit(fetch_global_indexes)
        try:
            quotes = f_quotes.result()
        except Exception as e:
            logger.warning("A股指数行情获取失败: %s", e)
            quotes = {}
        try:
            global_idx = f_global.result()
        except Exception as e:
            logger.warning("全球指数获取失败: %s", e)
            global_idx = []

    data = []
    for c, name in MARKET_INDEXES:
        q = quotes.get(c.lower())
        if not q:
            continue
        q["name"] = q.get("name") or name
        q["market"] = "A股"
        data.append(q)
    data.extend(global_idx)
    return jsonify({"success": True, "data": data})


@bp.route("/api/market/emotion")
def api_market_emotion():
    """市场概览 · 主线情绪复盘数据：大盘KPI/涨跌统计/涨停梯队/板块强弱/资金流向/情绪温度/主线/预警。"""
    from services.market_emotion import get_emotion
    force = request.args.get("refresh", "false").lower() in ("1", "true", "yes")
    try:
        return jsonify({"success": True, **get_emotion(force=force)})
    except Exception as e:
        logger.exception("市场概览复盘失败")
        return jsonify({"success": False, "msg": f"获取失败: {e}"})


@bp.route("/api/datacenter")
def api_datacenter():
    """同花顺数据中心：module=xxx，board=周期(资金流)，field/order=排序。"""
    from data_sources.data_center import MODULES, fetch_all_modules, fetch_module
    module = request.args.get("module", "").strip()
    force = request.args.get("refresh", "false").lower() in ("1", "true", "yes")
    board = request.args.get("board", "").strip()
    field = request.args.get("field", "").strip()
    order = request.args.get("order", "desc").strip()
    if module:
        return jsonify({"success": True, **fetch_module(module, board=board, field=field, order=order, force=force)})
    data = fetch_all_modules()
    return jsonify({"success": True, "modules": list(MODULES.keys()), "data": data})


@bp.route("/api/datacenter/modules")
def api_datacenter_modules():
    """数据中心模块清单（按分组）。"""
    from data_sources.data_center import GROUPS, MODULES, module_groups
    return jsonify({
        "success": True,
        "groups": GROUPS,
        "modules": {k: {"name": v["name"], "group": v["group"]} for k, v in MODULES.items()},
        "module_keys": module_groups(),
    })
