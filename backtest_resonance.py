# -*- coding: utf-8 -*-
"""
情绪-形态-趋势共振策略 回测脚本。

资金口径（用户要求）：
- 初始资金 10 万元；
- 每个 B 信号按固定 1 万元买入（次日开盘价，停牌顺延）；
- 遇到 S 信号时**一次性全部卖出**所有未平仓持仓（次日开盘价），不再一次只卖 1 万；
  若前面没有未平仓 B，则该 S 忽略不计；
- 每笔盈亏 = 1万 × (卖出价-买入价)/买入价；期末资金 = 10万 + 累计盈亏；
- 总收益率 = 累计盈亏 / 初始资金；年化按期末/期初在区间内的复利口径折算；
- 未平仓持仓按最后收盘价展示浮盈（不计入胜率/已实现盈亏）。

信号来源：与“资金流向-每日资金流向明细”页展示的 B/S 完全一致
（compute_signal_marks_and_details，买入条件/卖出条件均可在设置页配置）。

用法：
    python backtest_resonance.py                          # 回测监控池全部标的
    python backtest_resonance.py --codes 600519,159516    # 指定标的（逗号分隔）
    python backtest_resonance.py --start 2025-01-01       # 限定起始日期
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime

from data_sources.fund_flow import get_fund_flow
from data_sources.kline import fetch_klines
from data_sources.resonance import (
    MA_PERIOD,
    STRATEGY_NAME,
    STRATEGY_VERSION,
    _strategy_params,
    compute_signal_marks_and_details,
    dynamic_ratio_threshold,
)

INIT_CAPITAL = 100_000.0      # 初始资金 10 万
POSITION_SIZE = 10_000.0      # 每笔固定 1 万


def load_daily(code: str) -> tuple[list[dict], dict[str, dict], float, float, dict]:
    """拉取日K（升序）、资金流（按日期索引）与策略参数。"""
    rows = fetch_klines(code, scale=240, limit=500)
    flow = get_fund_flow(code)
    history = (flow or {}).get("history") or []
    params = _strategy_params()
    flows_by_date = {
        str(h.get("date") or "")[:10]: h
        for h in history
        if h.get("main_ratio") is not None and h.get("main_net_yi") is not None
    }
    threshold_pct = dynamic_ratio_threshold(
        [float(h.get("main_ratio")) for h in history if h.get("main_ratio") is not None],
        percentile=params["percentile"],
        fallback=params["min_ratio_pct"],
    )
    return rows, flows_by_date, threshold_pct / 100.0, threshold_pct, params


def _reason_label(reason: str | None, params: dict) -> str:
    weak_days = int(params.get("weak_days") or 2)
    stop_loss_pct = abs(float(params.get("stop_loss") or 0.05)) * 100
    if reason == "hard_stop_loss":
        return f"硬止损-{stop_loss_pct:.0f}%"
    if reason == "emotion_weak":
        return f"情绪转弱·连续{weak_days}日"
    return reason or "卖出信号"


def backtest_code(
    code: str,
    start_date: str = "",
    capital: float = INIT_CAPITAL,
    position_size: float = POSITION_SIZE,
) -> dict:
    """回测单只标的：B 买 1 万、遇 S 一次性全部卖出（无未平仓 B 的 S 忽略），返回交易明细与汇总指标。"""
    rows, flows_by_date, min_ratio, threshold_pct, params = load_daily(code)
    n = len(rows)
    if n < MA_PERIOD + 1 or not flows_by_date:
        return {"code": code, "error": "数据不足（日K需≥21根且资金流可对齐）", "trades": [], "summary": {}}

    # 与页面完全一致的 B/S 标记
    marks, details = compute_signal_marks_and_details(code)
    dates = sorted(d for d in marks if (not start_date or d >= start_date))
    idx_of = {str(r.get("timestamp") or "")[:10]: i for i, r in enumerate(rows)}

    def next_active(j: int) -> int:
        """下一个有成交量的交易日（停牌顺延）。"""
        while j < n and float(rows[j].get("volume") or 0) <= 0:
            j += 1
        return j

    equity = capital
    peak = capital
    max_dd = 0.0
    trades: list[dict] = []
    open_positions: list[dict] = []   # 未平仓的 B（每个 1 万）

    for d in dates:
        i = idx_of.get(d)
        if i is None:
            continue
        mark = marks[d]
        j = next_active(i + 1)
        exec_date = str(rows[j].get("timestamp") or "")[:10] if j < n else ""
        exec_price = round(float(rows[j].get("open") or 0), 3) if j < n else 0.0

        # 先处理卖出：S 一次性全部卖出所有未平仓；没有未平仓 B 则忽略
        if "S" in mark:
            if open_positions and exec_price and exec_date:
                det = details.get(d) or {}
                reason = _reason_label(det.get("reason"), params)
                for b in open_positions:
                    ret = (exec_price - b["price"]) / b["price"]
                    profit = position_size * ret
                    equity += profit
                    peak = max(peak, equity)
                    if peak > 0:
                        max_dd = max(max_dd, (peak - equity) / peak)
                    hold_days = max((datetime.strptime(exec_date, "%Y-%m-%d")
                                     - datetime.strptime(b["buy_date"], "%Y-%m-%d")).days, 0)
                    trades.append({
                        "idx": len(trades) + 1,
                        "buy_signal_date": b["signal_date"],
                        "buy_date": b["buy_date"],
                        "buy_price": b["price"],
                        "sell_signal_date": d,
                        "sell_date": exec_date,
                        "sell_price": exec_price,
                        "return_pct": round(ret * 100, 2),
                        "profit_amount": round(profit, 2),
                        "reason": reason,
                        "hold_days": hold_days,
                        "equity": round(equity, 2),
                    })
                open_positions = []   # 全部平仓

        # 再处理买入：B 开一笔 1 万新仓
        if "B" in mark:
            if exec_price and exec_date:
                open_positions.append({
                    "signal_date": d,
                    "buy_date": exec_date,
                    "price": exec_price,
                })

    # 未平仓：按最后收盘价估算浮盈（不计入已实现盈亏/胜率）
    open_trade = None
    if open_positions:
        last_close = round(float(rows[-1].get("close") or 0), 3)
        first = open_positions[0]
        open_trade = {
            "count": len(open_positions),
            "buy_signal_date": first["signal_date"],
            "buy_date": first["buy_date"],
            "buy_price": first["price"],
            "last_close": last_close,
            "unrealized_pct": round((last_close - first["price"]) / first["price"] * 100, 2)
            if first["price"] else 0.0,
        }

    # ---------- 汇总 ----------
    summary: dict = {}
    if trades:
        wins = [t for t in trades if t["return_pct"] > 0]
        losses = [t for t in trades if t["return_pct"] <= 0]
        total_profit = round(sum(t["profit_amount"] for t in trades), 2)
        final_capital = round(capital + total_profit, 2)
        total_ret = total_profit / capital * 100
        first = trades[0]["buy_date"]
        last = trades[-1]["sell_date"]
        days = max((datetime.strptime(last, "%Y-%m-%d") - datetime.strptime(first, "%Y-%m-%d")).days, 1)
        years = days / 365.0
        annual = (final_capital / capital) ** (1 / years) - 1 if final_capital > 0 else -1

        summary = {
            "trades": len(trades),
            "wins": len(wins),
            "losses": len(losses),
            "win_rate": round(len(wins) / len(trades) * 100, 1),
            "total_profit_amount": total_profit,
            "total_return_pct": round(total_ret, 2),
            "annual_return_pct": round(annual * 100, 2),
            "max_drawdown_pct": round(max_dd * 100, 2),
            "avg_hold_days": round(sum(t["hold_days"] for t in trades) / len(trades), 1),
            "avg_return_pct": round(sum(t["return_pct"] for t in trades) / len(trades), 2),
            "avg_interval_days": round(days / len(trades), 1),
            "period_days": days,
            "initial_capital": round(capital, 2),
            "position_size": round(position_size, 2),
            "final_capital": final_capital,
            "max_win_pct": round(max(t["return_pct"] for t in trades), 2),
            "max_loss_pct": round(min(t["return_pct"] for t in trades), 2),
            "avg_win_pct": round(sum(t["return_pct"] for t in wins) / len(wins), 2) if wins else 0.0,
            "avg_loss_pct": round(sum(t["return_pct"] for t in losses) / len(losses), 2) if losses else 0.0,
        }

    return {
        "code": code,
        "strategy": STRATEGY_NAME,
        "strategy_version": STRATEGY_VERSION,
        "trades": trades,
        "open_trade": open_trade,
        "summary": summary,
    }


def build_strategy_stats_record(code: str) -> dict:
    """计算并组装一只标的的完整策略统计（含页面 B/S 点位，供【策略统计】页查看/纠错）。"""
    from data_sources.fund_flow import get_fund_flow
    from data_sources.resonance import compute_signal_marks_and_details

    marks, details = compute_signal_marks_and_details(code)
    flow = get_fund_flow(code) or {}
    result = backtest_code(code)
    threshold_pct = None
    try:
        _rows, _flows, _min_ratio, threshold_pct, _params = load_daily(code)
    except Exception:
        pass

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
        "points": points,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="情绪-形态-趋势共振策略回测")
    parser.add_argument("--codes", default="", help="标的代码，逗号分隔；默认取监控池")
    parser.add_argument("--start", default="", help="起始日期 YYYY-MM-DD（可选）")
    parser.add_argument("--capital", type=float, default=INIT_CAPITAL, help="初始资金（默认 100000）")
    parser.add_argument("--position", type=float, default=POSITION_SIZE, help="每笔固定仓位（默认 10000）")
    args = parser.parse_args()

    codes = [c.strip() for c in args.codes.replace("，", ",").split(",") if c.strip()]
    if not codes:
        from services.watchlist import load_watchlist
        pool = load_watchlist() or {}
        codes = [s["code"] for s in (pool.get("stocks") or [])]
    if not codes:
        print("未找到标的：请用 --codes 指定，或先构建监控池")
        return 1

    print(f"{STRATEGY_NAME} 回测（{STRATEGY_VERSION}）· 初始资金 {args.capital:,.0f} 元 · 每笔 {args.position:,.0f} 元 · 标的 {len(codes)} 只")
    print("=" * 108)

    all_trades: list[dict] = []
    results = []
    for code in codes:
        res = backtest_code(code, start_date=args.start, capital=args.capital, position_size=args.position)
        results.append(res)
        if res.get("error"):
            print(f"[{code}] {res['error']}")
            continue
        all_trades.extend(res["trades"])
        s = res["summary"]
        print(f"\n===== {code}（{len(res['trades'])} 笔已实现） =====")
        for t in res["trades"]:
            print(
                f"  信号日 {t['buy_signal_date']} -> 买入 {t['buy_date']}@{t['buy_price']:.3f} "
                f"-> 卖出 {t['sell_date']}@{t['sell_price']:.3f} "
                f"收益 {t['return_pct']:+.2f}%（盈亏 {t['profit_amount']:+,.2f} 元）[{t['reason']}]"
            )
        if res.get("open_trade"):
            o = res["open_trade"]
            print(
                f"  ⚠ 未平仓 {o['count']} 笔：{o['buy_date']}@{o['buy_price']:.3f} "
                f"现价 {o['last_close']:.3f}（浮盈 {o['unrealized_pct']:+.2f}%）"
            )
        if s:
            print(
                f"  胜率 {s['win_rate']}%（{s['wins']}赢/{s['losses']}亏/{s['trades']}笔） | "
                f"总收益 {s['total_return_pct']:+.2f}%（累计盈亏 {s['total_profit_amount']:+,.2f} 元） | "
                f"年化 {s['annual_return_pct']:+.2f}% | 最大回撤 {s['max_drawdown_pct']:.2f}% | "
                f"平均持仓 {s['avg_hold_days']} 天 | 约 {s['avg_interval_days']} 天/笔 | "
                f"期末资金 {s['final_capital']:,.2f}"
            )

    if all_trades:
        wins = [t for t in all_trades if t["return_pct"] > 0]
        total_profit = sum(t["profit_amount"] for t in all_trades)
        final = args.capital + total_profit
        print("\n" + "=" * 108)
        print(
            f"合计：{len(all_trades)} 笔，胜率 {len(wins) / len(all_trades) * 100:.1f}%，"
            f"资金 {args.capital:,.0f} -> {final:,.2f}（{total_profit / args.capital * 100:+.2f}%）"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
