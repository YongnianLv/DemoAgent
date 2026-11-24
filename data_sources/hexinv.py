# -*- coding: utf-8 -*-
"""
hexin-v 签名生成（同花顺系列接口通用）。
用 Node.js 运行 pywencai 的 hexin-v.bundle.js 生成 token，缓存 60s。
供问财（wencai.py）与数据中心（data_center.py）共用。
"""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
import time
from pathlib import Path

logger = logging.getLogger(__name__)

_HEXIN_JS = Path(__file__).resolve().parent.parent / "assets" / "hexin-v.bundle.js"
_hexin_cache: tuple[str, float] | None = None
_HEXIN_TTL = 60.0


def find_node() -> str | None:
    """探测 Node.js 可执行文件。"""
    for cand in (
        os.getenv("NODE_BIN"),
        shutil.which("node"),
        shutil.which("node.exe"),
        r"C:\Users\dell\.workbuddy\binaries\node\versions\22.22.2\node.exe",
        r"C:\Program Files\nodejs\node.exe",
    ):
        if cand and Path(cand).exists():
            return cand
    return None


def get_hexin_v() -> str | None:
    """生成 hexin-v 签名 token（缓存 60s）。"""
    global _hexin_cache
    now = time.time()
    if _hexin_cache and now - _hexin_cache[1] < _HEXIN_TTL:
        return _hexin_cache[0]
    node = find_node()
    if not node or not _HEXIN_JS.exists():
        logger.warning("未找到 Node.js 或 hexin-v.bundle.js")
        return None
    try:
        proc = subprocess.run(
            [node, str(_HEXIN_JS)],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=8, check=False,
        )
        token = proc.stdout.decode(errors="ignore").strip()
        if not token:
            logger.warning("hexin-v 生成失败（输出为空）")
            return None
        _hexin_cache = (token, now)
        return token
    except Exception as e:
        logger.warning("hexin-v 生成异常: %s", e)
        return None


def build_headers(referer: str = "https://data.10jqka.com.cn/", extra: dict | None = None) -> dict:
    """构造同花顺通用请求头（含 hexin-v）。"""
    hdrs = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/151.0.0.0 Safari/537.36"
        ),
        "Referer": referer,
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "zh-CN,zh;q=0.9",
    }
    hv = get_hexin_v()
    if hv:
        hdrs["hexin-v"] = hv
    if extra:
        hdrs.update(extra)
    return hdrs
