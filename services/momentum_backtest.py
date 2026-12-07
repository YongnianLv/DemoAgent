# -*- coding: utf-8 -*-
"""
动量轮动回测 — 信号日收盘计算、次日开盘成交、单边费率。

与独立复现一致的关键口径：
  - 周频策略：周三收盘出信号 → 周四开盘成交（周三休市顺延）
  - 缺价日沿用最近已知收盘价估值（QDII 停牌容错）
  - 上市晚的标的上市前不参与打分（不用指数拼接历史）
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from data_sources.momentum import BOND_NAME, POOL1, POOL2_RISK, POOL3_RISK
from services.momentum_engine import (
    DataPanel,
    Precomputed,
    s1_signal,
    s2_signal,
    s3_blocked,
    s3_should_rebalance,
    s3_weights,
    wls_scores,
)


def _signal_dates_for(sid: str, dates: pd.DatetimeIndex) -> list[pd.Timestamp]:
    """周频取每周首个周三；日频全量。"""
    if sid in ("s1", "s2"):
        weeks, out = set(), []
        for d in dates:
            iso = d.isocalendar()
            wk = (iso[0], iso[1])
            if d.weekday() == 2 and wk not in weeks:
                weeks.add(wk)
                out.append(d)
        return out
    return list(dates)


def build_plans(P: DataPanel, idx_close: pd.Series, sid: str,
                start: str, end: str) -> list[dict]:
    """生成调仓计划列表 [{signal, execute, weights, reasons}]。

    滚动指标全表只算一次（Precomputed），534 个信号日从逐日重算的 ~15s 降到 ~1s。
    """
    dates = P.dates
    dates = dates[(dates >= pd.Timestamp(start)) & (dates <= pd.Timestamp(end))]
    dates = dates.sort_values()
    plans = []
    pre = Precomputed(P, idx_close)

    if sid == "s3":
        score = wls_scores(P.close)
        blocked = s3_blocked(P)
        pool = [n for n in POOL3_RISK if n in P.close.columns]
        prev_holdings: set[str] = set()
        last_close: dict[str, float] = {}
        first = True
        for d in _signal_dates_for(sid, dates):
            if first:
                ok, picks, rs = s3_should_rebalance(P, d, score, blocked, pool, set(), {})
                first = False
            else:
                ok, picks, rs = s3_should_rebalance(P, d, score, blocked, pool,
                                                    prev_holdings, last_close)
            if ok and picks:
                w, wr = s3_weights(pre, d, picks)
                pos = dates.get_loc(d)
                if pos + 1 < len(dates):
                    plans.append({"signal": d, "execute": dates[pos + 1],
                                  "weights": w, "reasons": rs + wr})
                    prev_holdings = set(picks)
                    last_close = {n: P.close.at[d, n] for n in set(picks) | set(w)
                                  if n in P.close.columns and pd.notna(P.close.at[d, n])}
        return plans

    signal_fn = s1_signal if sid == "s1" else s2_signal
    for d in _signal_dates_for(sid, dates):
        if sid == "s1":
            w, rs = s1_signal(P, d, pre=pre)
        else:
            w, rs = s2_signal(P, d, idx_close, pre=pre)
        if not w:
            continue
        pos = dates.get_loc(d)
        if pos + 1 < len(dates):
            plans.append({"signal": d, "execute": dates[pos + 1],
                          "weights": w, "reasons": rs})
    return plans


def _px(frame: pd.DataFrame, d: pd.Timestamp, name: str) -> float:
    """取价；缺价时回溯最近已知收盘（停牌容错）。"""
    try:
        v = frame.at[d, name]
        if np.isfinite(v):
            return float(v)
    except KeyError:
        pass
    try:
        sub = frame[name].loc[:d].dropna()
        return float(sub.iloc[-1]) if len(sub) else 0.0
    except Exception:
        return 0.0


def run_backtest(P: DataPanel, idx_close: pd.Series, sid: str,
                 start: str = "2016-01-01", end: str = "2026-10-31",
                 fee: float = 0.00012) -> dict:
    """执行回测，返回净值/指标/年度收益/交易明细。"""
    plans = build_plans(P, idx_close, sid, start, end)
    if not plans:
        raise ValueError("区间内未生成任何调仓")

    closes, opens = P.close, P.open
    dates = closes.index[(closes.index >= pd.Timestamp(start)) & (closes.index <= pd.Timestamp(end))]
    dates = dates.sort_values()
    reb_map = {p["execute"]: p["weights"] for p in plans}
    holdings: dict[str, float] = {}
    cash, navs, trades = 1.0, [], []
    first_ex = min(reb_map)

    for d in dates:
        if d < first_ex:
            navs.append((d, cash))
            continue
        if d in reb_map:
            old_val = cash
            old_w = {}
            for name, sh in holdings.items():
                o = _px(opens, d, name)
                old_val += sh * o
                old_w[name] = sh * o / old_val if old_val else 0.0
            target = reb_map[d]
            for name in set(old_w) | set(target):
                delta = target.get(name, 0) - old_w.get(name, 0)
                if abs(delta) > 0.001:
                    trades.append({"date": str(d.date()), "name": name,
                                   "delta": round(delta, 4)})
            holdings = {}
            cash = old_val * (1 - fee)
            for name, w in target.items():
                if w <= 0:
                    continue
                o = _px(opens, d, name)
                if o > 0:
                    alloc = cash * w
                    holdings[name] = alloc / o
                    cash -= alloc
        nav = cash
        for name, sh in holdings.items():
            nav += sh * _px(closes, d, name)
        navs.append((d, nav))

    nav = pd.Series({t[0]: t[1] for t in navs}).sort_index()
    return {"nav": nav, "plans": plans, "trades": trades}


def perf_stats(nav: pd.Series, risk_free: float = 0.03) -> dict:
    nav = nav.dropna()
    ret = nav.pct_change().dropna()
    years = (nav.index[-1] - nav.index[0]).days / 365.25
    cagr = (nav.iloc[-1] / nav.iloc[0]) ** (1 / years) - 1 if years > 0 else np.nan
    vol = ret.std() * np.sqrt(252)
    dd = nav / nav.cummax() - 1
    mdd = dd.min()
    return {
        "total_return": round(nav.iloc[-1] / nav.iloc[0] - 1, 4),
        "cagr": round(cagr, 4) if pd.notna(cagr) else None,
        "vol": round(vol, 4) if pd.notna(vol) else None,
        "sharpe": round((cagr - risk_free) / vol, 2) if (pd.notna(vol) and vol > 0) else None,
        "mdd": round(mdd, 4) if pd.notna(mdd) else None,
        "calmar": round(cagr / abs(mdd), 2) if (pd.notna(mdd) and mdd < 0) else None,
        "dd_end": str(dd.idxmin().date()) if pd.notna(dd.idxmin()) else "",
        "start": str(nav.index[0].date()),
        "end": str(nav.index[-1].date()),
    }


def yearly_returns(nav: pd.Series) -> dict:
    nav = nav.dropna()
    out = {}
    for y, g in nav.groupby(nav.index.year):
        start = g.iloc[0]
        prev = nav[nav.index < g.index[0]]
        if len(prev):
            start = prev.iloc[-1]
        out[int(y)] = round(g.iloc[-1] / start - 1, 4)
    return out
