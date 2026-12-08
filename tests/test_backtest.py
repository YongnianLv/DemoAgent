# -*- coding: utf-8 -*-
"""回测内核回归：成本/滑点、基准、风险指标（纯模拟，不碰网络）。"""
import math

import pytest

from backtest_resonance import simulate
from helpers import make_flows, make_rows


def _date(rows, i):
    return str(rows[i]["timestamp"])[:10]


def test_backtest_costs_and_benchmark(params):
    # day20 触发 B（次日开盘买），day34/35 连续转弱 → day35 触发 S，day36 开盘卖
    rows = make_rows(n=60, signal_day=20, sell_open_day=36, sell_open=9.7)
    flows = make_flows(rows, signal_day=20, weak_days=(34, 35),
                       base_ratio=1.0, hi_ratio=8.0, weak_ratio=-5.0, weak_net=-1.0)
    res = simulate(rows, flows, params, capital=100000.0, position_size=10000.0,
                   commission_rate=0.0001, slippage_rate=0.001)

    assert res.get("error") is None
    trades = res["trades"]
    assert len(trades) == 1, trades
    t = trades[0]

    # 买在 day21 开盘 9.4，卖在 day36 开盘 9.7
    assert t["buy_price"] == pytest.approx(9.4)
    assert t["sell_price"] == pytest.approx(9.7)
    gross = round((9.7 - 9.4) / 9.4 * 100, 2)
    assert t["return_pct_gross"] == pytest.approx(gross)
    # 扣成本后净收益必须低于毛收益
    assert t["return_pct"] < t["return_pct_gross"]
    assert t["profit_amount"] > 0

    s = res["summary"]
    assert s["trades"] == 1
    assert s["total_cost"] > 0
    # 基准 = 同标的买入持有；本合成数据首末收盘都是 9.5 → 0%
    assert s["benchmark_return_pct"] == pytest.approx(0.0, abs=0.01)
    assert s["excess_return_pct"] == pytest.approx(s["total_return_pct"], abs=0.01)
    assert s["max_drawdown_pct"] <= 0
    assert math.isfinite(s["sharpe"])
    # 资金曲线覆盖全部交易日
    assert len(res["equity_curve"]) == len(rows)
    assert res["equity_curve"][-1]["equity"] == pytest.approx(s["final_capital"])


def test_no_signal_returns_empty_summary(params):
    rows = make_rows(n=60, signal_day=20)
    flows = make_flows(rows, signal_day=20, base_ratio=1.0, hi_ratio=1.0)  # 无高占比 → 无 B
    res = simulate(rows, flows, params)
    assert res["trades"] == []
    assert res["summary"] == {}
