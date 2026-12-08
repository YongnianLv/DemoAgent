# -*- coding: utf-8 -*-
"""本地数据仓库（DuckDB）—— 历史日K + 资金流的可复现快照。

设计目标：
1. 回测读同一份历史数据，而不是每次现抓（现抓 = 结果不可复现，且被限速拖垮）。
2. 单文件、无服务、可跨请求复用，适合个人/单机部署。
3. 数据按 `source` 分列，明确区分不同来源/复权口径：
   - 共振策略：新浪日K（source="sina"）+ 东财资金流（source="eastmoney"）
   - 动量轮动：腾讯前复权日K（source="tencent_fq"）

注意：共振用新浪日K（不复权）、动量用腾讯前复权，两者口径本就不同，各自回测
读各自 source，不互相污染；同一回测多次运行则完全一致（可复现）。
"""
from __future__ import annotations

import logging
from typing import Any

import duckdb

from config import DATA_DIR

logger = logging.getLogger(__name__)

WAREHOUSE_FILE = DATA_DIR / "warehouse.duckdb"

_SCHEMA_SQL = [
    """
    CREATE TABLE IF NOT EXISTS kline_daily (
      code   VARCHAR,
      date   VARCHAR,
      open   DOUBLE,
      high   DOUBLE,
      low    DOUBLE,
      close  DOUBLE,
      volume DOUBLE,
      source VARCHAR,
      PRIMARY KEY (code, date, source)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS fund_flow_daily (
      code        VARCHAR,
      date        VARCHAR,
      main_net_yi DOUBLE,
      main_ratio  DOUBLE,
      close       DOUBLE,
      change_pct  DOUBLE,
      source      VARCHAR,
      PRIMARY KEY (code, date, source)
    )
    """,
]


def _connect() -> duckdb.DuckDBPyConnection:
    WAREHOUSE_FILE.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(WAREHOUSE_FILE))
    for sql in _SCHEMA_SQL:
        con.execute(sql)
    return con


# ---------------------------------------------------------------------------
# 写入
# ---------------------------------------------------------------------------

def _row_date(r: dict[str, Any]) -> str:
    return str(r.get("date") or r.get("timestamp") or "")[:10]


def upsert_klines(code: str, rows: list[dict[str, Any]], source: str) -> int:
    """写入日K（冲突覆盖）。rows 含 open/high/low/close/volume + date 或 timestamp。"""
    code = str(code).strip()
    if not rows:
        return 0
    recs = []
    for r in rows:
        try:
            recs.append((
                code, _row_date(r),
                float(r.get("open") or 0), float(r.get("high") or 0),
                float(r.get("low") or 0), float(r.get("close") or 0),
                float(r.get("volume") or 0), source,
            ))
        except (TypeError, ValueError):
            continue
    if not recs:
        return 0
    with _connect() as con:
        con.executemany(
            "INSERT OR REPLACE INTO kline_daily VALUES (?,?,?,?,?,?,?,?)", recs)
    return len(recs)


def upsert_fund_flows(code: str, rows: list[dict[str, Any]], source: str) -> int:
    """写入资金流历史（冲突覆盖）。rows 含 date/main_net_yi/main_ratio/close/change_pct。"""
    code = str(code).strip()
    if not rows:
        return 0
    recs = []
    for r in rows:
        try:
            recs.append((
                code, str(r.get("date") or "")[:10],
                float(r.get("main_net_yi") if r.get("main_net_yi") is not None else 0),
                float(r.get("main_ratio") if r.get("main_ratio") is not None else 0),
                float(r.get("close") if r.get("close") is not None else 0),
                float(r.get("change_pct") if r.get("change_pct") is not None else 0),
                source,
            ))
        except (TypeError, ValueError):
            continue
    if not recs:
        return 0
    with _connect() as con:
        con.executemany(
            "INSERT OR REPLACE INTO fund_flow_daily VALUES (?,?,?,?,?,?,?)", recs)
    return len(recs)


# ---------------------------------------------------------------------------
# 读取（返回与策略/回测完全一致的 list-of-dicts 结构）
# ---------------------------------------------------------------------------

def get_klines(code: str, source: str = "sina", limit: int | None = None) -> list[dict[str, Any]]:
    """读日K，升序，返回 [{timestamp, open, high, low, close, volume}]。"""
    sql = "SELECT date, open, high, low, close, volume FROM kline_daily WHERE code=? AND source=? ORDER BY date"
    args: list[Any] = [str(code), source]
    if limit:
        sql = ("SELECT * FROM (SELECT date, open, high, low, close, volume FROM kline_daily "
               "WHERE code=? AND source=? ORDER BY date DESC LIMIT ?) ORDER BY date")
        args.append(limit)
    with _connect() as con:
        rows = con.execute(sql, args).fetchall()
    return [
        {"timestamp": r[0], "open": float(r[1]), "high": float(r[2]),
         "low": float(r[3]), "close": float(r[4]), "volume": float(r[5])}
        for r in rows
    ]


def get_fund_flows(code: str, source: str = "eastmoney") -> list[dict[str, Any]]:
    """读资金流历史，升序，返回 [{date, main_net_yi, main_ratio, close, change_pct}]。"""
    with _connect() as con:
        rows = con.execute(
            "SELECT date, main_net_yi, main_ratio, close, change_pct "
            "FROM fund_flow_daily WHERE code=? AND source=? ORDER BY date",
            [str(code), source],
        ).fetchall()
    return [
        {"date": r[0], "main_net_yi": float(r[1]), "main_ratio": float(r[2]),
         "close": float(r[3]), "change_pct": float(r[4])}
        for r in rows
    ]


def get_momentum_prices(code: str, source: str = "tencent_fq"):
    """读动量日线为 DataFrame（index=date），与 momentum_db.load_prices 同构。"""
    import pandas as pd

    with _connect() as con:
        rows = con.execute(
            "SELECT date, open, high, low, close, volume FROM kline_daily "
            "WHERE code=? AND source=? ORDER BY date",
            [str(code), source],
        ).fetchall()
    if not rows:
        return None
    df = pd.DataFrame(rows, columns=["date", "open", "high", "low", "close", "volume"])
    for c in ("open", "high", "low", "close", "volume"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df["date"] = pd.to_datetime(df["date"])
    return df.set_index("date").sort_index()


# ---------------------------------------------------------------------------
# 同步
# ---------------------------------------------------------------------------

def sync_resonance(code: str, kline_source: str = "sina",
                   flow_source: str = "eastmoney", limit: int = 500) -> dict[str, int]:
    """拉取共振所需的日K + 资金流并入库。返回 {kline: n, flow: n}。"""
    from data_sources.fund_flow import get_fund_flow
    from data_sources.kline import fetch_klines

    code = str(code).strip()
    kline_n = 0
    flow_n = 0
    try:
        rows = fetch_klines(code, scale=240, limit=limit)
        kline_n = upsert_klines(code, rows, kline_source)
    except Exception as e:
        logger.warning("仓库同步日K失败 %s: %s", code, e)
    try:
        flow = get_fund_flow(code) or {}
        flow_n = upsert_fund_flows(code, flow.get("history") or [], flow_source)
    except Exception as e:
        logger.warning("仓库同步资金流失败 %s: %s", code, e)
    return {"kline": kline_n, "flow": flow_n}


def sync_momentum(code: str, name: str = "", source: str = "tencent_fq") -> int:
    """拉取动量所需的前复权日线并入库。asset 为 {market, code, type}。"""
    from data_sources.momentum import UNIVERSE, fetch_daily_history

    asset = next((a for a in UNIVERSE if a["code"] == str(code)), None)
    if asset is None:
        logger.warning("仓库同步动量失败：%s 不在 UNIVERSE", code)
        return 0
    df = fetch_daily_history(asset, full=True)
    if df is None or df.empty:
        return 0
    rows = [{"date": str(r["date"].date()), "open": r["open"], "high": r["high"],
             "low": r["low"], "close": r["close"], "volume": r["volume"]}
            for _, r in df.iterrows()]
    return upsert_klines(code, rows, source)


def sync_momentum_universe(source: str = "tencent_fq") -> dict[str, int]:
    """同步全部动量标的池（可复现回测前调用一次）。"""
    from data_sources.momentum import UNIVERSE

    out: dict[str, int] = {}
    for asset in UNIVERSE:
        try:
            out[asset["code"]] = sync_momentum(asset["code"], asset["name"], source)
        except Exception as e:
            logger.warning("仓库同步动量失败 %s: %s", asset["code"], e)
            out[asset["code"]] = 0
    return out


# ---------------------------------------------------------------------------
# 状态
# ---------------------------------------------------------------------------

def counts() -> dict[str, Any]:
    """仓库行数概览（自检/状态展示用）。"""
    with _connect() as con:
        k = con.execute("SELECT COUNT(*) FROM kline_daily").fetchone()[0]
        f = con.execute("SELECT COUNT(*) FROM fund_flow_daily").fetchone()[0]
        ks = con.execute(
            "SELECT source, COUNT(*) FROM kline_daily GROUP BY source ORDER BY source").fetchall()
        fs = con.execute(
            "SELECT source, COUNT(*) FROM fund_flow_daily GROUP BY source ORDER BY source").fetchall()
    return {
        "kline_rows": int(k), "fund_flow_rows": int(f),
        "kline_by_source": {r[0]: int(r[1]) for r in ks},
        "fund_flow_by_source": {r[0]: int(r[1]) for r in fs},
    }
