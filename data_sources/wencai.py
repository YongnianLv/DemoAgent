# -*- coding: utf-8 -*-
"""
问财选股 — 同花顺自然语言选股（参照 YL 项目 wencai.py 的完整实现）：
- hexin-v 签名：Node 运行 pywencai 的 hexin-v.bundle.js 生成（缓存 60s）
- 完整浏览器请求头 + POST 表单
- 线程硬超时保护（DNS/接口卡死时最多 16s 返回）
未启用 / 缺 Node / 缺 Cookie / 接口失败时安全返回空列表，不影响主流程。
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import time
import urllib.parse
from pathlib import Path
from typing import Any

from config import WENCAI_COOKIE, WENCAI_ENABLED, WENCAI_QUESTION, WENCAI_TOP_N
from data_sources.hexinv import get_hexin_v
from services.symbols import is_etf_code, normalize_code

logger = logging.getLogger(__name__)

_WENCAI_URL = "https://www.iwencai.com/unifiedwap/unified-wap/v2/result/get-robot-data"
_WENCAI_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/151.0.0.0 Safari/537.36"
)

# 问财专用 Session：跟随系统代理（HTTP_PROXY）。
# 注意：iwencai 对绕过代理的直连会限速（>60s 才响应），走代理瞬时返回。
_session: Any = None


def _wencai_session() -> Any:
    global _session
    if _session is None:
        import requests
        _session = requests.Session()
    return _session


def wencai_enabled() -> bool:
    return WENCAI_ENABLED and bool(WENCAI_COOKIE)


def _extract_userid(cookie: str) -> str:
    m = re.search(r"(?:^|;\s*)userid=(\d+)", cookie)
    return m.group(1) if m else ""


def _headers(referer: str) -> dict[str, str]:
    hexin_v = get_hexin_v()
    hdrs = {
        "User-Agent": _WENCAI_UA,
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "zh-CN,zh;q=0.9",
        "Content-Type": "application/x-www-form-urlencoded",
        "Origin": "https://www.iwencai.com",
        "Referer": referer,
        "Cookie": WENCAI_COOKIE,
        "sec-ch-ua": '"Not=A?Brand";v="99", "Google Chrome";v="151", "Chromium";v="151"',
        "sec-ch-ua-mobile": "?0",
        "sec-ch-ua-platform": '"Windows"',
        "sec-fetch-dest": "empty",
        "sec-fetch-mode": "cors",
        "sec-fetch-site": "same-origin",
    }
    if hexin_v:
        hdrs["hexin-v"] = hexin_v
    return hdrs


def _parse_rows(data: dict) -> list[dict[str, str]]:
    """解析新版接口结构：answer[].txt[].content.components[].data.datas"""
    result: list[dict[str, str]] = []
    try:
        answers = (data.get("data") or {}).get("answer") or []
        for ans in answers:
            if not isinstance(ans, dict):
                continue
            for t in (ans.get("txt") or []):
                if not isinstance(t, dict):
                    continue
                content = t.get("content")
                if isinstance(content, dict):
                    comps = content.get("components") or []
                else:
                    comps = []
                for comp in comps:
                    if not isinstance(comp, dict) or comp.get("show_type") != "xuangu_tableV1":
                        continue
                    for row in (comp.get("data") or {}).get("datas") or []:
                        if not isinstance(row, dict):
                            continue
                        code = str(row.get("code") or row.get("股票代码") or "")
                        code = normalize_code(code.split(".")[0])
                        name = str(row.get("股票简称") or row.get("name") or code)
                        if code and not is_etf_code(code):
                            result.append({"code": code, "name": name})
    except Exception as e:
        logger.warning("问财结果解析失败: %s", e)
    # 去重
    seen: set[str] = set()
    cleaned = []
    for item in result:
        if item["code"] not in seen:
            seen.add(item["code"])
            cleaned.append(item)
    return cleaned


def _do_search(question: str, top_n: int) -> list[dict[str, str]]:
    """实际问财请求（在独立线程中执行）。"""
    if not wencai_enabled():
        return []
    if not question:
        return []

    referer = (
        "https://www.iwencai.com/screener/result?"
        f"w={urllib.parse.quote(question)}&querytype=stock"
    )
    userid = _extract_userid(WENCAI_COOKIE)
    payload = {
        "source": "Ths_iwencai_Xuangu",
        "version": "2.0",
        "query_area": "",
        "block_list": "",
        "add_info": json.dumps(
            {"urp": {"scene": 1, "company": 1, "business": 1},
             "contentType": "json", "searchInfo": True},
            ensure_ascii=False, separators=(",", ":"),
        ),
        "question": question,
        "perpage": str(min(top_n, 100)),
        "page": "1",
        "secondary_intent": "stock",
        "log_info": json.dumps({"input_type": "click"}, separators=(",", ":")),
        "rsh": userid,
    }
    try:
        resp = _wencai_session().post(
            _WENCAI_URL,
            data=payload,
            headers=_headers(referer),
            timeout=(8, 12),
        )
        if resp.status_code in (401, 403):
            logger.warning("问财鉴权失败 %s（Cookie 可能失效）", resp.status_code)
            return []
        if resp.status_code != 200:
            logger.warning("问财请求失败 status=%s", resp.status_code)
            return []
        data = resp.json()
    except Exception as e:
        logger.warning("问财请求异常: %s", e)
        return []

    if not isinstance(data, dict):
        return []
    status_code = data.get("status_code")
    if status_code not in (None, 0):
        logger.warning("问财接口异常 status_code=%s msg=%s", status_code, data.get("status_msg"))
        return []
    return _parse_rows(data)


def search_wencai(question: str | None = None, top_n: int | None = None) -> list[dict[str, Any]]:
    """
    问财选股，返回 [{code, name}]。
    内部带硬超时（DNS/接口卡死时最多等待 16s），未启用或失败返回 []。
    """
    if not wencai_enabled():
        logger.info("问财未启用（需要 WENCAI_ENABLED=true 且 WENCAI_COOKIE 非空）")
        return []
    question = question or WENCAI_QUESTION
    top_n = top_n or WENCAI_TOP_N

    from concurrent.futures import ThreadPoolExecutor, TimeoutError as _TimeoutError

    pool = ThreadPoolExecutor(max_workers=1)
    try:
        future = pool.submit(_do_search, question, top_n)
        try:
            return future.result(timeout=16)
        except _TimeoutError:
            logger.warning("问财请求超时（>16s），已跳过")
            return []
    finally:
        pool.shutdown(wait=False)
