# -*- coding: utf-8 -*-
"""
钉钉机器人推送 — 全项目统一消息出口（加签安全模式）。

配置来源（.env）：
  DINGTALK_WEBHOOK  机器人 Webhook 地址
  DINGTALK_SECRET   加签密钥（SEC 开头）

设计约定：
  - 未配置时 send_* 返回 (False, "未配置")，调用方降级为只入库不推送
  - 加签失败/限流不抛异常，返回错误信息由调用方记日志
  - 钉钉限流 20 条/分钟，本项目的推送量（信号/异常告警）远低于此
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import os
import time
import urllib.parse

import requests

from config import (
    DINGTALK_ENABLED,
    DINGTALK_SECRET,
    DINGTALK_WEBHOOK,
    HTTP_CONNECT_TIMEOUT,
    HTTP_READ_TIMEOUT,
)

logger = logging.getLogger(__name__)


def _signed_url() -> str:
    ts = str(round(time.time() * 1000))
    string_to_sign = f"{ts}\n{DINGTALK_SECRET}"
    digest = hmac.new(DINGTALK_SECRET.encode("utf-8"),
                      string_to_sign.encode("utf-8"),
                      digestmod=hashlib.sha256).digest()
    sign = urllib.parse.quote_plus(base64.b64encode(digest))
    return f"{DINGTALK_WEBHOOK}&timestamp={ts}&sign={sign}"


def available() -> bool:
    return bool(DINGTALK_ENABLED and DINGTALK_WEBHOOK and DINGTALK_SECRET)


def send_text(content: str, at_all: bool = False) -> tuple[bool, str]:
    if not available():
        return False, "钉钉未配置（DINGTALK_WEBHOOK / DINGTALK_SECRET）"
    body = {"msgtype": "text", "text": {"content": content}, "at": {"isAtAll": at_all}}
    return _post(body)


def send_markdown(title: str, text: str) -> tuple[bool, str]:
    if not available():
        return False, "钉钉未配置（DINGTALK_WEBHOOK / DINGTALK_SECRET）"
    body = {"msgtype": "markdown", "markdown": {"title": title, "text": text}}
    return _post(body)


def _post(body: dict) -> tuple[bool, str]:
    try:
        r = requests.post(_signed_url(), json=body,
                          timeout=(HTTP_CONNECT_TIMEOUT, HTTP_READ_TIMEOUT))
        data = r.json()
        if data.get("errcode") == 0:
            return True, "ok"
        # 310000 = webhook 无效; 33001 = 时间戳偏差; -1 = 频率超限
        msg = f"errcode={data.get('errcode')} errmsg={data.get('errmsg')}"
        logger.warning("钉钉推送失败: %s", msg)
        return False, msg
    except Exception as e:
        logger.warning("钉钉推送异常: %s", e)
        return False, str(e)


def self_test() -> tuple[bool, str]:
    """通道自检（设置页「测试推送」按钮调用）。"""
    return send_text("【游龙 Agent】钉钉推送通道测试成功。")
