# -*- coding: utf-8 -*-
"""
K 线数据源 — 新浪 K 线 + 1小时 MA 做多信号。
参考自 YL 项目 a_stock_signal.py，优化：
- 去掉 pandas 强依赖（改用纯 Python 计算 MA）
- 统一错误处理与并发
"""
from __future__ import annotations

import logging
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from typing import Any

from config import KLINE_WORKERS
from data_sources.http import get_json
from services.settings import get_monitor
from services.symbols import to_sina_symbol

logger = logging.getLogger(__name__)

SINA_KLINE = (
    "https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/"
    "CN_MarketData.getKLineData?symbol={sym}&scale={scale}&ma=no&datalen={limit}"
)
SINA_HEADERS = {"Referer": "https://finance.sina.com.cn"}

# 日K/分钟K内存缓存：60 秒，降低资金流页与监控扫描的重复请求
_kline_cache: dict[tuple[str, int, int, str | None], tuple[float, list[dict[str, Any]]]] = {}
KLINE_CACHE_TTL = 60


def fetch_klines(code: str, scale: int = 60, limit: int = 120, sina_symbol: str | None = None) -> list[dict[str, Any]]:
    """获取新浪 K 线（scale: 5/15/30/60 分钟，240 为日线）。返回 [{timestamp, open, close, high, low, volume}]

    sina_symbol: 指数等无法用 6 位数字推断交易所的标的，直接传新浪格式（如 sh000001）。
                 普通股票/ETF 不传，自动推断。
    """
    key = (code, scale, limit, sina_symbol)
    now = time.time()
    hit = _kline_cache.get(key)
    ttl = 1800 if scale == 240 else KLINE_CACHE_TTL   # 日K缓存30分钟，分钟K 60秒
    if hit and now - hit[0] < ttl:
        return hit[1]
    sym = sina_symbol or to_sina_symbol(code)
    url = SINA_KLINE.format(sym=sym, scale=scale, limit=limit)
    rows = get_json(url, headers=SINA_HEADERS, default=[], source="sina_kline")
    if not isinstance(rows, list):
        return []
    result = []
    for row in rows:
        try:
            result.append({
                "timestamp": row.get("day", ""),
                "open": float(row.get("open", 0)),
                "close": float(row.get("close", 0)),
                "high": float(row.get("high", 0)),
                "low": float(row.get("low", 0)),
                "volume": float(row.get("volume", 0)),
            })
        except (TypeError, ValueError):
            continue
    _kline_cache[key] = (time.time(), result)
    return result


def compute_ma(closes: list[float], period: int) -> list[float | None]:
    """简单移动平均，返回与 closes 等长的列表（前 period-1 个为 None）。"""
    result: list[float | None] = []
    total = 0.0
    for i, c in enumerate(closes):
        total += c
        if i >= period:
            total -= closes[i - period]
        result.append(total / period if i >= period - 1 else None)
    return result


def check_long_signal(code: str, ma_period: int | None = None) -> dict[str, Any] | None:
    """
    做多信号检测（纯 Python 版）：
    - 最近两根 30m K 线均为阳线（收盘>开盘）
    - 当前 K 线高低点均高于前一根
    - 收盘价站上 1h MA 且 MA 上行
    ma_period: MA 周期（可在设置页配置，默认 50）
    """
    ma_period = ma_period or int(get_monitor().get("kline_ma_period") or 50)
    try:
        df_30m = fetch_klines(code, scale=30, limit=30)
        df_1h = fetch_klines(code, scale=60, limit=ma_period + 5)
    except Exception as e:
        logger.debug("K线获取失败 %s: %s", code, e)
        return None

    if len(df_30m) < 3 or len(df_1h) < ma_period:
        return None

    prev, curr = df_30m[-2], df_30m[-1]
    closes_1h = [r["close"] for r in df_1h]
    ma_list = compute_ma(closes_1h, ma_period)
    ma_curr = ma_list[-1]
    ma_prev = ma_list[-2]

    if ma_curr is None or ma_prev is None:
        return None

    long_ok = (
        prev["close"] > prev["open"]
        and curr["close"] > curr["open"]
        and curr["high"] > prev["high"]
        and curr["low"] > prev["low"]
        and curr["close"] > ma_curr
        and ma_curr > ma_prev
    )
    if not long_ok:
        return None

    return {
        "code": code,
        "price": round(curr["close"], 2),
        "ma_1h": round(ma_curr, 2),
        "kline_time": curr["timestamp"],
        "signal_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "signal_type": "1h_ma_long",
    }


def scan_long_signals(codes: list[str], workers: int | None = None) -> list[dict[str, Any]]:
    """并发扫描监控池，返回做多信号列表。"""
    if not codes:
        return []
    workers = min(workers or KLINE_WORKERS, len(codes))
    signals = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(check_long_signal, c): c for c in codes}
        for future in as_completed(futures):
            try:
                sig = future.result()
                if sig:
                    signals.append(sig)
            except Exception as e:
                logger.debug("扫描失败 %s: %s", futures[future], e)
    return signals


# ---------- 5 分钟放量检测（股票与 ETF 通用） ----------

def check_volume_spike(code: str, min_multiple: float | None = None) -> dict[str, Any] | None:
    """
    5 分钟放量检测：最近 5m K 线成交量 ≥ 前一根的 min_multiple 倍。
    股票与 ETF 均可检测。min_multiple 可在设置页配置（默认 3 倍）。
    """
    min_multiple = min_multiple or float(get_monitor().get("volume_min_multiple") or 3.0)
    try:
        rows = fetch_klines(code, scale=5, limit=10)
    except Exception as e:
        logger.debug("5m K线获取失败 %s: %s", code, e)
        return None
    if len(rows) < 3:
        return None
    prev_v = rows[-2]["volume"]
    curr = rows[-1]
    curr_v = curr["volume"]
    if prev_v <= 0 or curr_v <= 0:
        return None
    multiple = curr_v / prev_v
    if multiple < min_multiple:
        return None
    return {
        "code": code,
        "price": round(curr["close"], 2),
        "open": round(curr.get("open") or curr["close"], 2),
        # 放量方向：当根 5m 收阴还是收阳。机会榜用它区分「放量上攻 / 放量下杀」
        "direction": "up" if curr["close"] >= (curr.get("open") or curr["close"]) else "down",
        "volume_multiple": round(multiple, 2),
        "prev_volume": round(prev_v, 0),
        "curr_volume": round(curr_v, 0),
        "kline_time": curr["timestamp"],
        "signal_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "signal_type": "volume_5m",
        "min_multiple": min_multiple,
    }


def scan_volume_spikes(codes: list[str], min_multiple: float | None = None, workers: int | None = None) -> list[dict[str, Any]]:
    """并发扫描 5 分钟放量信号。"""
    if not codes:
        return []
    workers = min(workers or KLINE_WORKERS, len(codes))
    signals = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(check_volume_spike, c, min_multiple): c for c in codes}
        for future in as_completed(futures):
            try:
                sig = future.result()
                if sig:
                    signals.append(sig)
            except Exception as e:
                logger.debug("放量扫描失败 %s: %s", futures[future], e)
    return signals


def scan_all_signals(codes: list[str], min_volume_multiple: float | None = None, workers: int | None = None) -> list[dict[str, Any]]:
    """统一扫描：K线做多 + 5分钟放量 + 日线情绪共振（股票与 ETF 均覆盖）。"""
    from data_sources.resonance import scan_resonance_signals  # 局部导入避免循环依赖
    kline_hits = scan_long_signals(codes, workers)
    volume_hits = scan_volume_spikes(codes, min_volume_multiple, workers)
    resonance_hits = scan_resonance_signals(codes, workers)
    return kline_hits + volume_hits + resonance_hits


def is_trading_session(now: datetime | None = None) -> bool:
    """A股交易时段（周一至五 9:30-11:30, 13:00-15:00）。"""
    from datetime import time as dt_time
    now = now or datetime.now()
    if now.weekday() >= 5:
        return False
    t = now.time()
    return dt_time(9, 30) <= t <= dt_time(11, 30) or dt_time(13, 0) <= t <= dt_time(15, 0)
