# -*- coding: utf-8 -*-
"""
行情数据源 — 腾讯行情接口（qt.gtimg.cn）直连，免费、无需 Token。
替代原 ETF 项目对 westock 脚本的硬编码依赖，可部署到任意环境。
返回统一结构的行情数据：价格、涨跌幅、换手率、量比、振幅、委比、市值等。
"""
from __future__ import annotations

import logging
import time
from typing import Any

from config import QUOTE_CACHE_TTL, tencent_symbol
from data_sources.http import get
from services.cache import TTLCache

logger = logging.getLogger(__name__)

QUOTE_URL = "https://qt.gtimg.cn/q={symbols}"
MAX_BATCH = 60  # 腾讯接口单次建议不超过 60 只

# 带 TTL + 容量上限：旧实现按标的无限累积（_cache + _cache_expires 两张裸 dict，
# 过期项从不删除），查询标的越多占用越大。
_cache: TTLCache = TTLCache(ttl=QUOTE_CACHE_TTL, maxsize=1024)


def _parse_quote(raw: str) -> dict[str, Any] | None:
    """解析腾讯行情单条记录（GBK 文本，~ 分隔）。"""
    if "~" not in raw:
        return None
    parts = raw.split("~")
    if len(parts) < 50:
        return None

    def f(idx: int, default: float = 0.0) -> float:
        try:
            v = parts[idx].strip()
            return float(v) if v else default
        except (ValueError, IndexError):
            return default

    price = f(3)
    change = f(31)
    change_pct = f(32)
    volume_hand = f(36)          # 成交量（手）
    amount_wan = f(37)           # 成交额（万元）
    name = parts[1].strip() or ""
    code = parts[2].strip() or ""

    # 委比：优先用腾讯原始字段(58)；为 0 时按买卖盘计算
    # 买量 = [10]+[12]+[14]+[16]+[18]，卖量 = [20]+[22]+[24]+[26]+[28]
    wb_raw = f(58)
    buy_vol = sum(f(i) for i in (10, 12, 14, 16, 18))
    sell_vol = sum(f(i) for i in (20, 22, 24, 26, 28))
    if wb_raw != 0:
        wb_ratio = wb_raw
    elif buy_vol + sell_vol > 0:
        wb_ratio = round((buy_vol - sell_vol) / (buy_vol + sell_vol) * 100, 2)
    else:
        wb_ratio = 0.0

    return {
        "code": code,
        "name": name,
        "price": price,
        "prev_close": f(4),
        "open": f(5),
        "high": f(33),
        "low": f(34),
        "change": change,
        "change_percent": change_pct,
        "volume_hand": volume_hand,
        "volume_ratio": f(49),           # 量比
        "turnover_rate": f(38),          # 换手率%
        "amplitude": f(43),              # 振幅%
        "wb_ratio": wb_ratio,            # 委比%（计算或原始）
        "pe": f(39),                     # 市盈率TTM
        "pb": f(46),                     # 市净率
        "float_market_cap": f(44),       # 流通市值（亿）
        "total_market_cap": f(45),       # 总市值（亿）
        "amount_wan": amount_wan,        # 成交额（万元）
        "time": parts[30].strip(),
        # 注意：这里原先还带一个 "raw" 字段（整行腾讯原始报文，约 1KB/条）。
        # 全项目无任何消费方（前端与后端均未读取），却让每个行情对象的出站体积
        # 翻倍——移动端流量白白浪费。已移除；若将来确实需要排查原始字段，
        # 临时在 _parse_one 内部打印即可。
    }


def _decode(text: bytes) -> str:
    """腾讯接口返回 GBK 编码。"""
    for enc in ("gbk", "utf-8", "latin-1"):
        try:
            return text.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return text.decode("gbk", errors="ignore")


def fetch_quotes(codes: list[str]) -> dict[str, dict[str, Any]]:
    """
    批量获取行情。返回 {code: quote}，带 TTL 缓存。
    自动分批（≤60/批）并跳过缓存内未过期数据。
    """
    now = time.time()
    result: dict[str, dict[str, Any]] = {}
    to_fetch: list[str] = []

    for c in codes:
        c = str(c).strip().lower()
        hit = _cache.get(c)
        if hit:
            result[c] = hit[1]
        else:
            to_fetch.append(c)

    if not to_fetch:
        return result

    for i in range(0, len(to_fetch), MAX_BATCH):
        batch = to_fetch[i:i + MAX_BATCH]
        symbols = ",".join(tencent_symbol(c) for c in batch)
        resp = get(QUOTE_URL.format(symbols=symbols), timeout=(5, 12), source="tencent_quote")
        if not resp.ok:
            logger.warning("腾讯行情请求失败: %s", resp.status)
            continue
        text = _decode(resp.content) if resp.content else resp.text
        parsed: dict[str, dict[str, Any]] = {}
        for line in text.split(";"):
            line = line.strip()
            if not line or "=" not in line:
                continue
            try:
                key, raw = line.split("=", 1)
                raw = raw.strip().strip('"').strip("'")
                quote = _parse_quote(raw)
                if quote and quote["code"]:
                    c = quote["code"].lower()
                    parsed[c] = quote
                    # 兼容美股代码带交易所后缀（SPY.AM / QQQ.OQ）：同时登记无后缀 key
                    base_code = c.split(".")[0]
                    if base_code != c:
                        parsed.setdefault(base_code, quote)
            except Exception as e:
                logger.debug("解析行情失败: %s", e)
        # 用请求代码对齐：腾讯对指数返回的 code 不带前缀（如 000001 vs sh000001）
        for c in batch:
            quote = parsed.get(c)
            if quote is None:
                base = c[2:] if c[:2] in ("sh", "sz", "bj", "hk", "us", "kr") else c
                quote = parsed.get(base)
            if quote:
                result[c] = quote
                _cache[c] = (now, quote)

    return result


def fetch_quote(code: str) -> dict[str, Any] | None:
    """获取单只行情。"""
    quotes = fetch_quotes([code])
    return quotes.get(str(code).strip().lower())
