# -*- coding: utf-8 -*-
"""
动量轮动策略引擎 — 三个 ETF 动量策略的信号计算与回测（信号/回测共用）。

策略口径（与独立复现一致，年化 19.0%/15.7%/13.5%，回撤 -12.1%/-10.2%/-11.8%）：
  s1 走天涯夏普动量  周频(周三信号,周四开盘执行) 持3等权 + 四道否决门槛
  s2 三层动量        周频 同上 + 双闸门(沪深300 200日/纳指300日) + 波动倒数加权
  s3 WLS 全天候      日频 持2, 各1/2 + 波动缩仓(>17%年化) + 3%不动手

设计约定：
  - 纯函数计算，不碰网络与数据库（数据由 data_sources/momentum 面板提供）
  - 信号与回测共用同一份打分/门槛/权重代码 —— 回测数字即实盘逻辑的数字
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from data_sources.momentum import (
    BOND_NAME,
    POOL1,
    POOL2_A,
    POOL2_RISK,
    POOL2_US,
    POOL3_RISK,
)

STRATEGIES = {
    "s1": {"id": "s1", "name": "走天涯夏普动量", "freq": "周频(周三→周四)", "hold": 3},
    "s2": {"id": "s2", "name": "三层动量", "freq": "周频(周三→周四)", "hold": 3},
    "s3": {"id": "s3", "name": "WLS全天候", "freq": "日频(每交易日)", "hold": 2},
}


class DataPanel:
    """以名称为列的面板。prices: {name: DataFrame(index=date)}"""

    def __init__(self, prices: dict[str, pd.DataFrame]):
        self.close = pd.DataFrame({n: df["close"] for n, df in prices.items()}).sort_index()
        self.open = pd.DataFrame({n: df["open"] for n, df in prices.items()}).sort_index()
        self.high = pd.DataFrame({n: df["high"] for n, df in prices.items()}).sort_index()
        self.low = pd.DataFrame({n: df["low"] for n, df in prices.items()}).sort_index()
        self.volume = pd.DataFrame({n: df["volume"] for n, df in prices.items()}).sort_index()

    @property
    def dates(self) -> pd.DatetimeIndex:
        return self.close.index


# ---------- WLS 打分 ----------

def wls_scores(close: pd.DataFrame, window: int = 25, decay: float = 0.97) -> pd.DataFrame:
    """25 日指数加权回归：斜率/残差（趋势又陡又直得分高）。逐列滚动计算。"""
    out = {}
    for col in close.columns:
        s = close[col].dropna()
        vals = s.values
        arr = np.full(len(vals), np.nan)
        x = np.arange(window, dtype=float)
        w = np.power(decay, np.arange(window - 1, -1, -1))
        wm = np.average(x, weights=w)
        varx = np.sum(w * (x - wm) ** 2) / np.sum(w)
        for i in range(window, len(vals) + 1):
            y = vals[i - window:i]
            if np.isnan(y).any() or varx == 0:
                continue
            ybar = np.average(y, weights=w)
            cov = np.sum(w * (x - wm) * (y - ybar)) / np.sum(w)
            beta = cov / varx
            resid = y - (ybar + beta * (x - wm))
            denom = np.sqrt(np.sum(w * resid ** 2) / np.sum(w))
            if denom > 0 and np.isfinite(denom):
                arr[i - 1] = beta / denom
        out[col] = pd.Series(arr, index=s.index)
    return pd.DataFrame(out).reindex(close.index)


class Precomputed:
    """全表预计算一次的滚动指标（周频策略 534 个信号日 × 每次全表重算 ≈ 15s，
    预计算后同一面板只需 ~0.5s）。面板数据不变时可跨请求复用。"""

    def __init__(self, P: DataPanel, idx_close: pd.Series):
        self.P = P
        self.idx_close = idx_close
        close, high, low, vol = P.close, P.high, P.low, P.volume
        ret = close.pct_change()

        # 策略一
        mom20 = close / close.shift(20) - 1
        vol20 = ret.rolling(20).std()
        up_ratio = (ret > 0).rolling(20).mean()
        self.s1_score = (0.8 * (mom20 / vol20).rank(axis=1, pct=True)
                         + 0.2 * up_ratio.rank(axis=1, pct=True))
        hi5 = high.rolling(5).max()
        lo5 = low.rolling(5).min()
        r1 = ret < -0.04
        r2 = (1 + ret) * (1 + ret.shift(1)) - 1 < -0.06
        self.s1_blocked = ((close / close.shift(60) - 1) > 0.25) \
            | ((vol.rolling(20).mean() / vol.shift(20).rolling(60).mean() - 1) < -0.7) \
            | ((hi5 / lo5 - 1) > 0.15) | r1 | r2

        # 策略二
        self.s2_gate_hs = self._gate(idx_close, 200)
        self.s2_gate_nq = self._gate(close.get("纳指ETF"), 300)
        mom14 = close / close.shift(14) - 1
        accel = (close / close.shift(5) - 1) - (close.shift(5) / close.shift(10) - 1)
        self.s2_score = 0.85 * mom14 + 0.15 * accel
        self.s2_overheat = ((close / close.shift(60) - 1) > 0.16) \
            & (close / high.rolling(60).max() - 1 > -0.11)

        # 波动率（权重/缩仓共用）
        self.vol20 = ret.rolling(20).std()

    @staticmethod
    def _gate(series: pd.Series | None, window: int) -> pd.Series:
        if series is None or series.empty:
            return pd.Series(False, index=pd.DatetimeIndex([]))
        return series > series.rolling(window).mean()

    def vol_at(self, d: pd.Timestamp, name: str) -> float:
        try:
            v = self.vol20.at[d, name]
            return float(v) if pd.notna(v) else float("nan")
        except KeyError:
            return float("nan")


# ---------- 策略一：走天涯 ----------

def s1_signal(P: DataPanel, d: pd.Timestamp,
              pre: "Precomputed | None" = None) -> tuple[dict, list[str]]:
    """夏普动量 + 四道一票否决门槛，取前 3 等权，不足用国债补。"""
    if pre is None:
        pre = Precomputed(P, pd.Series(dtype=float))
    names = [n for n in POOL1 if n in P.close.columns]
    score, blocked = pre.s1_score, pre.s1_blocked

    if d not in score.index:
        return {}, ["数据不足"]
    s_row, b_row = score.loc[d, names], blocked.loc[d, names]

    reasons, cand = [], {}
    for n in names:
        sv, bv = s_row.get(n), b_row.get(n)
        if pd.notna(sv) and not (pd.notna(bv) and bv):
            cand[n] = sv
        elif pd.notna(bv) and bv:
            reasons.append(f"{n} 被门槛剔除")
    picks = sorted(cand, key=cand.get, reverse=True)[:3]
    weights = {p: round(1 / 3, 4) for p in picks}
    if 0 < len(weights) < 3:
        weights[BOND_NAME] = round(1 - sum(weights.values()), 4)
    reasons.append(f"选强: {', '.join(picks)}（夏普动量分数）")
    return weights, reasons


# ---------- 策略二：三层动量 ----------

def s2_signal(P: DataPanel, d: pd.Timestamp, idx_close: pd.Series,
              pre: "Precomputed | None" = None) -> tuple[dict, list[str]]:
    """双闸门 + 动量/加速打分 + 过热过滤 + 波动倒数加权（10%~60%）。"""
    if pre is None:
        pre = Precomputed(P, idx_close)
    names = [n for n in POOL2_RISK if n in P.close.columns]

    gate_hs = bool(pre.s2_gate_hs.get(d, False)) if d in pre.s2_gate_hs.index else False
    gate_nq = bool(pre.s2_gate_nq.get(d, False)) if d in pre.s2_gate_nq.index else False

    score, overheat = pre.s2_score, pre.s2_overheat

    reasons = []
    if not gate_hs:
        reasons.append("沪深300 < 200日线：A股/港股关闸")
    if not gate_nq:
        reasons.append("纳指 < 300日线：美股/德股关闸")

    cand = {}
    for n in names:
        if n in POOL2_A and not gate_hs:
            continue
        if n in POOL2_US and not gate_nq:
            continue
        sv = score.at[d, n] if (d in score.index and n in score.columns) else np.nan
        ov = overheat.at[d, n] if (d in overheat.index and n in overheat.columns) else False
        if pd.notna(sv) and not (pd.notna(ov) and ov):
            cand[n] = sv
        elif pd.notna(ov) and ov:
            reasons.append(f"{n} 过热跳过")
    picks = sorted(cand, key=cand.get, reverse=True)[:3]
    if not picks:
        reasons.append("无可用标的，空仓")
        return {}, reasons

    w = _inverse_vol_weights(pre, d, picks)
    weights = {n: round(w[n], 4) for n in w}
    reasons.append(f"选强: {', '.join(picks)}（动量+加速，波动倒数加权）")
    return weights, reasons


def _inverse_vol_weights(pre: "Precomputed", d: pd.Timestamp, picks: list[str]) -> dict:
    """波动倒数加权 + 单票 [10%, 60%] 约束（迭代修正）。"""
    vols = {}
    for n in picks:
        v = pre.vol_at(d, n)
        vols[n] = v if (pd.notna(v) and v > 0) else np.nan
    if all(pd.isna(v) for v in vols.values()):
        return {n: 1 / len(picks) for n in picks}
    inv = {n: (1 / v if pd.notna(v) else 0.0) for n, v in vols.items()}
    total = sum(inv.values())
    w = {n: inv[n] / total for n in picks}
    for _ in range(50):  # 下限 10%
        lo = [n for n in w if w[n] < 0.10]
        if not lo:
            break
        deficit = sum(0.10 - w[n] for n in lo)
        for n in lo:
            w[n] = 0.10
        others = [n for n in w if w[n] > 0.10]
        if not others:
            break
        ssum = sum(w[n] for n in others)
        for n in others:
            w[n] -= deficit * w[n] / ssum
    for _ in range(50):  # 上限 60%
        hi = [n for n in w if w[n] > 0.60]
        if not hi:
            break
        excess = sum(w[n] - 0.60 for n in hi)
        for n in hi:
            w[n] = 0.60
        others = [n for n in w if w[n] < 0.60]
        if not others:
            break
        ssum = sum(w[n] for n in others)
        for n in others:
            w[n] += excess * w[n] / ssum
    t = sum(w.values())
    return {n: w[n] / t for n in w}


# ---------- 策略三：WLS ----------

def s3_blocked(P: DataPanel) -> pd.DataFrame:
    close, high = P.close, P.high
    mom10 = close / close.shift(10) - 1
    r3 = close.pct_change(3)
    dd10 = close / high.rolling(10).max() - 1
    bias25 = close / close.rolling(25).mean() - 1
    return (mom10 <= 0) | (r3 < -0.03) | (dd10 < -0.05) | (bias25 > 0.15)


def s3_should_rebalance(P: DataPanel, d: pd.Timestamp, score: pd.DataFrame,
                        blocked: pd.DataFrame, pool: list[str],
                        prev_holdings: set[str], last_reb_close: dict,
                        threshold: float = 0.03) -> tuple[bool, list[str], list[str]]:
    """日频判断：分数>0 且过门槛取前2；与现持仓一致或涨跌均<3% 则不动手。"""
    cand = {}
    for n in pool:
        try:
            sv, bv = score.at[d, n], blocked.at[d, n]
        except KeyError:
            continue
        if pd.notna(sv) and sv > 0 and not (pd.notna(bv) and bv):
            cand[n] = sv
    if not cand:
        return False, [], ["无分数>0标的"]
    picks = sorted(cand, key=cand.get, reverse=True)[:2]
    if set(picks) == prev_holdings:
        return False, [], []
    if last_reb_close:
        moves = []
        for n in set(picks) | prev_holdings:
            if n in last_reb_close and n in P.close.columns:
                px_now = P.close.at[d, n] if d in P.close.index else np.nan
                px_old = last_reb_close[n]
                if pd.notna(px_now) and px_old:
                    moves.append(abs(px_now / px_old - 1))
        if moves and max(moves) <= threshold:
            return False, [], ["涨跌3%以内不动手"]
    return True, picks, [f"选强: {', '.join(picks)}（WLS趋势质量）"]


def s3_weights(pre: "Precomputed", d: pd.Timestamp, picks: list[str]) -> tuple[dict, list[str]]:
    """各 1/2；近20日年化波动 > 17% 按比例缩仓，缩出的部分给国债。"""
    weights, shrunk = {}, 0.0
    for n in picks:
        v = pre.vol_at(d, n)
        v_ann = v * np.sqrt(252) if pd.notna(v) else np.nan
        if pd.notna(v_ann) and v_ann > 0.17:
            scale = 0.17 / v_ann
            weights[n] = round(0.5 * scale, 4)
            shrunk += 0.5 * (1 - scale)
        else:
            weights[n] = 0.5
    reasons = []
    if shrunk > 0.001:
        weights[BOND_NAME] = round(shrunk, 4)
        reasons.append(f"波动缩仓 {shrunk:.0%} → 国债ETF")
    return weights, reasons
