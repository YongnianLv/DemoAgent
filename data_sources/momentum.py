# -*- coding: utf-8 -*-
"""
ETF 动量轮动数据源 — 腾讯财经日线（前复权）。

与 data_sources/etf.py 的分工：
  etf.py      —— 全市场 ETF 榜单 / 实时资金（东财 push2 clist）
  momentum.py —— 固定标的池的历史日线（腾讯 ifzq fqkline），供动量策略打分与回测

复用 data_sources/http.py 的统一会话（超时/重试/绕系统代理），与项目其它数据源
保持同一套网络策略。日线数据写入 MySQL（services/momentum_db），内存仅做
当日面板的短缓存。
"""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timedelta

import pandas as pd

from data_sources.http import get_json

logger = logging.getLogger(__name__)

# 腾讯 fqkline 单次上限 640 根，分段抓取（30 个月一段，跨 8 年约 4 段）
_KL_URL = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get"
_IDX_URL = "https://web.ifzq.gtimg.cn/appstock/app/kline/kline"
_FQ_URL = "https://proxy.finance.qq.com/ifzqgtimg/appstock/app/newfqkline/get"

# 动量标的池：与独立回测口径一致（含三类策略的全池）。
# 字段: code, name, market(sh/sz), type(etf/index), category, listed
UNIVERSE: list[dict] = [
    {"code": "510880", "name": "红利ETF", "market": "sh", "type": "etf", "category": "A股", "listed": "2007-01-18"},
    {"code": "510500", "name": "中证500ETF", "market": "sh", "type": "etf", "category": "A股", "listed": "2013-03-15"},
    {"code": "159915", "name": "创业板ETF", "market": "sz", "type": "etf", "category": "A股", "listed": "2011-12-09"},
    {"code": "588000", "name": "科创50ETF", "market": "sh", "type": "etf", "category": "A股", "listed": "2020-11-16"},
    {"code": "159920", "name": "恒生ETF", "market": "sz", "type": "etf", "category": "海外", "listed": "2012-08-09"},
    {"code": "513100", "name": "纳指ETF", "market": "sh", "type": "etf", "category": "海外", "listed": "2013-05-17"},
    {"code": "159941", "name": "纳指ETF广发", "market": "sz", "type": "etf", "category": "海外", "listed": "2015-07-13"},
    {"code": "513980", "name": "纳指科技ETF", "market": "sh", "type": "etf", "category": "海外", "listed": "2021-07-02"},
    {"code": "513500", "name": "标普500ETF", "market": "sh", "type": "etf", "category": "海外", "listed": "2013-12-05"},
    {"code": "513880", "name": "日经ETF", "market": "sh", "type": "etf", "category": "海外", "listed": "2019-06-25"},
    {"code": "513030", "name": "德国ETF", "market": "sh", "type": "etf", "category": "海外", "listed": "2014-09-05"},
    {"code": "518880", "name": "黄金ETF", "market": "sh", "type": "etf", "category": "商品", "listed": "2013-07-29"},
    {"code": "159934", "name": "黄金ETF易方达", "market": "sz", "type": "etf", "category": "商品", "listed": "2013-08-15"},
    {"code": "512400", "name": "有色金属ETF", "market": "sh", "type": "etf", "category": "商品", "listed": "2017-09-01"},
    {"code": "159985", "name": "豆粕ETF", "market": "sz", "type": "etf", "category": "商品", "listed": "2019-12-05"},
    {"code": "159981", "name": "能化ETF", "market": "sz", "type": "etf", "category": "商品", "listed": "2020-01-17"},
    {"code": "511010", "name": "国债ETF", "market": "sh", "type": "etf", "category": "债券", "listed": "2013-03-25"},
    {"code": "512480", "name": "半导体ETF", "market": "sh", "type": "etf", "category": "A股", "listed": "2019-06-12"},
    {"code": "159928", "name": "消费ETF", "market": "sz", "type": "etf", "category": "A股", "listed": "2013-09-16"},
    {"code": "000300", "name": "沪深300指数", "market": "sh", "type": "index", "category": "指数", "listed": "2005-01-01"},
]

CODE2NAME = {a["code"]: a["name"] for a in UNIVERSE}

# 三策略标的池（名称口径）。注意：国债只做补仓/缩仓承接，不参与打分。
_S1_POOL = [a["name"] for a in UNIVERSE
            if a["name"] not in ("沪深300指数", "半导体ETF", "消费ETF", "国债ETF")]
POOL1 = _S1_POOL
POOL2_RISK = ["红利ETF", "中证500ETF", "创业板ETF", "科创50ETF", "恒生ETF", "纳指ETF",
              "纳指ETF广发", "标普500ETF", "德国ETF", "日经ETF", "黄金ETF", "豆粕ETF",
              "有色金属ETF", "能化ETF"]
POOL2_A = ["红利ETF", "中证500ETF", "创业板ETF", "科创50ETF", "恒生ETF"]
POOL2_US = ["纳指ETF", "纳指ETF广发", "标普500ETF", "德国ETF"]
POOL3_RISK = ["创业板ETF", "半导体ETF", "消费ETF", "红利ETF", "恒生ETF", "纳指ETF",
              "标普500ETF", "德国ETF", "日经ETF", "黄金ETF", "豆粕ETF", "能化ETF"]
BOND_NAME = "国债ETF"

ALL_POOL_NAMES = sorted(set(POOL1 + POOL2_RISK + POOL3_RISK + [BOND_NAME]))

DATA_START = "2014-01-01"


def _fetch_segment(symbol: str, start: str, end: str, index: bool = False) -> list[list]:
    """抓一段日线（≤30 个月）。返回腾讯原始数组 [[date,open,close,high,low,volume], ...]。"""
    url = _IDX_URL if index else _KL_URL
    param = f"{symbol},day,{start},{end},640"
    data = get_json(url, params={"param": param}, source="momentum", retries=1,
                    timeout=(5, 20))
    if not isinstance(data, dict):
        return []
    node = (data.get("data") or {}).get(symbol)
    if not node:
        return []
    kl = node.get("qfqday") or node.get("day") or []
    return kl if isinstance(kl, list) else []


def fetch_daily_history(asset: dict, full: bool = False) -> pd.DataFrame | None:
    """抓取单标的全部历史日线（前复权），返回按日期升序的 DataFrame。

    full=True 从 DATA_START 抓（首装/补历史）；否则从 120 天前增量。
    分段拼接 + 去重，规避接口单次 640 根上限。
    """
    symbol = f"{asset['market']}{asset['code']}"
    today = datetime.now().strftime("%Y-%m-%d")
    start = DATA_START if full else (datetime.now() - timedelta(days=120)).strftime("%Y-%m-%d")
    rows = []
    cur = pd.Timestamp(start)
    end_ts = pd.Timestamp(today)
    while cur <= end_ts:
        seg_end = min(cur + pd.DateOffset(months=30), end_ts)
        kl = _fetch_segment(symbol, str(cur.date()), str(seg_end.date()), index=(asset["type"] == "index"))
        for p in kl:
            try:
                rows.append({"date": p[0], "open": float(p[1]), "close": float(p[2]),
                             "high": float(p[3]), "low": float(p[4]), "volume": float(p[5])})
            except (ValueError, IndexError, TypeError):
                continue
        cur = seg_end + pd.Timedelta(days=1)
    if not rows:
        return None
    df = pd.DataFrame(rows).drop_duplicates(subset="date")
    df["date"] = pd.to_datetime(df["date"])
    return df.sort_values("date").reset_index(drop=True)


# ---------- 面板缓存（策略计算共用，TTL 短缓存） ----------

_panel_cache: dict = {"data": None, "at": 0.0}
_panel_lock = threading.Lock()
PANEL_TTL = 300  # 秒


def load_panel_from_db() -> tuple[dict[str, pd.DataFrame], pd.Series] | None:
    """组装 {name: DataFrame} 面板 + 沪深300 指数序列。

    优先读 DuckDB 本地仓库（可复现），仓库数据不足时回退 MySQL（原有逻辑）。
    带 5 分钟进程内缓存，返回深拷贝避免被调用方就地修改污染。
    """
    now = time.time()
    with _panel_lock:
        if _panel_cache["data"] is not None and now - _panel_cache["at"] < PANEL_TTL:
            prices, idx = _panel_cache["data"]
            return ({n: df.copy() for n, df in prices.items()}, idx.copy())

    def _assemble(read_prices):
        prices: dict[str, pd.DataFrame] = {}
        for name in ALL_POOL_NAMES + ["沪深300指数"]:
            code = _code_of(name)
            if not code:
                continue
            df = read_prices(code)
            if df is not None and len(df) > 0:
                prices[name] = df
        if len(prices) < 5:
            return None
        idx_df = prices.pop("沪深300指数", None)
        return prices, (idx_df["close"] if idx_df is not None else pd.Series(dtype=float))

    # 1) DuckDB 仓库优先
    try:
        from services.warehouse import get_momentum_prices
        result = _assemble(get_momentum_prices)
        if result is not None:
            with _panel_lock:
                _panel_cache["data"] = result
                _panel_cache["at"] = now
            return ({n: df.copy() for n, df in result[0].items()}, result[1].copy())
    except Exception as e:
        logger.warning("DuckDB 仓库读取失败，回退 MySQL: %s", e)

    # 2) MySQL 回退
    try:
        from services.momentum_db import load_prices
    except Exception as e:
        logger.warning("momentum_db 不可用: %s", e)
        return None
    result = _assemble(load_prices)
    if result is None:
        return None
    with _panel_lock:
        _panel_cache["data"] = result
        _panel_cache["at"] = now
    return ({n: df.copy() for n, df in result[0].items()}, result[1].copy())


def invalidate_panel_cache() -> None:
    with _panel_lock:
        _panel_cache["data"] = None
        _panel_cache["at"] = 0.0


def _code_of(name: str) -> str | None:
    for a in UNIVERSE:
        if a["name"] == name:
            return a["code"]
    return None


# ---------- 交易日历（近似：工作日） ----------

def next_weekday(d: pd.Timestamp) -> pd.Timestamp:
    """下一工作日（跳周末；法定节假日由信号执行人顺延）。"""
    nxt = d + pd.Timedelta(days=1)
    while nxt.weekday() >= 5:
        nxt += pd.Timedelta(days=1)
    return nxt
