# -*- coding: utf-8 -*-
"""
资金流向本地 MySQL 缓存 — 每日明细持久化。

背景：东方财富 push2his 资金流接口并非所有时段都提供查询（且对本机 IP 会间歇限速），
因此把每次查询到的明细写入本地 MySQL，下次优先从数据库读取，减少对公网依赖。

数据库：127.0.0.1:3308 / root / root，库 stock，表 fund_flow_daily。
建表 SQL 见文档（用户侧执行）。
"""
from __future__ import annotations

import logging
import time
from typing import Any

import pymysql

logger = logging.getLogger(__name__)

# MySQL 连接配置（来自 config.py / .env，可覆盖）
from config import DB_HOST, DB_NAME, DB_PASSWORD, DB_PORT, DB_USER
DB_TABLE = "fund_flow_daily"

# 缓存内全局记录（避免高频查询重复打库）
_query_cache: dict[str, tuple[float, list[dict[str, Any]]]] = {}
_QUERY_CACHE_TTL = 120  # 数据库读取结果缓存 2 分钟

# 写库串行锁
import threading
_write_lock = threading.Lock()

# 单标的读取行数上限（按 trade_date 倒序取最近 N 天）。
# 必须 ≥ 前端最大消费量：明细表「全部(500)」与图表 1y(365) 均按 500 消费，
# 故取 500。显式 LIMIT 可避免随年月累积全表扫描 + 返回上万行（原先无 LIMIT）。
LOAD_LIMIT = 500


def _connect() -> pymysql.Connection:
    """建立 MySQL 连接。"""
    return pymysql.connect(
        host=DB_HOST, port=DB_PORT, user=DB_USER, password=DB_PASSWORD,
        database=DB_NAME, charset="utf8mb4", connect_timeout=5,
        cursorclass=pymysql.cursors.DictCursor,
    )


def db_available() -> bool:
    """探测数据库是否可用（失败返回 False，不影响主流程）。"""
    try:
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
                cur.fetchone()
        return True
    except Exception as e:
        logger.debug("MySQL 不可用: %s", e)
        return False


def load_history(code: str, limit: int = LOAD_LIMIT) -> list[dict[str, Any]] | None:
    """从数据库读取某标的资金流明细（按日期倒序，最新在前，最多 limit 行）。

    返回 None 表示无数据或数据库不可用；否则返回记录列表。
    limit<=0 表示不限制（仅调试用）。
    """
    code = str(code).strip()
    now = time.time()
    hit = _query_cache.get(code)
    if hit and now - hit[0] < _QUERY_CACHE_TTL:
        return hit[1] if hit[1] is not None else None

    rows: list[dict[str, Any]] | None = None
    limit_sql = f" LIMIT {int(limit)}" if limit and int(limit) > 0 else ""
    try:
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"SELECT trade_date, name, close, change_pct, main_net_yi, main_ratio, "
                    f"super_net_wan, super_ratio, big_net_yi, big_ratio, "
                    f"mid_net_wan, mid_ratio, small_net_wan, small_ratio "
                    f"FROM `{DB_TABLE}` WHERE code=%s ORDER BY trade_date DESC{limit_sql}",
                    (code,),
                )
                rows = cur.fetchall() or []
    except Exception as e:
        logger.warning("读取资金流缓存失败(code=%s): %s", code, e)
        rows = None

    _query_cache[code] = (now, rows)
    return rows if rows is not None else None


def _fmt_date(v: Any) -> str | None:
    """MySQL DATE/DATETIME → 'YYYY-MM-DD' 字符串。

    重要：Flask 的 jsonify 默认用 http_date() 把 date/datetime 序列化成 RFC1123
    （形如 "Wed, 16 Sep 2026 00:00:00 GMT"），既冗长难读，又无法与按 'YYYY-MM-DD'
    生成的信号字典键对齐。这里统一归一化为字符串。
    """
    if v is None:
        return None
    if hasattr(v, "strftime"):
        return v.strftime("%Y-%m-%d")
    s = str(v)
    return s[:10] if len(s) >= 10 else s


def _row_to_record(row: dict[str, Any]) -> dict[str, Any]:
    """数据库行 → 与 fund_flow history 一致的结构。"""
    def _r(v, dp):
        if v is None:
            return None
        try:
            return round(float(v), dp)
        except (TypeError, ValueError):
            return None

    return {
        "date": _fmt_date(row["trade_date"]),
        "name": row.get("name"),
        "close": _r(row["close"], 4),
        "change_pct": _r(row["change_pct"], 3),
        "main_net_yi": _r(row["main_net_yi"], 6),
        "main_ratio": _r(row["main_ratio"], 3),
        "super_net_wan": _r(row["super_net_wan"], 4),
        "super_ratio": _r(row["super_ratio"], 3),
        "big_net_yi": _r(row["big_net_yi"], 6),
        "big_ratio": _r(row["big_ratio"], 3),
        "mid_net_wan": _r(row["mid_net_wan"], 4),
        "mid_ratio": _r(row["mid_ratio"], 3),
        "small_net_wan": _r(row["small_net_wan"], 4),
        "small_ratio": _r(row["small_ratio"], 3),
    }


def load_history_records(code: str) -> list[dict[str, Any]] | None:
    """读取并转换为标准 history 结构。"""
    rows = load_history(code)
    if rows is None:
        return None
    return [_row_to_record(r) for r in rows]


def save_history(code: str, name: str, is_etf: bool, history: list[dict[str, Any]],
                 source: str = "push2his") -> int:
    """把查询到的明细批量 upsert 入库。返回写入行数。

    history 顺序任意（自动按 trade_date 去重覆盖）。
    """
    if not history:
        return 0
    code = str(code).strip()
    is_etf_int = 1 if is_etf else 0
    sql = (
        f"INSERT INTO `{DB_TABLE}` "
        f"(code, trade_date, name, is_etf, close, change_pct, main_net_yi, main_ratio, "
        f"super_net_wan, super_ratio, big_net_yi, big_ratio, mid_net_wan, mid_ratio, "
        f"small_net_wan, small_ratio, source) "
        f"VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) "
        f"ON DUPLICATE KEY UPDATE "
        f"name=VALUES(name), is_etf=VALUES(is_etf), close=VALUES(close), "
        f"change_pct=VALUES(change_pct), main_net_yi=VALUES(main_net_yi), "
        f"main_ratio=VALUES(main_ratio), super_net_wan=VALUES(super_net_wan), "
        f"super_ratio=VALUES(super_ratio), big_net_yi=VALUES(big_net_yi), "
        f"big_ratio=VALUES(big_ratio), mid_net_wan=VALUES(mid_net_wan), "
        f"mid_ratio=VALUES(mid_ratio), small_net_wan=VALUES(small_net_wan), "
        f"small_ratio=VALUES(small_ratio), source=VALUES(source), updated_at=CURRENT_TIMESTAMP"
    )
    rows = []
    for h in history:
        rows.append((
            code,
            str(h.get("date", "")),
            name,
            is_etf_int,
            h.get("close"), h.get("change_pct"),
            h.get("main_net_yi"), h.get("main_ratio"),
            h.get("super_net_wan"), h.get("super_ratio"),
            h.get("big_net_yi"), h.get("big_ratio"),
            h.get("mid_net_wan"), h.get("mid_ratio"),
            h.get("small_net_wan"), h.get("small_ratio"),
            source,
        ))
    try:
        with _write_lock:
            with _connect() as conn:
                with conn.cursor() as cur:
                    cur.executemany(sql, rows)
                conn.commit()
        # 使查询缓存失效
        _query_cache.pop(code, None)
        return len(rows)
    except Exception as e:
        logger.warning("写入资金流缓存失败(code=%s): %s", code, e)
        return 0
