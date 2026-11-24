# -*- coding: utf-8 -*-
"""
本地 MySQL 持久化 — 设置 / 信号日志 / 监控池（自建表，DB 不可用时自动回退文件）。

数据持久化分析结论：
- 设置（LLM/监控策略/用户）→ app_settings（键值 JSON，分节存储）
- 信号日志 → signals_journal（追加式，按 code+type+signal_time 去重）
- 监控池 → monitor_pool（每标的一行，保留手动增删）
- 资金流历史 → fund_flow_daily（已存在，东财数据缓存）
- 行情/新闻/ETF榜/B-S 标记等均为可重算的短期缓存，不入库
"""
from __future__ import annotations

import json
import logging
import threading
import time
from typing import Any

import pymysql

from config import DB_ENABLED, DB_HOST, DB_NAME, DB_PASSWORD, DB_PORT, DB_USER

logger = logging.getLogger(__name__)

_schema_ready = False
_schema_failed_at = 0.0
_SCHEMA_RETRY_COOLDOWN = 60.0   # 建表失败后的重试冷却（秒）
_lock = threading.Lock()

# 线程局部连接复用。
# 旧实现每次调用都新建连接；而 pymysql 的 `with Connection` 退出时只 commit/rollback
# **不会 close**，连接要等 GC 才回收 —— 在 56 个调用点 + 调度器每 5 秒轮询下会持续
# 产生连接 churn，并逼近容器 max-connections=50 的上限。
# 改为线程局部复用 + ping 探活：每次省掉一次 TCP + 认证握手，且能自动从服务端断连恢复。
_local = threading.local()

_SCHEMA_SQL = [
    """
    CREATE TABLE IF NOT EXISTS app_settings (
      section VARCHAR(40) NOT NULL PRIMARY KEY COMMENT '配置分组: llm/monitor/users',
      payload JSON NULL COMMENT '配置 JSON',
      updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
    """
    CREATE TABLE IF NOT EXISTS signals_journal (
      id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
      code VARCHAR(12) NOT NULL,
      name VARCHAR(50) DEFAULT NULL,
      signal_type VARCHAR(30) NOT NULL,
      signal_time VARCHAR(30) DEFAULT NULL,
      created_at VARCHAR(30) DEFAULT NULL,
      payload JSON NULL,
      UNIQUE KEY uk_code_type_time (code, signal_type, signal_time),
      KEY idx_signal_type (signal_type),
      KEY idx_created (created_at)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
    """
    CREATE TABLE IF NOT EXISTS monitor_pool (
      code VARCHAR(12) NOT NULL PRIMARY KEY,
      name VARCHAR(50) DEFAULT NULL,
      score INT DEFAULT 0,
      sources JSON NULL,
      asset VARCHAR(10) DEFAULT 'stock',
      updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
    """
    CREATE TABLE IF NOT EXISTS strategy_stats (
      code VARCHAR(12) NOT NULL PRIMARY KEY,
      name VARCHAR(50) DEFAULT NULL,
      payload JSON NULL COMMENT '回测+点位完整结果',
      updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
]


def _connect() -> pymysql.Connection:
    """返回线程内复用的连接；连接失效时自动重连。

    保留 `with _connect() as conn:` 的调用写法（pymysql 的上下文管理器退出时会
    commit/rollback，但不会关闭连接 —— 这正是可复用的前提）。
    """
    conn = getattr(_local, "conn", None)
    if conn is not None:
        try:
            conn.ping(reconnect=True)
            return conn
        except Exception:
            try:
                conn.close()
            except Exception:
                pass
            _local.conn = None
    conn = pymysql.connect(
        host=DB_HOST, port=DB_PORT, user=DB_USER, password=DB_PASSWORD,
        database=DB_NAME, charset="utf8mb4", connect_timeout=5,
        cursorclass=pymysql.cursors.DictCursor,
    )
    _local.conn = conn
    return conn


def ensure_schema() -> bool:
    """幂等建表；失败或数据库未启用时返回 False（上层回退文件存储）。

    所有读/写函数都以此为前置判断，因此 DB_ENABLED=false 在这里短路即可全局生效。
    旧实现从不读 DB_ENABLED —— 关闭数据库后仍会每次尝试连接，在本地无 MySQL 的
    环境下每次都要白等 connect_timeout(5s) 才回退。
    """
    global _schema_ready, _schema_failed_at
    if not DB_ENABLED:
        return False
    if _schema_ready:
        return True
    # 失败冷却：MySQL 不可用时，旧实现会在每次调用都重连并白等 connect_timeout。
    if time.time() - _schema_failed_at < _SCHEMA_RETRY_COOLDOWN:
        return False
    with _lock:
        if _schema_ready:
            return True
        if time.time() - _schema_failed_at < _SCHEMA_RETRY_COOLDOWN:
            return False
        try:
            with _connect() as conn:
                with conn.cursor() as cur:
                    for sql in _SCHEMA_SQL:
                        cur.execute(sql)
                conn.commit()
            _schema_ready = True
            return True
        except Exception as e:
            _schema_failed_at = time.time()
            logger.warning("数据库建表失败（%ss 内不再重试，继续使用文件存储）: %s",
                           _SCHEMA_RETRY_COOLDOWN, e)
            return False


# ---------- 设置 ----------

def load_settings_db() -> dict[str, Any] | None:
    """读取设置（按分节）。返回 None 表示数据库不可用/无数据。"""
    if not ensure_schema():
        return None
    try:
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT section, payload FROM app_settings")
                rows = cur.fetchall() or []
        out: dict[str, Any] = {}
        for r in rows:
            try:
                out[r["section"]] = json.loads(r["payload"])
            except (TypeError, ValueError):
                continue
        return out or None
    except Exception as e:
        logger.debug("读取设置失败: %s", e)
        return None


def save_settings_db(data: dict[str, Any]) -> bool:
    """保存设置（llm/monitor/users 分节 upsert）。"""
    if not ensure_schema():
        return False
    try:
        with _lock:
            with _connect() as conn:
                with conn.cursor() as cur:
                    for section in ("llm", "monitor", "users", "review_prompts"):
                        if section in data:
                            cur.execute(
                                "INSERT INTO app_settings(section,payload) VALUES(%s,%s) "
                                "ON DUPLICATE KEY UPDATE payload=VALUES(payload)",
                                (section, json.dumps(data[section], ensure_ascii=False)),
                            )
                conn.commit()
        return True
    except Exception as e:
        logger.warning("保存设置失败（已保留文件副本）: %s", e)
        return False


# ---------- 信号日志 ----------

def load_signals_db() -> list[dict[str, Any]] | None:
    """读取最近信号（最多 500 条，新→旧）。返回 None 表示数据库不可用。"""
    if not ensure_schema():
        return None
    try:
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT payload FROM signals_journal ORDER BY id DESC LIMIT 500"
                )
                rows = cur.fetchall() or []
        out = []
        for r in rows:
            try:
                out.append(json.loads(r["payload"]))
            except (TypeError, ValueError):
                continue
        return out or None
    except Exception as e:
        logger.debug("读取信号日志失败: %s", e)
        return None


def add_signal_db(record: dict[str, Any]) -> bool:
    """追加一条信号（按 code+type+signal_time 唯一键去重）。"""
    if not ensure_schema():
        return False
    try:
        with _lock:
            with _connect() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "INSERT IGNORE INTO signals_journal(code,name,signal_type,signal_time,created_at,payload) "
                        "VALUES(%s,%s,%s,%s,%s,%s)",
                        (
                            record.get("code", ""),
                            record.get("name", ""),
                            record.get("signal_type", ""),
                            record.get("signal_time", ""),
                            record.get("created_at", ""),
                            json.dumps(record, ensure_ascii=False),
                        ),
                    )
                conn.commit()
        return True
    except Exception as e:
        logger.debug("写入信号日志失败: %s", e)
        return False


def clear_signals_db() -> int:
    """清空信号日志，返回删除条数。"""
    if not ensure_schema():
        return 0
    try:
        with _lock:
            with _connect() as conn:
                with conn.cursor() as cur:
                    cur.execute("DELETE FROM signals_journal")
                    affected = cur.rowcount
                conn.commit()
        return affected
    except Exception as e:
        logger.warning("清空信号日志失败: %s", e)
        return 0


# ---------- 策略统计（strategy_stats） ----------

def save_strategy_stats_db(record: dict[str, Any]) -> bool:
    """按 code upsert 策略统计。"""
    if not ensure_schema():
        return False
    try:
        with _lock:
            with _connect() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "INSERT INTO strategy_stats(code,name,payload) VALUES(%s,%s,%s) "
                        "ON DUPLICATE KEY UPDATE name=VALUES(name), payload=VALUES(payload)",
                        (record.get("code", ""), record.get("name", ""),
                         json.dumps(record, ensure_ascii=False)),
                    )
                conn.commit()
        return True
    except Exception as e:
        logger.warning("写入策略统计失败: %s", e)
        return False


def list_strategy_stats_db() -> list[dict[str, Any]] | None:
    """读取全部策略统计（新→旧）。返回 None 表示数据库不可用。"""
    if not ensure_schema():
        return None
    try:
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT code, name, payload, updated_at FROM strategy_stats "
                    "ORDER BY updated_at DESC"
                )
                rows = cur.fetchall() or []
        out = []
        for r in rows:
            try:
                payload = json.loads(r["payload"])
            except (TypeError, ValueError):
                payload = {}
            payload.setdefault("code", r["code"])
            payload.setdefault("name", r.get("name") or r["code"])
            payload.setdefault("updated_at", str(r.get("updated_at") or ""))
            out.append(payload)
        return out or None
    except Exception as e:
        logger.debug("读取策略统计失败: %s", e)
        return None


def get_strategy_stats_db(code: str) -> dict[str, Any] | None:
    """读取单条完整统计。"""
    if not ensure_schema():
        return None
    try:
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT code, name, payload, updated_at FROM strategy_stats WHERE code=%s",
                    (code,),
                )
                r = cur.fetchone()
        if not r:
            return None
        try:
            payload = json.loads(r["payload"])
        except (TypeError, ValueError):
            payload = {}
        payload.setdefault("code", r["code"])
        payload.setdefault("name", r.get("name") or r["code"])
        payload.setdefault("updated_at", str(r.get("updated_at") or ""))
        return payload
    except Exception as e:
        logger.debug("读取单条策略统计失败: %s", e)
        return None


def delete_strategy_stats_db(code: str) -> bool:
    if not ensure_schema():
        return False
    try:
        with _lock:
            with _connect() as conn:
                with conn.cursor() as cur:
                    cur.execute("DELETE FROM strategy_stats WHERE code=%s", (code,))
                conn.commit()
        return True
    except Exception as e:
        logger.debug("删除策略统计失败: %s", e)
        return False


def clear_strategy_stats_db() -> int:
    if not ensure_schema():
        return 0
    try:
        with _lock:
            with _connect() as conn:
                with conn.cursor() as cur:
                    cur.execute("DELETE FROM strategy_stats")
                    affected = cur.rowcount
                conn.commit()
        return affected
    except Exception as e:
        logger.debug("清空策略统计失败: %s", e)
        return 0


# ---------- 监控池 ----------

def load_pool_db() -> dict[str, Any] | None:
    """读取监控池。返回 None 表示数据库不可用/无数据。"""
    if not ensure_schema():
        return None
    try:
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT code,name,score,sources,asset FROM monitor_pool "
                    "ORDER BY score DESC, code DESC"
                )
                rows = cur.fetchall() or []
        stocks = []
        for r in rows:
            try:
                src = json.loads(r["sources"]) if r.get("sources") else []
            except (TypeError, ValueError):
                src = []
            stocks.append({
                "code": r["code"],
                "name": r["name"] or r["code"],
                "score": r["score"] or 0,
                "sources": src,
                "asset": r["asset"] or "stock",
            })
        return {
            "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "count": len(stocks),
            "stocks": stocks,
        } if stocks else None
    except Exception as e:
        logger.debug("读取监控池失败: %s", e)
        return None


def save_pool_db(pool: dict[str, Any]) -> bool:
    """整池覆盖写入（先清后插）。"""
    if not ensure_schema():
        return False
    stocks = pool.get("stocks") or []
    try:
        with _lock:
            with _connect() as conn:
                with conn.cursor() as cur:
                    cur.execute("DELETE FROM monitor_pool")
                    if stocks:
                        cur.executemany(
                            "INSERT INTO monitor_pool(code,name,score,sources,asset) VALUES(%s,%s,%s,%s,%s)",
                            [
                                (s.get("code", ""), s.get("name", ""), int(s.get("score") or 0),
                                 json.dumps(s.get("sources") or [], ensure_ascii=False),
                                 s.get("asset") or "stock")
                                for s in stocks
                            ],
                        )
                conn.commit()
        return True
    except Exception as e:
        logger.warning("保存监控池失败（已保留文件副本）: %s", e)
        return False
