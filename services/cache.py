# -*- coding: utf-8 -*-
"""进程内 TTL + 容量上限缓存。

背景：项目里多处用「裸 dict + 单独一张过期时间表」做缓存（行情/资金流/数据中心/
共振标记），只判过期、**从不删除已过期条目，也没有容量上限**。单进程长跑下内存
只增不减；更关键的是，部分缓存键包含**客户端可控参数**（如数据中心的 field/order），
在认证关闭时任何人都能通过不断变换参数把缓存撑大。

本实现保持 `cache[key] = (写入时间戳, 值)`、`cache.get(key)` 的既有写法不变，
只在其上补两件事：
  1. 访问时惰性清理过期项；
  2. 写入后按 maxsize 淘汰最旧插入的条目（dict 保序，等价 FIFO/LRU 近似）。

用法::

    from services.cache import TTLCache
    _cache: TTLCache = TTLCache(ttl=1800, maxsize=256)
    _cache[code] = (time.time(), payload)     # 首元素必须是写入时间戳
    hit = _cache.get(code)                    # 过期自动视为未命中
"""
from __future__ import annotations

import time
from typing import Any

# 用于区分「未命中」与「命中但值为 None」
_MISSING = object()


class TTLCache(dict):
    """带 TTL 与容量上限的 dict 子类；值须为 (写入时间戳, ...) 元组。"""

    def __init__(self, ttl: float, maxsize: int = 256) -> None:
        super().__init__()
        self.ttl = float(ttl)
        self.maxsize = int(maxsize)

    # ---------- 内部 ----------

    def _is_expired(self, key: Any) -> bool:
        entry = super().get(key, _MISSING)
        if entry is _MISSING:
            return True
        try:
            ts = entry[0]          # 约定：值的第一项是写入时间戳
        except (TypeError, IndexError):
            return False           # 非约定结构 → 不按过期处理
        if ts is None:
            return False
        try:
            return (time.time() - float(ts)) > self.ttl
        except (TypeError, ValueError):
            return False

    def _evict(self) -> None:
        for k in [k for k in list(super().keys()) if self._is_expired(k)]:
            super().pop(k, None)
        while len(self) > self.maxsize:
            super().pop(next(iter(super().keys())), None)

    # ---------- 对外 ----------

    def get(self, key: Any, default: Any = None) -> Any:
        if super().__contains__(key):
            if self._is_expired(key):
                super().pop(key, None)
                return default
            return super().__getitem__(key)
        return default

    def __contains__(self, key: Any) -> bool:
        return self.get(key, _MISSING) is not _MISSING

    def __setitem__(self, key: Any, value: Any) -> None:
        super().__setitem__(key, value)
        self._evict()

    def stats(self) -> dict:
        """缓存现状（供排查/日志）。"""
        return {"size": len(self), "maxsize": self.maxsize, "ttl": self.ttl}
