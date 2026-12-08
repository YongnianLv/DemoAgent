# -*- coding: utf-8 -*-
"""
统一 HTTP 客户端 — 超时、重试、退避、代理策略。
参考 YL 项目缺失的 ylbillion.infrastructure.http，独立实现并增强：
- requests 同步客户端（线程池内使用）
- 自动重试（指数退避），仅对可重试状态码重试
"""
from __future__ import annotations

import logging
import random
import threading
import time
from typing import Any

import requests

from config import (
    HEADERS,
    HTTP_BACKOFF_FACTOR,
    HTTP_CONNECT_TIMEOUT,
    HTTP_NO_PROXY,
    HTTP_READ_TIMEOUT,
    HTTP_RETRIES,
)

logger = logging.getLogger(__name__)

# 可安全重试的状态码
RETRYABLE_STATUS = {408, 429, 500, 502, 503, 504}

# 线程局部 Session：避免多线程共享连接池导致串行化/锁竞争
_local = threading.local()


def get_session() -> requests.Session:
    session = getattr(_local, "session", None)
    if session is None:
        session = requests.Session()
        if HTTP_NO_PROXY:
            session.trust_env = False  # 绕过系统代理
        _local.session = session
    return session


def _proxy_kwargs() -> dict[str, Any]:
    return {"proxies": {"http": None, "https": None}} if HTTP_NO_PROXY else {}


class HttpResult:
    """轻量响应封装，兼容原项目的 result.ok / result.json() 接口。"""

    def __init__(self, ok: bool, status: int = 0, text: str = "", raw: Any = None, content: bytes = b""):
        self.ok = ok
        self.status = status
        self.text = text
        self._raw = raw
        self.content = content  # 原始字节（供 GBK 等非 UTF 接口重新解码）

    def json(self, default: Any = None) -> Any:
        if self._raw is not None:
            return self._raw
        try:
            import json
            return json.loads(self.text)
        except Exception:
            return default


def get(
    url: str,
    *,
    params: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: tuple[float, float] | float | None = None,
    source: str = "http",
    retries: int | None = None,
) -> HttpResult:
    """带重试的 GET 请求。retries 覆盖全局 HTTP_RETRIES（0=不重试）。"""
    if timeout is None:
        timeout = (HTTP_CONNECT_TIMEOUT, HTTP_READ_TIMEOUT)
    hdrs = {**HEADERS, **(headers or {})}
    kwargs = {**_proxy_kwargs(), "timeout": timeout, "headers": hdrs}
    max_retries = HTTP_RETRIES if retries is None else retries

    last_err: Exception | None = None
    _t0 = time.time()
    for attempt in range(max_retries + 1):
        try:
            resp = get_session().get(url, params=params, **kwargs)
            if resp.status_code == 200:
                _record_health(source, True, time.time() - _t0)
                return HttpResult(ok=True, status=200, text=resp.text, content=resp.content)
            if resp.status_code in RETRYABLE_STATUS and attempt < max_retries:
                _backoff(attempt)
                continue
            logger.warning("[%s] HTTP %s: %s", source, resp.status_code, url[:120])
            _record_health(source, False, time.time() - _t0)
            return HttpResult(ok=False, status=resp.status_code, text=resp.text)
        except requests.RequestException as e:
            last_err = e
            if attempt < max_retries:
                _backoff(attempt)
            else:
                logger.warning("[%s] 请求失败 %s: %s", source, url[:120], e)
    _record_health(source, False, time.time() - _t0)
    return HttpResult(ok=False, text=str(last_err or "unknown"))


def _record_health(source: str, ok: bool, latency: float) -> None:
    """源健康度埋点（质量门禁用；埋点自身异常绝不影响请求主流程）。"""
    try:
        from services.quality import record_request
        record_request(source, ok, latency)
    except Exception:  # noqa: BLE001 - 埋点失败静默
        pass


def get_json(
    url: str,
    *,
    params: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    default: Any = None,
    source: str = "http",
    retries: int | None = None,
    timeout: tuple[float, float] | float | None = None,
) -> Any:
    """GET 并解析 JSON。"""
    result = get(url, params=params, headers=headers, source=source, retries=retries, timeout=timeout)
    if not result.ok:
        return default
    return result.json(default)


def _backoff(attempt: int) -> None:
    delay = HTTP_BACKOFF_FACTOR * (2 ** attempt) + random.uniform(0, 0.3)
    time.sleep(min(delay, 3.0))
