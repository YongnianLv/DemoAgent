# -*- coding: utf-8 -*-
"""
数据中心 — 同花顺数据中心（data.10jqka.com.cn）全模块聚合。
覆盖同花顺数据中心导航全部功能：市场资金 / 财务数据 / 两融解禁 / 数据排行 / 其他。
- 服务端渲染的 m-table，直接解析 HTML（GBK 编码）
- 独立 Session 跟随系统代理（同花顺对绕过代理的直连可能限速）
- TTL 缓存
"""
from __future__ import annotations

import logging
import re
import time
from typing import Any

import requests

from data_sources.hexinv import build_headers
from services.cache import TTLCache

logger = logging.getLogger(__name__)

# 资金流模块：支持周期（board）与排序（field/order），走 hexin-v AJAX 接口
# 默认按净额（净流入）降序：hyzjl/gnzjl 用 je，ggzjl 用 flowin（流入资金）
FUNDS_MODULES: dict[str, dict[str, str]] = {
    "ggzjl": {"name": "个股资金流", "board_url": "https://data.10jqka.com.cn/funds/ggzjl/{board}field/{field}/order/{order}/page/1/ajax/1/",
              "default_field": "flowin"},
    "hyzjl": {"name": "行业资金", "board_url": "https://data.10jqka.com.cn/funds/hyzjl/{board}field/{field}/order/{order}/page/1/ajax/1/",
              "default_field": "buy"},
    "gnzjl": {"name": "概念资金", "board_url": "https://data.10jqka.com.cn/funds/gnzjl/{board}field/{field}/order/{order}/page/1/ajax/1/",
              "default_field": "je"},
}
FUNDS_BOARDS = [("", "即时"), ("3", "3日排行"), ("5", "5日排行"), ("10", "10日排行"), ("20", "20日排行")]

# 模块配置：key → (名称, 分组, URL)
# 分组：funds=资金流向 / finance=财务数据 / market=市场数据 / rank=数据排行
MODULES: dict[str, dict[str, Any]] = {
    # ===== 资金流向 =====
    "ggzjl": {"name": "个股资金流", "group": "funds", "url": "https://data.10jqka.com.cn/funds/ggzjl/"},
    "hyzjl": {"name": "行业资金", "group": "funds", "url": "https://data.10jqka.com.cn/funds/hyzjl/"},
    "gnzjl": {"name": "概念资金", "group": "funds", "url": "https://data.10jqka.com.cn/funds/gnzjl/"},
    "ddzz": {"name": "大单追踪", "group": "funds", "url": "https://data.10jqka.com.cn/funds/ddzz/"},
    "longhu": {"name": "龙虎榜", "group": "market", "url": "https://data.10jqka.com.cn/market/longhu/"},
    "dzjy": {"name": "大宗交易", "group": "market", "url": "https://data.10jqka.com.cn/market/dzjy/"},
    "rzrq": {"name": "融资融券", "group": "market", "url": "https://data.10jqka.com.cn/market/rzrq/"},
    "xsjj": {"name": "限售解禁", "group": "market", "url": "https://data.10jqka.com.cn/market/xsjj/"},
    "ggsyl": {"name": "个股市盈率", "group": "market", "url": "https://data.10jqka.com.cn/market/ggsyl/"},
    "zdfph": {"name": "领涨个股", "group": "market", "url": "https://data.10jqka.com.cn/market/zdfph/"},
    "ggsd": {"name": "公告速递", "group": "market", "url": "https://data.10jqka.com.cn/market/ggsd/"},
    "abgbj": {"name": "AB股比价", "group": "market", "url": "https://data.10jqka.com.cn/market/abgbj/"},
    "ahgbj": {"name": "AH股比价", "group": "market", "url": "https://data.10jqka.com.cn/market/ahgbj/"},
    "jgzy": {"name": "机构专用", "group": "market", "url": "https://data.10jqka.com.cn/market/jgzy/"},
    # ===== 财务数据 =====
    "yjyg": {"name": "业绩预告", "group": "finance", "url": "https://data.10jqka.com.cn/financial/yjyg/"},
    "yjgg": {"name": "业绩公告", "group": "finance", "url": "https://data.10jqka.com.cn/financial/yjgg/"},
    "yjkb": {"name": "业绩快报", "group": "finance", "url": "https://data.10jqka.com.cn/financial/yjkb/"},
    "yypl": {"name": "业绩披露时间", "group": "finance", "url": "https://data.10jqka.com.cn/financial/yypl/"},
    "sgpx": {"name": "送股派息", "group": "finance", "url": "https://data.10jqka.com.cn/financial/sgpx/"},
    "ggjy": {"name": "高管持股", "group": "finance", "url": "https://data.10jqka.com.cn/financial/ggjy/"},
    "xzjp": {"name": "险资举牌", "group": "finance", "url": "https://data.10jqka.com.cn/financial/xzjp/"},
    # ===== 数据排行 =====
    "cxg": {"name": "创出新高", "group": "rank", "url": "https://data.10jqka.com.cn/rank/cxg/"},
    "cxd": {"name": "创新低", "group": "rank", "url": "https://data.10jqka.com.cn/rank/cxd/"},
    "xstp": {"name": "向上突破", "group": "rank", "url": "https://data.10jqka.com.cn/rank/xstp/"},
    "xxtp": {"name": "向下突破", "group": "rank", "url": "https://data.10jqka.com.cn/rank/xxtp/"},
    "cxfl": {"name": "持续放量", "group": "rank", "url": "https://data.10jqka.com.cn/rank/cxfl/"},
    "cxsl": {"name": "持续缩量", "group": "rank", "url": "https://data.10jqka.com.cn/rank/cxsl/"},
    "lxsz": {"name": "连续上涨", "group": "rank", "url": "https://data.10jqka.com.cn/rank/lxsz/"},
    "lxxd": {"name": "连续下跌", "group": "rank", "url": "https://data.10jqka.com.cn/rank/lxxd/"},
    "ljqs": {"name": "量价齐升", "group": "rank", "url": "https://data.10jqka.com.cn/rank/ljqs/"},
    "ljqd": {"name": "量价齐跌", "group": "rank", "url": "https://data.10jqka.com.cn/rank/ljqd/"},
}

# 分组显示名
GROUPS: dict[str, str] = {
    "funds": "💰 资金流向",
    "market": "📊 市场数据",
    "finance": "📋 财务数据",
    "rank": "📈 数据排行",
}

# 常见列名 fallback（表头解析失败时按序使用；部分列名与页面可能不同，解析优先用页面表头）
COLUMN_FALLBACK = ["序号", "代码", "名称", "最新价", "涨跌幅", "换手率", "成交额", "净额", "日期", "备注"]

_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/151.0.0.0 Safari/537.36"
)

CACHE_TTL = 120  # 秒
# 带 TTL + 容量上限：缓存键含**客户端可控**的 field/order 参数，认证关闭时
# 任何人都能用任意参数组合把缓存撑大；旧实现无上限且过期项从不删除。
_cache: TTLCache = TTLCache(ttl=CACHE_TTL, maxsize=128)

_session: requests.Session | None = None


def _get_session() -> requests.Session:
    global _session
    if _session is None:
        _session = requests.Session()  # 跟随系统代理
    return _session


def _clean_text(s: str) -> str:
    """清理 HTML 片段为纯文本。"""
    s = re.sub(r"<[^>]+>", "", s)
    s = s.replace("&nbsp;", " ").replace("&#39;", "'").replace("&quot;", '"')
    s = s.replace("&amp;", "&").replace("<!--", "").replace("-->", "").replace("\n", " ").replace("\r", "")
    return s.strip()


def _fetch_page(url: str, with_sign: bool = False) -> str | None:
    """抓取页面。with_sign=True 时带 hexin-v 签名头（资金流 AJAX 接口必需）。"""
    try:
        hdrs = build_headers() if with_sign else {
            "User-Agent": _UA, "Referer": "https://data.10jqka.com.cn/",
        }
        resp = _get_session().get(url, headers=hdrs, timeout=(8, 15))
        if resp.status_code != 200:
            logger.warning("数据中心 %s HTTP %s", url, resp.status_code)
            return None
        raw = resp.content
        # 编码：优先 HTTP 头 charset（AJAX 接口无 meta）→ meta → 默认 gbk
        enc = ""
        ct = resp.headers.get("Content-Type", "")
        m = re.search(r"charset=([\w-]+)", ct, re.I)
        if m:
            enc = m.group(1)
        if not enc:
            m2 = re.search(rb'charset=["\']?([\w-]+)', raw[:2000])
            enc = m2.group(1).decode(errors="ignore") if m2 else "gbk"
        return raw.decode(enc, errors="ignore")
    except Exception as e:
        logger.warning("数据中心请求失败 %s: %s", url, e)
        return None


def _funds_ajax_url(module: str, board: str = "", field: str = "", order: str = "desc") -> str:
    """构造资金流 AJAX URL（board 空=即时）。"""
    conf = FUNDS_MODULES[module]
    field = field or conf["default_field"]
    board_seg = f"board/{board}/" if board else ""
    return conf["board_url"].format(board=board_seg, field=field, order=order)


def _parse_table(html: str) -> list[dict[str, Any]]:
    """解析页面中第一个 m-table，返回 [{列名: 值}]。"""
    # 贪婪匹配到最后一个 </table>（页面多表格嵌套，非贪婪会截断）
    table_m = re.search(r'<table[^>]*m-table[^>]*>.*</table>', html, re.S)
    if not table_m:
        return []
    table = table_m.group(0)

    # 表头（thead 可能带属性）
    headers = []
    head_m = re.search(r'<thead[^>]*>(.*?)</thead>', table, re.S)
    if head_m:
        headers = [_clean_text(h) for h in re.findall(r'<th[^>]*>(.*?)</th>', head_m.group(1), re.S)]
    non_empty = [h for h in headers if h]
    if not headers or len(non_empty) < 2:
        headers = list(COLUMN_FALLBACK)
    else:
        # 空表头项用通用名补齐
        for i, h in enumerate(headers):
            if not h and i < len(COLUMN_FALLBACK):
                headers[i] = COLUMN_FALLBACK[i]

    rows: list[dict[str, Any]] = []
    tbody_m = re.search(r'<tbody[^>]*>(.*?)</tbody>', table, re.S)
    if not tbody_m:
        return rows
    for tr in re.findall(r'<tr[^>]*>(.*?)</tr>', tbody_m.group(1), re.S):
        cells = [_clean_text(c) for c in re.findall(r'<td[^>]*>(.*?)</td>', tr, re.S)]
        if not cells:
            continue
        if cells and cells[0] in headers:
            continue
        row: dict[str, Any] = {}
        for i, h in enumerate(headers):
            row[h] = cells[i] if i < len(cells) else ""
        rows.append(row)
    return rows


_DATE_RE = re.compile(r"(20\d{2})[-/.](\d{1,2})[-/.](\d{1,2})")


def _extract_data_date(rows: list[dict[str, Any]], columns: list[str]) -> str:
    """表格的「数据日期」：取所有日期列中的最大值（YYYY-MM-DD）。

    同花顺不少模块按日更新（两融、龙虎榜、大宗交易…），最新一行就是 T+1 口径。
    把它显式返回给前端，用户才不会把「日频滞后」当成「系统没更新」。
    无日期列（如即时资金流）返回空串，前端按「实时」展示。
    """
    date_cols = [c for c in columns if "日期" in c or c.lower() in ("date", "trade_date")]
    if not date_cols:
        return ""
    best = ""
    for r in rows:
        for c in date_cols:
            m = _DATE_RE.search(str(r.get(c) or "").strip())
            if not m:
                continue
            d = f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
            if d > best:
                best = d
    return best


def fetch_module(module: str, board: str = "", field: str = "", order: str = "desc", force: bool = False) -> dict[str, Any]:
    """
    获取数据中心模块数据。
    - 资金流模块（ggzjl/hyzjl/gnzjl）：支持 board 周期（即时/3/5/10/20 日）+ 按流入资金排序
    - 其他模块：服务端渲染页面
    返回 {module, name, group, url, columns, rows, count, ok, updated_at, source, boards?}
    """
    conf = MODULES.get(module)
    if not conf:
        return {"module": module, "name": module, "rows": [], "columns": [], "ok": False, "msg": "未知模块"}

    now = time.time()
    cache_key = f"{module}:{board}:{field}:{order}"
    cached = _cache.get(cache_key)
    if cached and not force:
        return cached[1]

    # 资金流模块：AJAX 接口（带 hexin-v），默认按流入资金降序
    if module in FUNDS_MODULES:
        if not field:
            field = FUNDS_MODULES[module]["default_field"]
        url = _funds_ajax_url(module, board=board, field=field, order=order)
        html = _fetch_page(url, with_sign=True)
    else:
        html = _fetch_page(conf["url"])

    if html is None:
        if cached:
            return cached[1]
        result = {**conf, "rows": [], "columns": [], "ok": False, "msg": "页面获取失败",
                  "updated_at": time.strftime("%H:%M:%S"), "source": "同花顺数据中心"}
        if module in FUNDS_MODULES:
            result["boards"] = FUNDS_BOARDS
        return result

    rows = _parse_table(html)
    columns = list(rows[0].keys()) if rows else []
    result = {
        "module": module,
        "name": conf["name"],
        "group": conf["group"],
        "url": conf["url"],
        "columns": columns,
        "rows": rows[:100],
        "count": len(rows),
        "ok": len(rows) > 0,
        "board": board,
        "field": field,
        "order": order,
        "data_date": _extract_data_date(rows, columns),
        "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "source": "同花顺数据中心",
    }
    if module in FUNDS_MODULES:
        result["boards"] = FUNDS_BOARDS
    _cache[cache_key] = (now, result)
    return result


def fetch_all_modules() -> dict[str, Any]:
    """获取全部模块（并行），按分组返回。"""
    from concurrent.futures import ThreadPoolExecutor
    result: dict[str, Any] = {}
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = {pool.submit(fetch_module, k): k for k in MODULES}
        for f in futures:
            try:
                r = f.result()
                result[r["module"]] = r
            except Exception as e:
                logger.warning("数据中心模块失败: %s", e)
    return result


def module_groups() -> dict[str, list[str]]:
    """按分组返回模块 key 列表。"""
    groups: dict[str, list[str]] = {}
    for k, conf in MODULES.items():
        groups.setdefault(conf["group"], []).append(k)
    return groups
