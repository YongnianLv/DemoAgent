# -*- coding: utf-8 -*-
"""股票代码工具 — 从 YL 项目 symbols.py 优化而来（补全注释、增加解析函数）。"""
from __future__ import annotations

import re


def normalize_code(code: str) -> str:
    """规范化代码：去空白、去前缀、统一 6 位数字。'SH510300' -> '510300'"""
    if not code:
        return ""
    code = str(code).strip().upper()
    code = re.sub(r"^(SH|SZ|BJ)", "", code)
    code = re.sub(r"\D", "", code)
    return code


def full_code(code: str) -> str:
    """返回带交易所前缀的完整代码。'510300' -> 'sh510300'"""
    c = normalize_code(code)
    if not c:
        return ""
    if c.startswith(("5", "6", "9")):
        return "sh" + c
    if c.startswith(("0", "1", "2", "3")):
        return "sz" + c
    return "bj" + c


def to_sina_symbol(code: str) -> str:
    """转新浪格式：'510300' -> 'sh510300'"""
    return full_code(code)


def is_etf_code(code: str) -> bool:
    """ETF/场内基金代码判断：沪市 5 开头，深市 1 开头。"""
    c = normalize_code(code)
    return c.startswith("5") or c.startswith("1")


def is_main_board_stock(code: str) -> bool:
    """沪深主板股票判断：沪 60，深 00。"""
    c = normalize_code(code)
    return c.startswith("60") or c.startswith("00")


def is_stock(code: str) -> bool:
    """A股股票（含创业板/科创板）判断。"""
    c = normalize_code(code)
    return (
        c.startswith(("60", "00", "30", "68", "43", "83", "87"))
        and not is_etf_code(c)
    )


def extract_codes(text: str) -> list[str]:
    """从文本中提取 6 位股票/ETF 代码（去重、保序）。"""
    if not text:
        return []
    seen: set[str] = set()
    result: list[str] = []
    for m in re.finditer(r"(?<!\d)(\d{6})(?!\d)", text):
        c = m.group(1)
        if c not in seen:
            seen.add(c)
            result.append(c)
    return result
