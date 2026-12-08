# -*- coding: utf-8 -*-
"""Walk-Forward 样本外验证 + 参数敏感性分析 — 共振策略的过拟合检验层。

解决的问题：
1. 全样本回测的最优参数（如 momentum_days=14）在样本外往往失效；
   walk-forward 用「滚动训练窗选参 → 紧随其后的验证窗检验」模拟真实的
   参数选择过程，拼接的 OOS 净值才是可信的期望表现。
2. 参数敏感性回答「参数微调 10% 结果会不会崩」——邻域衰减率大 =
   业绩靠参数运气，不是策略逻辑。

口径（与 backtest_resonance.simulate 完全一致）：
- 信号引擎：strategy.resonance.compute_marks（expanding-window，无前视）；
- 执行：信号日收盘确认、次日开盘成交、佣金+滑点；
- 验证窗只消费「训练窗结束时已选定」的参数——参数选择本身无前视。

实现约定：
- 纯计算模块（只依赖 numpy/pandas 与 strategy 引擎），IO 由路由层组装；
- 结果带 hash 缓存（数据+网格不变时直接复用）。
"""
from __future__ import annotations

import hashlib
import json
import logging
import time
from typing import Any

import numpy as np

from strategy.resonance import MA_PERIOD, compute_marks

logger = logging.getLogger(__name__)

# 默认参数网格（与设置页 expose 的共振参数对齐；规模控制在可交互范围内）
DEFAULT_GRID = {
    "momentum_days": [7, 10, 14],
    "momentum_min_pct": [0.0, 3.0],
    "percentile": [70.0, 75.0],
    "weak_days": [2, 3],
}

WALKFORWARD_DEFAULTS = {
    "train_days": 480,      # 训练窗长度（交易日）
    "test_days": 120,       # 验证窗长度（交易日）
    "min_train": 120,       # 训练窗最少样本（不足则跳过该折）
}


# ---------------------------------------------------------------------------
# 参数组合展开与结果指标
# ---------------------------------------------------------------------------

def expand_grid(grid: dict[str, list[Any]] | None = None) -> list[dict[str, Any]]:
    """笛卡尔积展开参数网格 → 参数组合列表。"""
    grid = grid or DEFAULT_GRID
    keys = list(grid)
    combos: list[dict[str, Any]] = [{}]
    for k in keys:
        vals = grid.get(k) or [None]
        combos = [{**c, k: v} for c in combos for v in vals]
    return combos


def _sharp_from_equity(equity: list[float]) -> float:
    """日频资金序列 → 年化夏普（与 backtest_resonance._annual_sharpe 同口径）。"""
    if len(equity) < 20:
        return 0.0
    rets = [equity[i] / equity[i - 1] - 1 for i in range(1, len(equity)) if equity[i - 1] > 0]
    if not rets:
        return 0.0
    mean = sum(rets) / len(rets)
    var = sum((r - mean) ** 2 for r in rets) / len(rets)
    std = var ** 0.5
    return mean / std * (252 ** 0.5) if std > 0 else 0.0


def _ret_from_equity(equity: list[float]) -> float:
    """区间收益率（小数）。"""
    if len(equity) < 2 or not equity[0]:
        return 0.0
    return equity[-1] / equity[0] - 1


def _mdd_from_equity(equity: list[float]) -> float:
    peak = None
    mdd = 0.0
    for v in equity:
        if peak is None or v > peak:
            peak = v
        if peak:
            mdd = min(mdd, v / peak - 1)
    return mdd


def _run_params(rows, flows_by_date, params, capital, position_size,
                commission_rate, slippage_rate) -> dict[str, Any]:
    """跑一组参数 → {equity, trades, ret, sharpe, mdd}（无网络，纯计算）。"""
    from backtest_resonance import simulate
    base = {
        "strategy_version": "wf", "percentile": 75.0, "min_ratio_pct": 5.0,
        "breakout_mode": "high", "momentum_days": 14, "momentum_min_pct": 0.0,
        "volume_enabled": False, "volume_multiple": 0.8,
        "ma20_enabled": False, "ma20_mode": "rising",
        "weak_days": 2, "stop_loss": -0.05,
        "weak_use_p75": True, "weak_pct": 5.0,
    }
    base.update({k: v for k, v in (params or {}).items() if v is not None})
    res = simulate(rows, flows_by_date, base, capital=capital,
                   position_size=position_size,
                   commission_rate=commission_rate,
                   slippage_rate=slippage_rate)
    if res.get("error"):
        return {"equity": [], "trades": 0, "ret": 0.0, "sharpe": 0.0, "mdd": 0.0}
    eq = [p["equity"] for p in res.get("equity_curve") or []]
    return {
        "equity": eq,
        "trades": len(res.get("trades") or []),
        "ret": _ret_from_equity(eq),
        "sharpe": _sharp_from_equity(eq),
        "mdd": _mdd_from_equity(eq),
    }


# ---------------------------------------------------------------------------
# 参数敏感性热力图
# ---------------------------------------------------------------------------

def sensitivity_heatmap(
    rows: list[dict[str, Any]],
    flows_by_date: dict[str, dict[str, Any]],
    x_key: str, y_key: str,
    x_values: list[Any], y_values: list[Any],
    metric: str = "ret",
    base_params: dict[str, Any] | None = None,
    capital: float = 100_000.0,
    position_size: float = 10_000.0,
    commission_rate: float = 0.0001,
    slippage_rate: float = 0.001,
) -> dict[str, Any]:
    """双参数网格回测 → 热力图矩阵。

    返回 {x, y, z[ny][nx], metric, best, base}。
    z 值为 metric（ret/sharpe/mdd）；best 为最优格；base 为网格中值的中心格。
    """
    z: list[list[float]] = []
    best = {"x": None, "y": None, "value": None}
    for yv in y_values:
        row_vals: list[float] = []
        for xv in x_values:
            params = dict(base_params or {})
            params[x_key] = xv
            params[y_key] = yv
            r = _run_params(rows, flows_by_date, params, capital, position_size,
                            commission_rate, slippage_rate)
            v = float(r.get(metric) or 0.0)
            row_vals.append(round(v, 6))
            if best["value"] is None or v > best["value"]:
                best = {"x": xv, "y": yv, "value": round(v, 6)}
        z.append(row_vals)
    return {
        "x_key": x_key, "y_key": y_key,
        "x_values": x_values, "y_values": y_values,
        "z": z, "metric": metric, "best": best,
    }


def neighborhood_decay(z: list[list[float]], cx: int, cy: int,
                      radius: int = 1) -> dict[str, Any]:
    """中心格 (cx, cy) 的邻域衰减率：|邻格 - 中心| / |中心| 的均值。

    衰减率高 = 参数微调结果剧变 = 过拟合信号。中心为 0 时返回 None。
    """
    center = z[cy][cx]
    if center == 0:
        return {"decay": None, "worse_neighbors": None}
    diffs, worse = [], 0
    for dy in range(-radius, radius + 1):
        for dx in range(-radius, radius + 1):
            if dx == 0 and dy == 0:
                continue
            yy, xx = cy + dy, cx + dx
            if 0 <= yy < len(z) and 0 <= xx < len(z[0]):
                diffs.append(abs(z[yy][xx] - center) / abs(center))
                if z[yy][xx] < center:
                    worse += 1
    if not diffs:
        return {"decay": None, "worse_neighbors": None}
    return {"decay": round(sum(diffs) / len(diffs), 4),
            "worse_neighbors": round(worse / len(diffs), 4)}


# ---------------------------------------------------------------------------
# Walk-Forward 验证
# ---------------------------------------------------------------------------

def walk_forward(
    rows: list[dict[str, Any]],
    flows_by_date: dict[str, dict[str, Any]],
    grid: dict[str, list[Any]] | None = None,
    train_days: int = 480,
    test_days: int = 120,
    min_train: int = 120,
    capital: float = 100_000.0,
    position_size: float = 10_000.0,
    commission_rate: float = 0.0001,
    slippage_rate: float = 0.001,
) -> dict[str, Any]:
    """Anchored walk-forward：滚动训练窗网格选参 → 验证窗 OOS 检验。

    折 i：训练 [0, t) 选参（训练窗夏普最高），验证 [t, t+test) 用该参数跑 OOS。
    数据不足 min_train 时不再出折。返回逐折明细 + 拼接 OOS 净值序列。

    注意：训练窗用「夏普」选参（更稳），验证窗报 ret/sharpe/mdd/胜率；
    选参只看训练窗数据，验证窗数据不参与参数选择——参数选择无前视。
    """
    n = len(rows)
    combos = expand_grid(grid)
    folds: list[dict[str, Any]] = []
    oos_equity: list[float] = []
    oos_dates: list[str] = []
    start = max(MA_PERIOD + 1, min_train)

    t = start
    while t + train_days <= n:
        train_rows = rows[:t + train_days]
        test_rows = rows[t + train_days: t + train_days + test_days]
        if len(test_rows) < MA_PERIOD + 1:
            break

        # 1) 训练窗内网格选参
        best_params, best_sharpe = None, None
        for params in combos:
            r = _run_params(train_rows, flows_by_date, params, capital,
                            position_size, commission_rate, slippage_rate)
            if best_sharpe is None or r["sharpe"] > best_sharpe:
                best_sharpe = r["sharpe"]
                best_params = params
        if best_params is None:
            t += test_days
            continue

        # 2) 验证窗 OOS：用训练窗选出的参数跑紧随其后的区间
        oos = _run_params(test_rows, flows_by_date, best_params, capital,
                          position_size, commission_rate, slippage_rate)
        # 拼接净值（每折独立账户，等权相接）
        if oos["equity"]:
            if not oos_equity:
                oos_equity.extend(oos["equity"])
            else:
                prev_last = oos_equity[-1]
                oos_equity.extend(v * prev_last / oos["equity"][0]
                                  for v in oos["equity"])
            oos_dates.extend(str(r.get("timestamp") or "")[:10]
                             for r in test_rows[:len(oos["equity"])])

        folds.append({
            "train_end": str(rows[t + train_days - 1].get("timestamp") or "")[:10],
            "test_start": str(test_rows[0].get("timestamp") or "")[:10],
            "test_end": str(test_rows[-1].get("timestamp") or "")[:10],
            "params": best_params,
            "train_sharpe": round(best_sharpe or 0.0, 3),
            "oos_ret": round(oos["ret"], 4),
            "oos_sharpe": round(oos["sharpe"], 3),
            "oos_mdd": round(oos["mdd"], 4),
            "oos_trades": oos["trades"],
        })
        t += test_days

    # 全程 OOS 汇总
    summary: dict[str, Any] = {}
    if oos_equity:
        summary = {
            "total_return": round(_ret_from_equity(oos_equity), 4),
            "sharpe": round(_sharp_from_equity(oos_equity), 3),
            "mdd": round(_mdd_from_equity(oos_equity), 4),
            "folds": len(folds),
            "trades": sum(f["oos_trades"] for f in folds),
        }
    return {
        "folds": folds,
        "oos_equity": [round(v, 2) for v in oos_equity],
        "oos_dates": oos_dates,
        "summary": summary,
        "config": {"train_days": train_days, "test_days": test_days,
                   "grid_size": len(combos)},
    }


# ---------------------------------------------------------------------------
# 结果缓存（数据指纹不变时复用，避免交互式重复重算）
# ---------------------------------------------------------------------------

def _fingerprint(rows: list[dict[str, Any]], flows_by_date: dict, extra: dict) -> str:
    """数据 + 参数指纹（用于缓存键）。只取首末日期与行数，避免全量序列化。"""
    payload = {
        "n": len(rows),
        "first": str(rows[0].get("timestamp") or "")[:10] if rows else "",
        "last": str(rows[-1].get("timestamp") or "")[:10] if rows else "",
        "flow_n": len(flows_by_date),
        "flow_last": max((str(k)[:10] for k in flows_by_date), default=""),
        "extra": extra,
    }
    return hashlib.md5(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:12]


class ResultCache:
    """简单 TTL 结果缓存（进程内，walk-forward/敏感性结果复用）。"""

    def __init__(self, ttl: int = 600, maxsize: int = 32):
        self.ttl = ttl
        self.maxsize = maxsize
        self._data: dict[str, tuple[float, Any]] = {}

    def get(self, key: str) -> Any | None:
        hit = self._data.get(key)
        if not hit:
            return None
        at, val = hit
        if time.time() - at > self.ttl:
            self._data.pop(key, None)
            return None
        return val

    def set(self, key: str, val: Any) -> None:
        if len(self._data) >= self.maxsize:
            oldest = min(self._data, key=lambda k: self._data[k][0])
            self._data.pop(oldest, None)
        self._data[key] = (time.time(), val)


wf_cache = ResultCache(ttl=900)
sens_cache = ResultCache(ttl=900)
