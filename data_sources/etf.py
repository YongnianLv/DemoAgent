# -*- coding: utf-8 -*-
"""
ETF 数据源 — 东财 ETF 主力资金榜 + 腾讯行情合并。
替代原 ETF 项目对 westock-tool/westock-data 的依赖：
- ETF 列表/主力净流入/净占比：东方财富 push2 clist（fid=f62 按主力净流入排序）
- 行情细节（换手/量比/振幅/委比/市值）：腾讯行情
- 内置主流 ETF 清单作为兜底，保证离线也有数据
"""
from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

from config import ETF_CACHE_TTL, ETF_TOP_N, BUILTIN_ETFS
from data_sources.http import get_json
# 外部接口数值归一化：统一实现已抽到 data_sources/numeric.py，各数据源共用一份。
# 东财在「无数据」时返回字符串 "-"（不是 null），会击穿 `or 0` 兜底并导致
# TypeError（详见该模块的说明）。本模块统一用 _num 收敛类型。
from data_sources.numeric import to_float as _num
from data_sources.quotes import fetch_quotes

logger = logging.getLogger(__name__)

EM_CLIST = "https://push2.eastmoney.com/api/qt/clist/get"
EM_REFERER = "https://quote.eastmoney.com/"
EM_UT = "bd1d9ddb04089700cf9c27f6f7426281"
H5_ZJLX_URL = "https://emdatah5.eastmoney.com/dc/ZJLX/getZJLXData"
# 东财 ETF 板块 fs：场内 ETF + LOF + 封闭式 + 分级
ETF_FS = "b:MK0021,b:MK0022,b:MK0023,b:MK0024"

_list_cache: dict[str, Any] = {}
_list_expires = 0.0

# H5 今日主力净额缓存（push2 被限速时用东财 H5 数据中心补真实资金数据）
_flow_cache: dict[str, tuple[float, dict[str, float]]] = {}
_flow_lock = threading.Lock()
FLOW_CACHE_TTL = 900  # 15 分钟
_enriching = False

_top_flow_cache: dict[str, Any] = {}
_top_flow_expires = 0.0

# 磁盘持久化缓存：东财失败时回退到最近一次成功数据，保证资金字段非空
_RANK_CACHE_FILE = None


def _rank_cache_path() -> Any:
    global _RANK_CACHE_FILE
    if _RANK_CACHE_FILE is None:
        from pathlib import Path
        _RANK_CACHE_FILE = Path(__file__).resolve().parent.parent / "data" / "etf_rank_cache.json"
    return _RANK_CACHE_FILE


def _rank_valid_count(items: list[dict[str, Any]]) -> int:
    """统计含「真实行情」的条数：价格与主力净流入都有效才算。

    用途：判断一批榜单数据是不是盘前/接口异常导致的空壳。
    盘前实测东财会返回 100 条「有代码有名称、但 f2/f3/f62 全是 "-"」的记录，
    条数看似正常，实际没有行情 —— 只看条数会被骗过去。
    """
    n = 0
    for it in items:
        if not isinstance(it, dict):
            continue
        if _num(it.get("price")) is not None and _num(it.get("main_net_flow")) is not None:
            n += 1
    return n


def _save_rank_cache(items: list[dict[str, Any]]) -> None:
    """保存磁盘缓存。

    覆盖判定改为按「有效行情条数」比较（原先只比 len()）：
    盘前东财同样返回 100 条空壳记录，`len(items) < len(existing)` 不成立，
    会把之前盘中存的真实数据冲掉。现在只要新数据的有效条数不多于旧缓存，
    或新数据根本没有有效行情，就直接跳过写入。
    """
    try:
        import json
        path = _rank_cache_path()

        new_valid = _rank_valid_count(items)
        if new_valid == 0:
            logger.info("ETF榜无有效行情（盘前或接口异常），跳过写磁盘缓存以保护既有数据")
            return

        existing = _load_rank_cache()
        if new_valid < _rank_valid_count(existing):
            logger.info(
                "ETF榜有效条数(%d)少于现有缓存(%d)，跳过覆盖",
                new_valid, _rank_valid_count(existing),
            )
            return

        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"saved_at": time.strftime("%Y-%m-%d %H:%M:%S"), "items": items}, f, ensure_ascii=False)
    except Exception as e:
        logger.warning("ETF榜磁盘缓存写入失败: %s", e)


def _load_rank_cache() -> list[dict[str, Any]]:
    """读取磁盘缓存（不限时效，作为资金数据的兜底）。"""
    try:
        import json
        path = _rank_cache_path()
        if path.exists():
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            items = data.get("items") or []
            if items:
                return items
    except Exception as e:
        logger.warning("ETF榜磁盘缓存读取失败: %s", e)
    return []


def _em_params(pz: int, fid: str = "f62", fields: str = "f12,f14,f2,f3,f62,f184") -> dict:
    return {
        "pn": 1, "pz": pz, "po": 1, "np": 1,
        "ut": EM_UT, "fltt": 2, "invt": 2,
        "fid": fid, "fs": ETF_FS, "fields": fields,
    }


def _em_headers() -> dict:
    return {"Referer": EM_REFERER}


def fetch_etf_rank(limit: int | None = None) -> list[dict[str, Any]]:
    """
    获取 ETF 主力净流入榜（含行情字段）。
    返回 [{code, name, price, change_percent, main_net_flow, main_flow_ratio, ...}]
    """
    limit = limit or ETF_TOP_N
    now = time.time()
    global _list_expires
    if _list_cache and _list_expires > now:
        return _list_cache.get("_items", [])

    data = get_json(
        EM_CLIST,
        params=_em_params(min(limit, 500)),
        headers=_em_headers(),
        default=None,
        source="eastmoney_etf_rank",
        retries=1,
        timeout=(3, 8),
    )
    items = []
    if data and data.get("data"):
        for it in (data["data"].get("diff") or []):
            code = str(it.get("f12", "")).strip()
            name = str(it.get("f14", "")).strip()
            if not code:
                continue
            items.append({
                "code": code,
                "name": name,
                # 统一过 _num：东财无数据时这些字段是字符串 "-"，必须在此收敛为 None，
                # 否则下游任何 `or 0` / 算术运算都会踩坑（见 _num 的说明）。
                "price": _num(it.get("f2")),
                "change_percent": _num(it.get("f3")),
                "main_net_flow": _num(it.get("f62")),        # 主力净流入（元）
                "main_flow_ratio": _num(it.get("f184")),     # 主力净占比%
            })

    # 兜底顺序：磁盘缓存（保留真实资金数据）→ 内置清单
    if not items:
        items = _load_rank_cache()
        if items:
            logger.info("东财ETF榜为空，回退磁盘缓存 %d 条", len(items))
        else:
            items = [
                {"code": c, "name": n, "price": None, "change_percent": None,
                 "main_net_flow": None, "main_flow_ratio": None}
                for c, n, _cat in BUILTIN_ETFS
            ]
            logger.warning("东财ETF榜为空且无磁盘缓存，回退内置清单 %d 只", len(items))
    else:
        _save_rank_cache(items)

    _list_cache.clear()
    _list_cache.update({"_items": items[:limit], "_ts": time.strftime("%H:%M:%S")})
    _list_expires = now + ETF_CACHE_TTL
    return items[:limit]


def merge_etf_data(limit: int | None = None, offset: int = 0) -> list[dict[str, Any]]:
    """
    合并 ETF 榜（真实资金数据）+ 内置清单（补齐覆盖），返回前端表格所需完整字段。
    保证榜单不足时也能展示全市场主流 ETF。
    """
    limit = limit or ETF_TOP_N
    rank = fetch_etf_rank(limit)
    # 内置清单补齐：东财榜未覆盖的主流 ETF 追加到尾部（无资金数据）
    seen = {str(r["code"]) for r in rank}
    builtin_extra = [
        {"code": c, "name": n, "price": None, "change_percent": None,
         "main_net_flow": None, "main_flow_ratio": None}
        for c, n, _cat in BUILTIN_ETFS if c not in seen
    ]
    rank = rank + builtin_extra

    if offset >= len(rank):
        return []
    rank = rank[offset:offset + limit]
    codes = [r["code"] for r in rank]
    quotes = fetch_quotes(codes)

    merged = []
    for r in rank:
        code = r["code"].lower()
        q = quotes.get(code, {})
        # 主数据优先用腾讯行情（含盘前昨收），东财榜数据作次选。
        # 全部经 _num 归一化：任一来源都可能是字符串 "-"（见 _num 说明）。
        q_price = _num(q.get("price"))
        r_price = _num(r.get("price"))
        price = q_price if q_price is not None else (r_price if r_price is not None else 0)

        q_chg = _num(q.get("change_percent"))
        r_chg = _num(r.get("change_percent"))
        change_percent = q_chg if q_chg is not None else (r_chg if r_chg is not None else 0)

        flow = _num(r.get("main_net_flow"), 0.0)          # 主力净流入（元）
        flow_ratio = _num(r.get("main_flow_ratio"), 0.0)  # 主力净占比%
        cap = _num(q.get("total_market_cap"), 0.0)

        # 腾讯名称过短或退化为 "ETF" 时，使用榜单/内置名称
        q_name = (q.get("name") or "").strip()
        if len(q_name) > 2 and q_name.lower() != "etf":
            name = q_name
        else:
            name = r.get("name") or code
        merged.append({
            "code": r["code"],
            "name": name,
            "price": price,
            "change_percent": change_percent,
            "turnover_rate": _num(q.get("turnover_rate"), 0.0),
            "volume_ratio": _num(q.get("volume_ratio"), 0.0),
            "range_pct": _num(q.get("amplitude"), 0.0),
            "wb_ratio": _num(q.get("wb_ratio"), 0.0),
            "main_net_flow": flow,
            "main_net_flow_wan": round(flow / 1e4, 2),
            "main_inflow_rate": round(flow_ratio, 2),
            "total_market_cap": round(cap, 2),
            "amount_wan": q.get("amount_wan") or 0,
            "update_time": q.get("time", ""),
        })
    return merged


def _market_prefix(code: str) -> str:
    """东财 secid 市场前缀：5/6/9=沪1，其余=深0。"""
    if code and code[0] in ("5", "6", "9"):
        return "1"
    return "0"


def _fetch_h5_main_flow(code: str) -> float | None:
    """东财 H5 数据中心：单只标的今日主力净额（元），push2 被限速时的真实资金数据。"""
    url = (
        H5_ZJLX_URL
        + f"?secid={_market_prefix(code)}.{code}"
        "&fields=f57,f58,f135,f136,f137,f138,f139,f140,f141,f142,f143,f144,f145,f146,f147,f148,f149,f86"
        "&ut=b2884a393a59ad64002292a3e90d46a5"
    )
    try:
        j = get_json(url, headers={"Referer": "https://emdatah5.eastmoney.com/"}, default=None,
                     source="ef_h5_zjlx", retries=0, timeout=5)
        d = (j or {}).get("data") or {}
        # f137 = 今日主力净额；无数据时为 "-"，统一由 _num 归一化为 None
        return _num(d.get("f137"))
    except Exception:
        return None


def enrich_main_flow(codes: list[str], workers: int = 8) -> dict[str, float]:
    """并发拉取多只 ETF 今日主力净额（元），带 15 分钟缓存。返回 {code: 元}。"""
    global _enriching
    now = time.time()
    out: dict[str, float] = {}
    todo: list[str] = []
    with _flow_lock:
        for c in codes:
            hit = _flow_cache.get(c)
            if hit and now - hit[0] < FLOW_CACHE_TTL:
                out[c] = hit[1]
            else:
                todo.append(c)
    if todo:
        if _enriching:
            # 已有线程在拉取：本次直接返回已缓存部分，避免并发风暴
            return out
        _enriching = True
        try:
            results: dict[str, float] = {}
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futs = {pool.submit(_fetch_h5_main_flow, c): c for c in todo}
                for fut in as_completed(futs):
                    c = futs[fut]
                    try:
                        v = fut.result()
                        if v is not None:
                            results[c] = v
                    except Exception:
                        pass
            with _flow_lock:
                for c, v in results.items():
                    _flow_cache[c] = (time.time(), v)
            out.update(results)
        finally:
            _enriching = False
    return out


def top_flow_etfs(top_n: int = 50) -> list[dict[str, Any]]:
    """ETF 行情 · 主力净流入榜 前 N（按今日主力净额降序，H5 数据补充真实资金）。

    返回: [{code, name, price, change_percent, main_net_yi, main_net_wan, main_ratio}]。
    """
    global _top_flow_cache, _top_flow_expires
    now = time.time()
    key = f"top{top_n}"
    if _top_flow_cache.get("_key") == key and _top_flow_expires > now:
        return _top_flow_cache["_items"]

    rank = fetch_etf_rank(500)
    if not rank:
        rank = [{"code": c, "name": n, "price": None, "change_percent": None,
                 "main_net_flow": None, "main_flow_ratio": None}
                for c, n, _cat in BUILTIN_ETFS]
    codes = [str(r.get("code") or "") for r in rank if r.get("code")]
    flows = enrich_main_flow(codes)

    items = []
    for r in rank:
        code = str(r.get("code") or "")
        if not code:
            continue
        flow = flows.get(code)
        if flow is None:
            flow = _num(r.get("main_net_flow"), 0.0)
        ratio = _num(r.get("main_flow_ratio"))
        items.append({
            "code": code,
            "name": str(r.get("name") or code),
            "price": _num(r.get("price")),
            "change_percent": _num(r.get("change_percent")),
            "main_net_yi": round(flow / 1e8, 4),
            "main_net_wan": round(flow / 1e4, 2),
            "main_ratio": ratio,
        })
    items.sort(key=lambda x: x["main_net_yi"], reverse=True)
    items = items[: max(1, int(top_n))]
    _top_flow_cache = {"_key": key, "_items": items}
    _top_flow_expires = now + FLOW_CACHE_TTL
    return items


def get_etf_by_keyword(keyword: str, top_n: int = 10) -> list[dict[str, Any]]:
    """按代码/名称关键词搜索 ETF（榜单 + 内置清单合并搜索）。"""
    keyword = (keyword or "").strip().lower()
    if not keyword:
        return []

    # 榜单数据（含实时行情）
    hits: list[dict[str, Any]] = []
    seen: set[str] = set()
    for r in merge_etf_data(limit=ETF_TOP_N):
        if keyword in r["code"].lower() or keyword in r["name"].lower():
            hits.append(r)
            seen.add(r["code"])

    # 内置清单兜底（榜单未命中时）
    if len(hits) < top_n:
        codes = [c for c, n, _cat in BUILTIN_ETFS if keyword in c.lower() or keyword in n.lower()]
        codes = [c for c in codes if c not in seen]
        if codes:
            quotes = fetch_quotes(codes)
            for c, n, cat in BUILTIN_ETFS:
                if c in seen or c not in codes:
                    continue
                q = quotes.get(c.lower(), {})
                hits.append({
                    "code": c, "name": q.get("name") or n,
                    "price": _num(q.get("price"), 0.0),
                    "change_percent": _num(q.get("change_percent"), 0.0),
                    "turnover_rate": _num(q.get("turnover_rate"), 0.0),
                    "volume_ratio": _num(q.get("volume_ratio"), 0.0),
                    "range_pct": _num(q.get("amplitude"), 0.0),
                    "wb_ratio": _num(q.get("wb_ratio"), 0.0),
                    "main_net_flow": 0, "main_net_flow_wan": 0, "main_inflow_rate": 0,
                    "total_market_cap": _num(q.get("total_market_cap"), 0.0),
                    "amount_wan": _num(q.get("amount_wan"), 0.0),
                    "update_time": q.get("time", ""),
                })
    return hits[:top_n]
