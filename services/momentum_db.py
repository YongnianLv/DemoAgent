# -*- coding: utf-8 -*-
"""
动量轮动 MySQL 持久化 — 标的池 / 日线 / 信号 / 回测记录。

与 services/db.py 的分工：
  db.py          —— 设置 / 信号日志 / 监控池 / 资金流（通用表）
  momentum_db.py —— 动量轮动专有表（日线缓存、轮动信号、回测结果）

表结构同样写入 deploy/initdb/01-schema.sql（卷首次初始化时预建），
这里幂等建表兜底，DB 不可用时接口降级（回测/信号不可用，页面给出提示）。
复用 db.py 的线程局部连接复用机制（_connect / ensure 已处理探活与冷却）。
"""
from __future__ import annotations

import json
import logging
from typing import Any

import pandas as pd

from services.db import _connect, ensure_schema

logger = logging.getLogger(__name__)

_SCHEMA_SQL = [
    """
    CREATE TABLE IF NOT EXISTS momentum_daily (
      code      VARCHAR(12) NOT NULL COMMENT '标的代码(去市场前缀)',
      name      VARCHAR(50) DEFAULT NULL,
      trade_date DATE       NOT NULL COMMENT '交易日',
      open      DECIMAL(20,6) DEFAULT NULL,
      high      DECIMAL(20,6) DEFAULT NULL,
      low       DECIMAL(20,6) DEFAULT NULL,
      close     DECIMAL(20,6) DEFAULT NULL,
      volume    DECIMAL(20,4) DEFAULT NULL,
      PRIMARY KEY (code, trade_date),
      KEY idx_trade_date (trade_date)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='动量轮动标的日线(前复权)'
    """,
    """
    CREATE TABLE IF NOT EXISTS momentum_signals (
      id           BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
      strategy_id  VARCHAR(20) NOT NULL COMMENT 's1走天涯/s2三层/s3WLS',
      signal_date  DATE    NOT NULL COMMENT '信号日(收盘后)',
      execute_date DATE    NOT NULL COMMENT '执行日(次日开盘)',
      weights      JSON    NOT NULL COMMENT '目标持仓 {名称:权重}',
      reasons      TEXT    DEFAULT NULL COMMENT '触发原因',
      created_at   DATETIME DEFAULT CURRENT_TIMESTAMP,
      UNIQUE KEY uk_strategy_date (strategy_id, signal_date),
      KEY idx_strategy (strategy_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='动量轮动调仓信号'
    """,
    """
    CREATE TABLE IF NOT EXISTS momentum_backtests (
      id          BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
      strategy_id VARCHAR(20) NOT NULL,
      params      JSON    DEFAULT NULL COMMENT '区间/费率等输入',
      result      JSON    NOT NULL COMMENT '指标/年度收益/净值',
      created_at  DATETIME DEFAULT CURRENT_TIMESTAMP,
      KEY idx_strategy (strategy_id, created_at)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='动量轮动回测记录'
    """,
]

_schema_ready = False


def _ensure() -> bool:
    """幂等建表（复用 db.py 的连接与冷却逻辑）。

    单条失败不中断其余建表：momentum_daily 与通用表无外键依赖，
    逐条执行可避免一条 COMMENT/语法问题拖垮全部表。
    """
    global _schema_ready
    if not ensure_schema():
        return False
    if _schema_ready:
        return True
    ok_any = False
    last_err = None
    for sql in _SCHEMA_SQL:
        try:
            # 注意: commit 必须在 with conn 块内 —— pymysql 的上下文管理器
            # 退出时只 rollback 不关闭, 块外再 commit 会报 InterfaceError(0,'')
            with _connect() as conn:
                with conn.cursor() as cur:
                    cur.execute(sql)
                conn.commit()
            ok_any = True
        except Exception as e:
            last_err = e
            logger.warning("momentum 单表创建失败: %s", e)
    _schema_ready = ok_any
    if not ok_any and last_err is not None:
        logger.warning("momentum 全部建表失败: %s", last_err)
    return ok_any


def upsert_daily(df: pd.DataFrame, code: str, name: str = "") -> int:
    """批量写日线（冲突覆盖）。返回写入行数；DB 不可用返回 -1。"""
    if df is None or len(df) == 0:
        return 0
    if not _ensure():
        return -1
    rows = []
    for _, r in df.iterrows():
        rows.append((code, name, r["date"].strftime("%Y-%m-%d"),
                     float(r["open"]), float(r["high"]), float(r["low"]),
                     float(r["close"]), float(r["volume"])))
    try:
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.executemany(
                    """INSERT INTO momentum_daily(code,name,trade_date,open,high,low,close,volume)
                       VALUES(%s,%s,%s,%s,%s,%s,%s,%s)
                       ON DUPLICATE KEY UPDATE name=VALUES(name), open=VALUES(open),
                       high=VALUES(high), low=VALUES(low), close=VALUES(close), volume=VALUES(volume)""",
                    rows)
            conn.commit()
        return len(rows)
    except Exception as e:
        logger.warning("momentum_daily 写入失败 %s: %s", code, e)
        return -1


def load_prices(code: str) -> pd.DataFrame | None:
    """读单标的全部日线，返回 index=date 的 DataFrame；无数据返回 None。"""
    if not _ensure():
        return None
    try:
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT trade_date, open, high, low, close, volume FROM momentum_daily "
                    "WHERE code=%s ORDER BY trade_date", (code,))
                rows = cur.fetchall()
    except Exception as e:
        logger.warning("momentum_daily 读取失败 %s: %s", code, e)
        return None
    if not rows:
        return None
    df = pd.DataFrame(rows)
    df.columns = ["date", "open", "high", "low", "close", "volume"]
    for c in ("open", "high", "low", "close", "volume"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df["date"] = pd.to_datetime(df["date"])
    return df.set_index("date").sort_index()


def daily_row_count() -> int:
    """日线总行数（页面数据状态展示用）。"""
    if not _ensure():
        return -1
    try:
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) AS n FROM momentum_daily")
                return int(cur.fetchone()["n"])
    except Exception:
        return -1


def last_daily_date() -> str:
    """日线最新日期（YYYY-MM-DD，判断是否需要同步）。"""
    if not _ensure():
        return ""
    try:
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT MAX(trade_date) AS d FROM momentum_daily")
                v = cur.fetchone()["d"]
                return str(v) if v else ""
    except Exception:
        return ""


def save_signal(strategy_id: str, signal_date: str, execute_date: str,
                weights: dict, reasons: str) -> bool:
    """写入一条调仓信号（同策略同信号日去重覆盖）。"""
    if not _ensure():
        return False
    try:
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """INSERT INTO momentum_signals(strategy_id, signal_date, execute_date, weights, reasons)
                       VALUES(%s,%s,%s,%s,%s)
                       ON DUPLICATE KEY UPDATE execute_date=VALUES(execute_date),
                       weights=VALUES(weights), reasons=VALUES(reasons)""",
                    (strategy_id, signal_date, execute_date,
                     json.dumps(weights, ensure_ascii=False), reasons))
            conn.commit()
        return True
    except Exception as e:
        logger.warning("momentum_signals 写入失败: %s", e)
        return False


def latest_signals(strategy_id: str, limit: int = 30) -> list[dict[str, Any]]:
    """按信号日倒序读历史信号。"""
    if not _ensure():
        return []
    try:
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT strategy_id, signal_date, execute_date, weights, reasons, created_at "
                    "FROM momentum_signals WHERE strategy_id=%s "
                    "ORDER BY signal_date DESC LIMIT %s", (strategy_id, limit))
                rows = cur.fetchall()
    except Exception as e:
        logger.warning("momentum_signals 读取失败: %s", e)
        return []
    out = []
    for r in rows:
        w = r.get("weights")
        try:
            w = json.loads(w) if isinstance(w, str) else (w or {})
        except Exception:
            w = {}
        out.append({
            "strategy_id": r["strategy_id"],
            "signal_date": str(r["signal_date"]),
            "execute_date": str(r["execute_date"]),
            "weights": w,
            "reasons": r.get("reasons") or "",
            "created_at": str(r.get("created_at") or ""),
        })
    return out


def save_backtest(strategy_id: str, params: dict, result: dict) -> bool:
    if not _ensure():
        return False
    try:
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO momentum_backtests(strategy_id, params, result) VALUES(%s,%s,%s)",
                    (strategy_id, json.dumps(params, ensure_ascii=False),
                     json.dumps(result, ensure_ascii=False)))
            conn.commit()
        return True
    except Exception as e:
        logger.warning("momentum_backtests 写入失败: %s", e)
        return False
