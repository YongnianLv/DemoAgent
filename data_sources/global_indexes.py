# -*- coding: utf-8 -*-
"""
全球指数数据源 — 新浪外盘指数（稳定，含韩国 KOSPI）+ 东方财富补充。
覆盖：恒生指数、恒生科技、韩国KOSPI、纳斯达克、道琼斯、标普500、日经225。
"""
from __future__ import annotations

import logging
import time
from typing import Any

from data_sources.http import get, get_json
# 东财/新浪在无数据时返回字符串 "-"，直接用 float() 会抛 ValueError，
# 用作名称时又会把 "-" 当成有效值显示出来。统一走共享归一化
# （详见 data_sources/numeric.py）。
from data_sources.numeric import to_float as _num, is_missing as _missing

logger = logging.getLogger(__name__)

SINA_INDEX_URL = "https://hq.sinajs.cn/list={symbols}"
SINA_HEADERS = {"Referer": "https://finance.sina.com.cn"}

# 新浪代码 → 显示名（新浪自身返回名称，这里仅兜底）
# b_KOSPI = 韩国 KOSPI（新浪外盘代码，已验证可用）
SINA_CODES = ["hkHSI", "hkHSTECH", "gb_ixic", "gb_dji", "gb_inx", "b_KOSPI"]

# 东财补充指数（新浪失败时兜底）：secid → 显示名
EM_INDEXES = {"100.KOSPI": "韩国KOSPI"}

_cache: list[dict[str, Any]] = []
_cache_expires = 0.0
CACHE_TTL = 20


def _parse_sina_line(key: str, raw: str) -> dict[str, Any] | None:
    """解析新浪指数行。"""
    parts = raw.split(",")
    if len(parts) < 3:
        return None
    code = key.replace("var hq_str_", "").strip()

    def _name(idx: int) -> str:
        # 名称位同样要防 "-"：新浪偶尔把缺失字段填 "-"，若直接用会把名称显示成 "-"
        return parts[idx].strip() if len(parts) > idx and not _missing(parts[idx]) else ""

    if code.startswith("hk"):
        # 港股指数: [1]名称 [2]最新 [8]涨跌幅%
        name = _name(1) or code
        price = _num(parts[2], 0.0)
        chg_pct = _num(parts[8], 0.0) if len(parts) > 8 else 0.0
    elif code == "b_KOSPI":
        # 韩国 KOSPI: [0]名称 [1]最新 [3]涨跌幅%
        name = _name(0) or "韩国KOSPI"
        price = _num(parts[1], 0.0)
        chg_pct = _num(parts[3], 0.0) if len(parts) > 3 else 0.0
    else:
        # 美股/日股指数: [0]名称 [1]最新 [2]涨跌幅%
        name = _name(0) or code
        price = _num(parts[1], 0.0)
        chg_pct = _num(parts[2], 0.0)
    return {
        "code": code.upper(),
        "name": name,
        "price": round(price, 2),
        "change_percent": round(chg_pct, 2),
        "market": "港股" if code.startswith("hk") else "美股" if code.startswith("gb_us") or code in ("gb_ixic", "gb_dji", "gb_inx") else "韩股" if code == "b_KOSPI" else "日股",
    }


def _fetch_sina_indexes() -> list[dict[str, Any]]:
    resp = get(
        SINA_INDEX_URL.format(symbols=",".join(SINA_CODES)),
        headers=SINA_HEADERS,
        timeout=(5, 12),
        source="sina_global_index",
    )
    if not resp.ok:
        return []
    result = []
    for line in resp.text.strip().split("\n"):
        line = line.strip()
        if not line or "=" not in line:
            continue
        key, raw = line.split("=", 1)
        raw = raw.strip().strip('"').strip(";")
        if not raw:
            continue
        # 行级隔离：单行格式异常（新浪偶尔变更字段）不应让整批指数全部失败
        try:
            q = _parse_sina_line(key, raw)
        except Exception as e:
            logger.debug("解析新浪指数行失败(%s): %s", key.strip(), e)
            q = None
        if q:
            result.append(q)
    return result


def _fetch_em_kospi() -> dict[str, Any] | None:
    """东财获取韩国 KOSPI（短超时、不重试，失败返回 None 不阻塞）。"""
    url = "https://push2.eastmoney.com/api/qt/ulist.np/get"
    params = {
        "fltt": 2, "invt": 2, "secids": "100.KOSPI",
        "fields": "f2,f3,f12,f14",
        "ut": "bd1d9ddb04089700cf9c27f6f7426281",
    }
    data = get_json(url, params=params, headers={"Referer": "https://quote.eastmoney.com/"},
                    default=None, source="em_kospi", retries=0, timeout=(3, 6))
    diff = ((data or {}).get("data") or {}).get("diff") or []
    if not diff:
        return None
    it = diff[0]
    return {
        "code": "KOSPI",
        "name": it.get("f14") or "韩国KOSPI",
        # f2/f3 在非交易时段实测返回 "-"，必须经 _num 收敛，否则 float("-") 抛 ValueError
        "price": round(_num(it.get("f2"), 0.0), 2),
        "change_percent": round(_num(it.get("f3"), 0.0), 2),
        "market": "韩股",
    }


def fetch_global_indexes(force: bool = False) -> list[dict[str, Any]]:
    """获取全球指数（带缓存）。返回 [{code, name, price, change_percent, market}]"""
    global _cache_expires
    now = time.time()
    if _cache and _cache_expires > now and not force:
        return _cache

    result = _fetch_sina_indexes()

    # KOSPI 通常已由新浪返回（code=B_KOSPI）；若缺失则用东财兜底
    if not any(q.get("code") in ("KOSPI", "B_KOSPI") for q in result):
        kospi = _fetch_em_kospi()
        if kospi:
            result.append(kospi)

    # 名称兜底
    name_fallback = {
        "HSI": "恒生指数", "HSTECH": "恒生科技", "IXIC": "纳斯达克",
        "DJI": "道琼斯", "INX": "标普500", "N225": "日经225",
    }
    for q in result:
        if not q["name"]:
            q["name"] = name_fallback.get(q["code"], q["code"])

    _cache.clear()
    _cache.extend(result)
    _cache_expires = now + CACHE_TTL
    return result
