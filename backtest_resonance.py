# -*- coding: utf-8 -*-
"""情绪-形态-趋势共振策略 回测（v2.1：expanding-window + 成本/基准/风险指标）。

相比旧实现的改进：
1. 信号来自 `strategy.resonance.compute_marks`（expanding-window 分位阈值，无前视偏差）。
2. 计入佣金与滑点（ETF 双边，默认万 1 佣金 + 千 1 滑点，可调）。
3. 支持同期基准对比（默认 = 同一标的买入持有），计算超额收益。
4. 用日频资金曲线计算最大回撤 / 年化夏普 / 卡玛，而不是只在平仓点算。
5. 组合聚合：`backtest_portfolio` 把多只标的的等额账户资金曲线加总后给出组合级指标。

资金口径（与旧版一致）：初始 10 万、每个 B 按固定 1 万买入、遇 S 一次性全部平仓。
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime
from typing import Any

from data_sources.fund_flow import get_fund_flow
from data_sources.kline import fetch_klines
from data_sources.resonance import _strategy_params
from strategy.resonance import (
    MA_PERIOD,
    STRATEGY_NAME,
    STRATEGY_VERSION,
    compute_marks,
    dynamic_ratio_threshold,
)

INIT_CAPITAL = 100_000.0      # 初始资金 10 万
POSITION_SIZE = 10_000.0      # 每笔固定 1 万
COMMISSION_RATE = 0.0001      # 佣金（双边，万 1，ETF 常见）
SLIPPAGE_RATE = 0.001         # 滑点（双边，千 1，保守）


# ---------------------------------------------------------------------------
# 纯模拟内核（不碰网络，供 pytest 与线上共用）
# ---------------------------------------------------------------------------

def _next_active(rows: list[dict[str, Any]], j: int) -> int:
    """下一个有成交量的交易日（停牌顺延）。"""
    n = len(rows)
    while j < n and float(rows[j].get("volume") or 0) <= 0:
        j += 1
    return j


def _reason_label(reason: str | None, params: dict[str, Any]) -> str:
    weak_days = int(params.get("weak_days") or 2)
    stop_loss_pct = abs(float(params.get("stop_loss") or 0.05)) * 100
    if reason == "hard_stop_loss":
        return f"硬止损-{stop_loss_pct:.0f}%"
    if reason == "emotion_weak":
        return f"情绪转弱·连续{weak_days}日"
    return reason or "卖出信号"


def simulate(
    rows: list[dict[str, Any]],
    flows_by_date: dict[str, dict[str, Any]],
    params: dict[str, Any],
    capital: float = INIT_CAPITAL,
    position_size: float = POSITION_SIZE,
    commission_rate: float = COMMISSION_RATE,
    slippage_rate: float = SLIPPAGE_RATE,
    start_date: str = "",
    marks: dict[str, str] | None = None,
    details: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """纯回测内核：输入日K（升序）+ 资金流 + 参数，返回交易/曲线/汇总。

    若未传 marks/details，则调用 compute_marks 现算（expanding-window）。
    """
    n = len(rows)
    if n < MA_PERIOD + 1 or not flows_by_date:
        return {"error": "数据不足（日K需≥21根且资金流可对齐）", "trades": [], "summary": {}}

    if marks is None or details is None:
        marks, details = compute_marks(rows, flows_by_date, params)

    dates = sorted(d for d in marks if (not start_date or d >= start_date))
    idx_of = {str(r.get("timestamp") or "")[:10]: i for i, r in enumerate(rows)}

    # 生成「执行日 → 事件」表：信号在 i 日收盘确认，次日开盘执行（T+1 天然满足）
    exec_buys: dict[str, list[dict[str, Any]]] = {}
    exec_sells: dict[str, list[dict[str, Any]]] = {}
    for d in dates:
        i = idx_of.get(d)
        if i is None:
            continue
        mark = marks[d]
        j = _next_active(rows, i + 1)
        if j >= n:
            continue
        exec_date = str(rows[j].get("timestamp") or "")[:10]
        open_px = round(float(rows[j].get("open") or 0), 4)
        if open_px <= 0:
            continue
        if "S" in mark:
            exec_sells.setdefault(exec_date, []).append({"signal_date": d, "open": open_px})
        if "B" in mark:
            exec_buys.setdefault(exec_date, []).append({"signal_date": d, "open": open_px})

    cost_ratio = commission_rate + slippage_rate
    cash = float(capital)
    positions: list[dict[str, Any]] = []
    trades: list[dict[str, Any]] = []
    equity_curve: list[dict[str, Any]] = []

    all_dates = [str(r.get("timestamp") or "")[:10] for r in rows]
    first_active: str | None = None

    for i, r in enumerate(rows):
        date = all_dates[i]
        open_px = float(r.get("open") or 0)
        close_px = float(r.get("close") or 0)

        # 同一执行日先卖后买：既保留旧口径，也避免当天买入又被当天卖出（T+1）
        for ev in exec_sells.get(date, []):
            if positions:
                first_active = first_active or date
                for pos in positions:
                    proceeds = pos["shares"] * ev["open"]
                    cost = proceeds * cost_ratio
                    cash += proceeds - cost
                    gross_ret = (ev["open"] - pos["buy_price"]) / pos["buy_price"]
                    net_ret = (proceeds - cost - pos["cost_basis"]) / pos["cost_basis"]
                    profit = proceeds - cost - pos["cost_basis"]
                    hold_days = max(
                        (datetime.strptime(date, "%Y-%m-%d")
                         - datetime.strptime(pos["buy_date"], "%Y-%m-%d")).days, 0)
                    trades.append({
                        "idx": len(trades) + 1,
                        "buy_signal_date": pos["signal_date"],
                        "buy_date": pos["buy_date"],
                        "buy_price": round(pos["buy_price"], 4),
                        "sell_signal_date": ev["signal_date"],
                        "sell_date": date,
                        "sell_price": round(ev["open"], 4),
                        "return_pct": round(net_ret * 100, 2),
                        "return_pct_gross": round(gross_ret * 100, 2),
                        "profit_amount": round(profit, 2),
                        "commission": round(proceeds * commission_rate, 2),
                        "slippage": round(proceeds * slippage_rate, 2),
                        "reason": _reason_label((details.get(ev["signal_date"]) or {}).get("reason"), params),
                        "hold_days": hold_days,
                        "money": round(cash, 2),
                        "equity": round(cash, 2),
                    })
                positions = []

        for ev in exec_buys.get(date, []):
            if open_px <= 0:
                continue
            first_active = first_active or date
            shares = position_size / open_px
            cost_basis = position_size + position_size * cost_ratio
            cash -= cost_basis
            positions.append({
                "signal_date": ev["signal_date"],
                "buy_date": date,
                "buy_price": open_px,
                "shares": shares,
                "cost_basis": cost_basis,
            })

        equity = cash + sum(p["shares"] * close_px for p in positions)
        equity_curve.append({"date": date, "equity": round(equity, 2)})

    # 未平仓：按最后收盘价估算浮盈（不计入已实现盈亏/胜率）
    open_trade = None
    if positions:
        last_close = round(float(rows[-1].get("close") or 0), 4)
        first = positions[0]
        open_trade = {
            "count": len(positions),
            "buy_signal_date": first["signal_date"],
            "buy_date": first["buy_date"],
            "buy_price": round(first["buy_price"], 4),
            "last_close": last_close,
            "unrealized_pct": round((last_close - first["buy_price"]) / first["buy_price"] * 100, 2)
            if first["buy_price"] else 0.0,
        }

    summary = _summarize(trades, equity_curve, cash, positions, rows, params,
                         capital, position_size, first_active)
    return {
        "code": "",
        "strategy": STRATEGY_NAME,
        "strategy_version": STRATEGY_VERSION,
        "trades": trades,
        "open_trade": open_trade,
        "equity_curve": equity_curve,
        "summary": summary,
    }


def _summarize(
    trades: list[dict[str, Any]],
    equity_curve: list[dict[str, Any]],
    cash: float,
    positions: list[dict[str, Any]],
    rows: list[dict[str, Any]],
    params: dict[str, Any],
    capital: float,
    position_size: float,
    first_active: str | None,
) -> dict[str, Any]:
    """从交易与日频资金曲线计算汇总指标。"""
    summary: dict[str, Any] = {}
    final_equity = float(equity_curve[-1]["equity"]) if equity_curve else float(capital)

    # 基准 = 同一标的区间买入持有（首根 → 末根收盘）
    bench_first = float(rows[0].get("close") or 0)
    bench_last = float(rows[-1].get("close") or 0)
    benchmark_return = (bench_last / bench_first - 1) * 100 if bench_first > 0 else 0.0

    if trades:
        wins = [t for t in trades if t["return_pct"] > 0]
        losses = [t for t in trades if t["return_pct"] <= 0]
        total_profit = round(sum(t["profit_amount"] for t in trades), 2)
        total_cost = round(sum(t["commission"] + t["slippage"] for t in trades), 2)
        total_ret = (final_equity - capital) / capital * 100
        first = trades[0]["buy_date"]
        last = trades[-1]["sell_date"]
        days = max((datetime.strptime(last, "%Y-%m-%d") - datetime.strptime(first, "%Y-%m-%d")).days, 1)
        years = days / 365.0
        annual = (final_equity / capital) ** (1 / years) - 1 if final_equity > 0 else -1.0

        curve = _active_curve(equity_curve, first_active or first)
        sharpe = _annual_sharpe(curve)
        max_dd = _max_drawdown(curve)
        calmar = (annual / abs(max_dd)) if max_dd < 0 else None

        summary = {
            "trades": len(trades),
            "wins": len(wins),
            "losses": len(losses),
            "win_rate": round(len(wins) / len(trades) * 100, 1),
            "total_profit_amount": total_profit,
            "total_return_pct": round(total_ret, 2),
            "annual_return_pct": round(annual * 100, 2),
            "max_drawdown_pct": round(max_dd * 100, 2),
            "sharpe": round(sharpe, 2),
            "calmar": round(calmar, 2) if calmar is not None else None,
            "avg_hold_days": round(sum(t["hold_days"] for t in trades) / len(trades), 1),
            "avg_return_pct": round(sum(t["return_pct"] for t in trades) / len(trades), 2),
            "avg_interval_days": round(days / len(trades), 1),
            "period_days": days,
            "initial_capital": round(capital, 2),
            "position_size": round(position_size, 2),
            "final_capital": round(final_equity, 2),
            "max_win_pct": round(max(t["return_pct"] for t in trades), 2),
            "max_loss_pct": round(min(t["return_pct"] for t in trades), 2),
            "avg_win_pct": round(sum(t["return_pct"] for t in wins) / len(wins), 2) if wins else 0.0,
            "avg_loss_pct": round(sum(t["return_pct"] for t in losses) / len(losses), 2) if losses else 0.0,
            "total_cost": round(total_cost, 2),
            "commission_rate": round(float(params.get("commission_rate") or COMMISSION_RATE), 6),
            "slippage_rate": round(float(params.get("slippage_rate") or SLIPPAGE_RATE), 6),
            "benchmark_return_pct": round(benchmark_return, 2),
            "excess_return_pct": round(total_ret - benchmark_return, 2),
        }
    return summary


def _active_curve(equity_curve: list[dict[str, Any]], start_date: str) -> list[float]:
    return [pt["equity"] for pt in equity_curve if pt["date"] >= start_date]


def _annual_sharpe(equity: list[float]) -> float:
    if len(equity) < 2:
        return 0.0
    rets = [(equity[i] / equity[i - 1] - 1) for i in range(1, len(equity)) if equity[i - 1] > 0]
    if not rets:
        return 0.0
    mean = sum(rets) / len(rets)
    var = sum((r - mean) ** 2 for r in rets) / len(rets)
    std = var ** 0.5
    if std <= 0:
        return 0.0
    return mean / std * (252 ** 0.5)


def _max_drawdown(equity: list[float]) -> float:
    peak = None
    mdd = 0.0
    for v in equity:
        if peak is None or v > peak:
            peak = v
        if peak > 0:
            dd = (v - peak) / peak
            mdd = min(mdd, dd)
    return mdd


# ---------------------------------------------------------------------------
# 线上入口（取数 + 模拟）
# ---------------------------------------------------------------------------

def backtest_code(
    code: str,
    start_date: str = "",
    capital: float = INIT_CAPITAL,
    position_size: float = POSITION_SIZE,
    commission_rate: float = COMMISSION_RATE,
    slippage_rate: float = SLIPPAGE_RATE,
) -> dict[str, Any]:
    """回测单只标的。保持旧调用签名兼容。"""
    code = str(code).strip()
    try:
        rows = fetch_klines(code, scale=240, limit=500)
        flow = get_fund_flow(code)
    except Exception as e:
        return {"code": code, "error": f"取数失败: {e}", "trades": [], "summary": {}}

    history = (flow or {}).get("history") or []
    flows_by_date = {
        str(h.get("date") or "")[:10]: h
        for h in history
        if h.get("main_ratio") is not None and h.get("main_net_yi") is not None
    }
    params = _strategy_params()
    params["commission_rate"] = commission_rate
    params["slippage_rate"] = slippage_rate

    res = simulate(
        rows, flows_by_date, params,
        capital=capital, position_size=position_size,
        commission_rate=commission_rate, slippage_rate=slippage_rate,
        start_date=start_date,
    )
    res["code"] = code
    res["name"] = (flow or {}).get("name") or code
    return res


def load_resonance_warehouse(
    code: str,
    kline_source: str = "sina",
    flow_source: str = "eastmoney",
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """从 DuckDB 仓库读共振所需的日K + 资金流；缺数据时先同步一次。

    返回 (rows 升序日K, flows_by_date)。用于「可复现回测」。
    """
    from services import warehouse

    code = str(code).strip()
    rows = warehouse.get_klines(code, kline_source)
    flows = warehouse.get_fund_flows(code, flow_source)
    if not rows or not flows:
        warehouse.sync_resonance(code, kline_source, flow_source)
        rows = warehouse.get_klines(code, kline_source)
        flows = warehouse.get_fund_flows(code, flow_source)
    flows_by_date = {
        str(f.get("date") or "")[:10]: f for f in flows
        if f.get("main_ratio") is not None and f.get("main_net_yi") is not None
    }
    return rows, flows_by_date


def backtest_code_warehouse(
    code: str,
    start_date: str = "",
    capital: float = INIT_CAPITAL,
    position_size: float = POSITION_SIZE,
    commission_rate: float = COMMISSION_RATE,
    slippage_rate: float = SLIPPAGE_RATE,
) -> dict[str, Any]:
    """可复现回测：从 DuckDB 仓库读历史（不再现抓），其余与 backtest_code 一致。"""
    code = str(code).strip()
    rows, flows_by_date = load_resonance_warehouse(code)
    if not rows or not flows_by_date:
        return {"code": code, "error": "仓库无该标的可用数据（先跑 sync_resonance）",
                "trades": [], "summary": {}}

    params = _strategy_params()
    params["commission_rate"] = commission_rate
    params["slippage_rate"] = slippage_rate
    res = simulate(
        rows, flows_by_date, params,
        capital=capital, position_size=position_size,
        commission_rate=commission_rate, slippage_rate=slippage_rate,
        start_date=start_date,
    )
    res["code"] = code
    res["source"] = "warehouse"
    return res


def sync_resonance_universe(codes: list[str]) -> dict[str, dict[str, int]]:
    """把一批标的的共振数据同步进 DuckDB 仓库（回测前调用一次即可）。"""
    from services import warehouse

    out: dict[str, dict[str, int]] = {}
    for code in codes:
        try:
            out[str(code)] = warehouse.sync_resonance(str(code))
        except Exception as e:
            out[str(code)] = {"kline": 0, "flow": 0, "error": str(e)}
    return out


def backtest_portfolio(
    codes: list[str],
    start_date: str = "",
    capital: float = INIT_CAPITAL,
    position_size: float = POSITION_SIZE,
    commission_rate: float = COMMISSION_RATE,
    slippage_rate: float = SLIPPAGE_RATE,
) -> dict[str, Any]:
    """组合近似：各标的独立回测后，把日频资金曲线等额加总，给组合级指标。

    说明：这是「N 个独立等额账户加总」的组合近似，尚未实现共享资金池的真实
    组合仓位模型；但组合级回撤/夏普/卡玛已能反映多标的同时持仓的分散效果。
    """
    curves: dict[str, float] = {}
    all_trades: list[dict[str, Any]] = []
    results = []
    for code in codes:
        r = backtest_code(code, start_date=start_date, capital=capital,
                          position_size=position_size, commission_rate=commission_rate,
                          slippage_rate=slippage_rate)
        results.append(r)
        if r.get("error"):
            continue
        all_trades.extend(r.get("trades") or [])
        for pt in r.get("equity_curve") or []:
            curves[pt["date"]] = curves.get(pt["date"], 0.0) + pt["equity"]

    dates = sorted(curves)
    equity_curve = [{"date": d, "equity": round(curves[d], 2)} for d in dates]
    total_capital = capital * len(codes)
    curve_equity = [pt["equity"] for pt in equity_curve] if equity_curve else [total_capital]
    final_equity = curve_equity[-1]
    total_ret = (final_equity - total_capital) / total_capital * 100 if total_capital else 0.0
    first = min(dates) if dates else ""
    last = max(dates) if dates else ""
    days = max((datetime.strptime(last, "%Y-%m-%d") - datetime.strptime(first, "%Y-%m-%d")).days, 1)
    annual = (final_equity / total_capital) ** (365 / days) - 1 if final_equity > 0 and total_capital else 0.0
    mdd = _max_drawdown(curve_equity)
    sharpe = _annual_sharpe(curve_equity)
    calmar = (annual / abs(mdd)) if mdd < 0 else None

    wins = [t for t in all_trades if t["return_pct"] > 0]
    return {
        "strategy": STRATEGY_NAME,
        "strategy_version": STRATEGY_VERSION,
        "codes": codes,
        "summary": {
            "trades": len(all_trades),
            "wins": len(wins),
            "win_rate": round(len(wins) / len(all_trades) * 100, 1) if all_trades else 0.0,
            "total_return_pct": round(total_ret, 2),
            "annual_return_pct": round(annual * 100, 2),
            "max_drawdown_pct": round(mdd * 100, 2),
            "sharpe": round(sharpe, 2),
            "calmar": round(calmar, 2) if calmar is not None else None,
            "initial_capital": round(total_capital, 2),
            "final_capital": round(final_equity, 2),
            "total_profit_amount": round(sum(t["profit_amount"] for t in all_trades), 2),
        },
        "equity_curve": equity_curve,
        "trades": all_trades,
        "results": results,
    }


def build_strategy_stats_record(code: str) -> dict[str, Any]:
    """计算并组装一只标的的完整策略统计（含 B/S 点位），供【策略统计】页查看。"""
    from data_sources.resonance import compute_signal_marks_and_details

    marks, details = compute_signal_marks_and_details(code)
    flow = get_fund_flow(code) or {}
    result = backtest_code(code)

    # 展示用「当前最新」的分位阈值（expanding-window 下逐日不同）
    threshold_pct = None
    for d in sorted(details, reverse=True):
        if details[d].get("threshold_pct") is not None:
            threshold_pct = details[d]["threshold_pct"]
            break
    if threshold_pct is None:
        history = (flow or {}).get("history") or []
        threshold_pct = dynamic_ratio_threshold(
            [float(h.get("main_ratio")) for h in history if h.get("main_ratio") is not None],
            percentile=75.0, fallback=5.0,
        )

    points = []
    for d in sorted(marks):
        det = details.get(d) or {}
        points.append({
            "date": d,
            "mark": marks[d],
            "reason": det.get("reason"),
            "close": det.get("close"),
            "entry_ref": det.get("entry_ref"),
            "main_ratio": det.get("main_ratio"),
            "threshold_pct": det.get("threshold_pct"),
        })

    return {
        "code": code,
        "name": (flow.get("name") or code),
        "b_count": sum("B" in m for m in marks.values()),
        "s_count": sum("S" in m for m in marks.values()),
        "threshold_pct": threshold_pct,
        "summary": result.get("summary") or {},
        "trades": result.get("trades") or [],
        "open_trade": result.get("open_trade"),
        "equity_curve": result.get("equity_curve") or [],
        "points": points,
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> int:
    parser = argparse.ArgumentParser(description="情绪-形态-趋势共振策略回测")
    parser.add_argument("--codes", default="", help="标的代码，逗号分隔；默认取监控池")
    parser.add_argument("--start", default="", help="起始日期 YYYY-MM-DD（可选）")
    parser.add_argument("--capital", type=float, default=INIT_CAPITAL, help="初始资金")
    parser.add_argument("--position", type=float, default=POSITION_SIZE, help="每笔固定仓位")
    parser.add_argument("--commission", type=float, default=COMMISSION_RATE, help="佣金率")
    parser.add_argument("--slippage", type=float, default=SLIPPAGE_RATE, help="滑点率")
    args = parser.parse_args()

    codes = [c.strip() for c in args.codes.replace("，", ",").split(",") if c.strip()]
    if not codes:
        from services.watchlist import load_watchlist
        pool = load_watchlist() or {}
        codes = [s["code"] for s in (pool.get("stocks") or [])]
    if not codes:
        print("未找到标的：请用 --codes 指定，或先构建监控池")
        return 1

    print(f"{STRATEGY_NAME} 回测（{STRATEGY_VERSION}）· 初始资金 {args.capital:,.0f} 元 · "
          f"每笔 {args.position:,.0f} 元 · 佣金 {args.commission:.2%} · 滑点 {args.slippage:.2%}")

    if len(codes) > 1:
        port = backtest_portfolio(codes, start_date=args.start, capital=args.capital,
                                  position_size=args.position, commission_rate=args.commission,
                                  slippage_rate=args.slippage)
        s = port["summary"]
        print("\n===== 组合（等额加总） =====")
        print(f"  交易 {s['trades']} 笔 | 胜率 {s['win_rate']}% | 总收益 {s['total_return_pct']:+.2f}% | "
              f"年化 {s['annual_return_pct']:+.2f}% | 最大回撤 {s['max_drawdown_pct']:.2f}% | "
              f"夏普 {s['sharpe']:.2f} | 卡玛 {s['calmar']}")

    for code in codes:
        res = backtest_code(code, start_date=args.start, capital=args.capital,
                            position_size=args.position, commission_rate=args.commission,
                            slippage_rate=args.slippage)
        if res.get("error"):
            print(f"\n[{code}] {res['error']}")
            continue
        s = res.get("summary") or {}
        print(f"\n===== {code}（{res.get('name') or code}，{len(res['trades'])} 笔） =====")
        for t in res["trades"]:
            print(f"  B {t['buy_signal_date']}→{t['buy_date']}@{t['buy_price']}  "
                  f"S {t['sell_signal_date']}→{t['sell_date']}@{t['sell_price']}  "
                  f"净 {t['return_pct']:+.2f}%（毛 {t['return_pct_gross']:+.2f}%）[{t['reason']}]")
        if res.get("open_trade"):
            o = res["open_trade"]
            print(f"  ⚠ 未平仓 {o['count']} 笔：{o['buy_date']}@{o['buy_price']} "
                  f"现价 {o['last_close']}（浮盈 {o['unrealized_pct']:+.2f}%）")
        if s:
            print(f"  胜率 {s['win_rate']}% | 总收益 {s['total_return_pct']:+.2f}% | "
                  f"年化 {s['annual_return_pct']:+.2f}% | 回撤 {s['max_drawdown_pct']:.2f}% | "
                  f"夏普 {s.get('sharpe')} | 卡玛 {s.get('calmar')} | 基准 {s.get('benchmark_return_pct'):+.2f}% | "
                  f"超额 {s.get('excess_return_pct'):+.2f}% | 成本 {s.get('total_cost'):,.2f} 元")
    return 0


if __name__ == "__main__":
    sys.exit(main())
