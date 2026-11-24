# -*- coding: utf-8 -*-
"""
财经新闻数据源 — 财联社电报 + 华尔街见闻快讯。
参考自 YL 项目 priority_news_collector.py 的签名与解析逻辑，优化：
- 统一超时/重试、缓存
- 简化格式输出，供前端与 LLM 共用
"""
from __future__ import annotations

import hashlib
import logging
import time
from datetime import datetime
from typing import Any

from config import (
    CLS_ENABLED,
    CLS_MAX_ITEMS,
    CLS_TELEGRAPH_URL,
    NEWS_CACHE_TTL,
    WALLSTREETCN_ENABLED,
    WALLSTREETCN_LIVES_URL,
    WALLSTREETCN_MAX_ITEMS,
)
from data_sources.http import get_json

logger = logging.getLogger(__name__)

CLS_REFERER = "https://www.cls.cn/telegraph"
CLS_SV = "8.7.9"
WSCN_REFERER = "https://wallstreetcn.com/"

_news_cache: dict[str, Any] = {}
_news_expires = 0.0


def _fmt_time(ts: Any) -> str:
    try:
        v = int(ts)
        if v > 1_000_000_000_000:
            v //= 1000
        return datetime.fromtimestamp(v).strftime("%m-%d %H:%M")
    except (TypeError, ValueError, OSError):
        return str(ts or "")


def cls_sign(params: dict[str, Any]) -> str:
    """财联社接口签名: md5(sha1(排序后的 query))。"""
    query = "&".join(f"{k}={params[k]}" for k in sorted(params.keys()))
    return hashlib.md5(hashlib.sha1(query.encode()).hexdigest().encode()).hexdigest()


def fetch_cls(max_items: int | None = None) -> list[dict[str, Any]]:
    """财联社 7x24 电报。"""
    if not CLS_ENABLED:
        return []
    max_items = max_items or CLS_MAX_ITEMS
    params = {
        "app": "CailianpressWeb", "os": "web", "sv": CLS_SV,
        "rn": str(max_items), "last_time": "0",
    }
    params["sign"] = cls_sign(params)
    data = get_json(
        CLS_TELEGRAPH_URL,
        params=params,
        headers={"Referer": CLS_REFERER},
        default=None,
        source="cls",
    )
    if not data or data.get("errno") not in (0, "0", None):
        return []
    items = ((data.get("data") or {}).get("roll_data")) or []
    result = []
    for it in items[:max_items]:
        title = (it.get("title") or "").strip()
        brief = (it.get("brief") or it.get("content") or "").strip()
        subjects = "、".join(
            s.get("subject_name", "") for s in (it.get("subjects") or []) if s.get("subject_name")
        )
        result.append({
            "source": "财联社",
            "time": _fmt_time(it.get("ctime") or it.get("modified_time")),
            "title": title or brief[:80],
            "content": brief,
            "subjects": subjects,
        })
    return result


def fetch_wallstreetcn(max_items: int | None = None) -> list[dict[str, Any]]:
    """华尔街见闻 7x24 快讯。"""
    if not WALLSTREETCN_ENABLED:
        return []
    max_items = max_items or WALLSTREETCN_MAX_ITEMS
    params = {
        "channel": "global-channel", "client": "pc", "limit": str(max_items),
        "first_page": "true", "accept": "live,vip-live",
    }
    data = get_json(
        WALLSTREETCN_LIVES_URL,
        params=params,
        headers={"Referer": WSCN_REFERER},
        default=None,
        source="wallstreetcn",
    )
    if not data or data.get("code") not in (20000, "20000", 200, "200"):
        return []
    items = ((data.get("data") or {}).get("items")) or []
    result = []
    for it in items[:max_items]:
        title = (it.get("title") or "").strip()
        text = (it.get("content_text") or "").strip()
        result.append({
            "source": "华尔街见闻",
            "time": _fmt_time(it.get("display_time") or it.get("created_at")),
            "title": title or text[:80],
            "content": text,
            "subjects": "",
        })
    return result


def fetch_all_news(max_items_per_source: int | None = None) -> list[dict[str, Any]]:
    """汇总全部新闻源（带缓存），按时间倒序。"""
    global _news_expires
    now = time.time()
    if _news_cache and _news_expires > now:
        return _news_cache.get("_items", [])

    cls_items = fetch_cls(max_items_per_source)
    wscn_items = fetch_wallstreetcn(max_items_per_source)
    merged = cls_items + wscn_items
    merged.sort(key=lambda x: x.get("time", ""), reverse=True)

    _news_cache.clear()
    _news_cache.update({"_items": merged})
    _news_expires = now + NEWS_CACHE_TTL
    return merged


def news_to_text(items: list[dict[str, Any]], max_chars: int = 6000) -> str:
    """新闻列表 → LLM 输入文本。"""
    lines = [f"共 {len(items)} 条财经快讯：", ""]
    for it in items:
        body = it["content"] or it["title"]
        line = f"[{it['time']} {it['source']}] {body[:220]}"
        lines.append(line)
    text = "\n".join(lines)
    return text[:max_chars]
