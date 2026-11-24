# -*- coding: utf-8 -*-
"""
市场概览 · 主线情绪复盘数据聚合。
采集：A股指数KPI（腾讯）+ 涨跌家数/涨停池/跌停池/炸板池（东财）+ 行业资金（同花顺 hyzjl）
+ 全球指数，规则计算情绪温度、涨停梯队、板块强弱、主线识别、预警、隔夜判断。
"""
from __future__ import annotations

import logging
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from typing import Any

from data_sources.data_center import fetch_module
from data_sources.global_indexes import fetch_global_indexes
from data_sources.http import get, get_json
from data_sources.kline import compute_ma, fetch_klines

logger = logging.getLogger(__name__)

EM_UT = "bd1d9ddb04089700cf9c27f6f7426281"
EM_ZT_UT = "7eea3edcaed734bea9cbfc24409ed989"
EM_HEADERS = {"Referer": "https://quote.eastmoney.com/"}

_cache: dict[str, Any] = {}
_cache_expires = 0.0
CACHE_TTL = 60

# A股主要指数（腾讯格式）：上证指数 / 创业板指 / 沪深300 / 科创50 / 中证1000
A_INDEXES = [
    ("sh000001", "上证指数"),
    ("sz399006", "创业板指"),
    ("sh000300", "沪深300"),
    ("sh000688", "科创50"),
    ("sh000852", "中证1000"),
]
# 额外拉取深证成指用于两市成交额计算（不在大盘速览展示）
AMT_INDEXES = [("sz399001", "深证成指")]


def _trade_date() -> str:
    """最近交易日（YYYYMMDD）：周末回退到周五。"""
    d = datetime.now()
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d.strftime("%Y%m%d")


def _fetch_a_indexes() -> list[dict[str, Any]]:
    """腾讯行情取 A 股指数现价/涨幅/成交额（含深证成指用于成交额计算）。"""
    symbols = ",".join(sym for sym, _ in A_INDEXES + AMT_INDEXES)
    resp = get(f"https://qt.gtimg.cn/q={symbols}", timeout=(5, 10), source="tencent_a_index")
    result = []
    if not resp.ok:
        return result
    for line in resp.text.strip().split(";"):
        line = line.strip()
        if not line or "=" not in line:
            continue
        key, raw = line.split("=", 1)
        raw = raw.strip().strip('"').strip("'")
        parts = raw.split("~")
        if len(parts) < 40:
            continue
        code = key.replace("v_", "").strip()
        name = parts[1]
        try:
            price = float(parts[3])
            chg = float(parts[32])
            amount = float(parts[37]) / 1e4  # 万 → 亿
        except (TypeError, ValueError):
            continue
        result.append({"code": code, "name": name, "price": price, "change_percent": chg,
                       "amount_yi": round(amount, 1)})
    return result


def _display_indexes(indexes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """大盘速览仅展示 A_INDEXES 对应指数（过滤深证成指等成交额辅助指数）。"""
    display_codes = {c for c, _ in A_INDEXES}
    return [i for i in indexes if i["code"] in display_codes]


def _fetch_index_chg5(code: str) -> float | None:
    """指数近 5 日涨幅（新浪日K）。"""
    try:
        rows = fetch_klines("", scale=240, limit=10, sina_symbol=code)
        if len(rows) < 6:
            return None
        return round((rows[-1]["close"] / rows[-6]["close"] - 1) * 100, 2)
    except Exception:
        return None


def _fetch_market_stats() -> dict[str, int]:
    """全市场涨跌家数（东财）。"""
    out = {"up": 0, "down": 0, "flat": 0}
    try:
        for secid in ("1.000001", "0.399001"):
            d = get_json(
                "https://push2.eastmoney.com/api/qt/ulist.np/get",
                params={"fltt": 2, "invt": 2, "secids": secid,
                        "fields": "f104,f105,f106", "ut": EM_UT},
                headers=EM_HEADERS, default=None, source="em_stats", retries=2, timeout=(3, 6),
            )
            diff = ((d or {}).get("data") or {}).get("diff") or []
            if diff:
                out["up"] += int(diff[0].get("f104") or 0)
                out["down"] += int(diff[0].get("f105") or 0)
                out["flat"] += int(diff[0].get("f106") or 0)
    except Exception as e:
        logger.warning("涨跌家数获取失败: %s", e)
    return out


def _fetch_zt_pool(pool_type: str = "zt") -> list[dict[str, Any]]:
    """东财涨停/跌停/炸板池。pool_type: zt/dt/zb"""
    api = {"zt": "getTopicZTPool", "dt": "getTopicDTPool", "zb": "getTopicZBPool"}[pool_type]
    date = _trade_date()
    data = get_json(
        f"https://push2ex.eastmoney.com/{api}",
        params={"ut": EM_ZT_UT, "dpt": "wz.ztzt", "Pageindex": 0, "pagesize": 200,
                "sort": "fbt:asc", "date": date},
        headers=EM_HEADERS, default=None, source=f"em_{pool_type}_pool", retries=1, timeout=(4, 8),
    )
    pool = ((data or {}).get("data") or {}).get("pool") or []
    result = []
    for it in pool:
        result.append({
            "code": str(it.get("c") or ""),
            "name": it.get("n") or "",
            "change_percent": round(float(it.get("zdp") or 0), 2),
            "lbc": int(it.get("lbc") or 0),  # 连板数
            "amount_yi": round(float(it.get("amount") or 0) / 1e8, 2),
            "turnover": round(float(it.get("hs") or 0), 2),
        })
    return result


def _emotion_score(stats: dict, zt: list, dt: list, zb: list, max_lbc: int, indexes: list) -> tuple[int, str, list[dict]]:
    """情绪温度评分（0-100）+ 等级 + 分项。"""
    up, down = stats["up"], stats["down"]
    total = up + down or 1
    up_ratio = up / total

    # 分项得分
    s_breadth = min(30, int(up_ratio * 30 / 0.65))  # 广度（65% 上涨≈满分）
    s_zt = min(25, int(len(zt) / 80 * 25))          # 涨停强度（80 家≈满分）
    s_lbc = min(20, max_lbc * 3)                    # 连板高度（5板=15, 7板+=21→20）
    seal_total = len(zt) + len(zb)
    seal_rate = len(zt) / seal_total if seal_total else 0.7
    s_seal = min(15, int(seal_rate * 15 / 0.75))    # 封板率（75%≈满分）
    sh = next((i for i in indexes if i["code"] == "sh000001"), None)
    s_index = 10 if (sh and sh["change_percent"] > 0.5) else (5 if (sh and sh["change_percent"] > 0) else 0)
    score = max(0, min(100, s_breadth + s_zt + s_lbc + s_seal + s_index))

    if score >= 80:
        level = "亢奋"
    elif score >= 65:
        level = "偏热"
    elif score >= 50:
        level = "温热"
    elif score >= 35:
        level = "偏冷"
    else:
        level = "冰点"

    items = [
        {"k": "涨停家数", "v": str(len(zt)), "s": f"跌停 {len(dt)} 家，炸板 {len(zb)} 家", "tone": "up" if len(zt) >= 50 else "flat"},
        {"k": "最高连板", "v": f"{max_lbc} 板" if max_lbc else "--", "s": _lbc_tip(max_lbc), "tone": "up" if max_lbc >= 4 else "flat"},
        {"k": "封板率", "v": f"{seal_rate*100:.0f}%", "s": f"涨停 {len(zt)} / 炸板 {len(zb)}", "tone": "up" if seal_rate >= 0.7 else "flat"},
        {"k": "昨日涨停表现", "v": "—", "s": "盘中数据", "tone": "flat"},
        {"k": "上涨占比 / 市场广度", "v": f"{up_ratio*100:.0f}%", "s": f"{up} 涨 vs {down} 跌", "tone": "up" if up_ratio >= 0.55 else ("down" if up_ratio < 0.45 else "flat")},
    ]
    return score, level, items


def _lbc_tip(max_lbc: int) -> str:
    if max_lbc >= 6:
        return "高度打开，情绪亢奋"
    if max_lbc >= 4:
        return "梯队完整，短线可参与"
    if max_lbc >= 2:
        return "高度受限，谨慎接力"
    return "无连板高度，情绪低迷"


def _ladder(zt: list) -> list[dict[str, Any]]:
    """涨停梯队：按连板数分层。"""
    by_lbc: dict[int, list[dict]] = {}
    for s in zt:
        by_lbc.setdefault(max(s["lbc"], 1), []).append(s)
    rows = []
    for lbc in sorted(by_lbc.keys(), reverse=True):
        rows.append({"lbc": lbc, "stocks": sorted(by_lbc[lbc], key=lambda x: -x["amount_yi"])})
    return rows


def _sectors() -> tuple[list[dict], list[dict], list[dict], list[dict]]:
    """行业资金净流入/流出（hyzjl 净额正/倒序）。板块涨跌榜已随市场概览改版下线。"""
    def f(row, key):
        try:
            return float(str(row.get(key, "0")).replace("%", "").replace("+", ""))
        except (TypeError, ValueError):
            return 0.0

    # 资金流向榜：hyzjl 净额降序（流入）+ 升序（流出）
    def _net_list(order: str, n: int) -> list[dict]:
        rr = fetch_module("hyzjl", board="", field="je", order=order)
        return [{"name": row.get("行业", ""), "chg": f(row, "涨跌幅"), "net": f(row, "净额(亿)"),
                 "leader": row.get("领涨股", "")}
                for row in (rr.get("rows") or [])[:n] if row.get("行业")]

    top_net = _net_list("desc", 4)
    bot_net = _net_list("asc", 4)
    return [], [], top_net, bot_net


def _mainlines(top_net: list[dict], top_chg: list[dict], ladder_rows: list[dict]) -> list[dict]:
    """主线识别（规则）：资金净流入 Top 行业 + 涨停梯队佐证。"""
    lines = []
    # 真主线：资金净额第一 + 领涨
    if top_net:
        first = top_net[0]
        in_ladder = any(first["leader"] and first["leader"] in s.get("name", "")
                        for row in ladder_rows for s in row["stocks"])
        strength = 5 if (in_ladder and first["net"] > 10) else (4 if first["net"] > 5 else 3)
        lines.append({
            "type": "true", "title": f"{first['name']} —— 资金主线",
            "tag": f"强度 {'★' * strength}",
            "points": [
                f"主力净流入 {first['net']:+.1f} 亿，全行业第一",
                f"板块涨 {first['chg']:+.2f}%，领涨股 {first['leader'] or '--'}",
                "梯队验证：" + ("涨停榜有席位" if in_ladder else "涨停榜暂无席位，持续性待观察"),
            ],
        })
    # 次级主线：涨幅第一
    if top_chg:
        c = top_chg[0]
        if not top_net or c["name"] != top_net[0]["name"]:
            lines.append({
                "type": "sub", "title": f"{c['name']} —— 轮动热点", "tag": "强度 ★★★",
                "points": [
                    f"板块涨 {c['chg']:+.2f}%，领涨股 {c['leader'] or '--'}",
                    f"主力净额 {c['net']:+.1f} 亿",
                    "定性：可参与轮动，需资金持续性验证",
                ],
            })
    return lines


def _warnings(stats: dict, zt: list, dt: list, bot_net: list, indexes: list, max_lbc: int) -> list[dict]:
    """延续性预警（规则）。"""
    warns = []
    sh = next((i for i in indexes if i["code"] == "sh000001"), None)
    cy = next((i for i in indexes if i["code"] == "sz399006"), None)
    # 高位板块资金撤离
    if bot_net and bot_net[0]["net"] < -50:
        warns.append({"lv": "hi", "t": f"{bot_net[0]['name']} 板块资金大幅撤离",
                      "d": f"主力单日净流出 {bot_net[0]['net']:.1f} 亿，热度≠资金，谨防高位反抽出货。"})
    # 指数分化
    if sh and cy and sh["change_percent"] > 0.3 and cy["change_percent"] < -1:
        warns.append({"lv": "md", "t": "指数严重分化，权重护盘掩盖个股风险",
                      "d": f"上证 {sh['change_percent']:+.2f}% vs 创业板 {cy['change_percent']:+.2f}%，赚钱效应只在少数方向。"})
    # 情绪冰点
    if len(zt) < 30:
        warns.append({"lv": "hi", "t": "涨停家数过少，情绪接近冰点",
                      "d": f"今日涨停仅 {len(zt)} 家，短线接力风险大，控制仓位。"})
    # 连板高度不足
    if 0 < max_lbc <= 2:
        warns.append({"lv": "md", "t": "连板高度受限，接力情绪偏弱",
                      "d": f"最高仅 {max_lbc} 板，梯队断层明显，追高风险大于机会。"})
    return warns


def collect_emotion() -> dict[str, Any]:
    """聚合市场概览复盘全部数据。

    并行化说明（原实现全部串行，冷启动 20~40s）：
      第一层：5 个指数的 5 日涨幅（逐个请求新浪）+ 涨跌统计 + 3 个涨停池
              + 行业板块资金 + 全球指数，彼此无依赖 → 一次性并发提交
      第二层：情绪温度 / 梯队 / 主线 / 预警 均为纯本地计算，不涉及网络
    并发度上限 10，避免把上游接口打限速（东财/新浪对本机 IP 有间歇限速）。
    """
    indexes = _fetch_a_indexes()

    with ThreadPoolExecutor(max_workers=10) as pool:
        # 6 个指数的 5 日涨幅（原为串行 for 循环，是冷启动最大头）
        chg5_futures = {idx["code"]: pool.submit(_fetch_index_chg5, idx["code"]) for idx in indexes}

        f_stats = pool.submit(_fetch_market_stats)
        f_zt = pool.submit(_fetch_zt_pool, "zt")
        f_dt = pool.submit(_fetch_zt_pool, "dt")
        f_zb = pool.submit(_fetch_zt_pool, "zb")
        f_sectors = pool.submit(_sectors)
        f_global = pool.submit(fetch_global_indexes)

        # 回收：任一子任务异常都不应拖垮整个概览页，按空数据降级
        def _safe(fut, default):
            try:
                return fut.result()
            except Exception as e:
                logger.warning("概览采集子任务失败（降级为空）: %s", e)
                return default

        for idx in indexes:
            idx["chg5"] = _safe(chg5_futures[idx["code"]], None)

        stats = _safe(f_stats, {})
        zt = _safe(f_zt, [])
        dt = _safe(f_dt, [])
        zb = _safe(f_zb, [])
        sectors = _safe(f_sectors, ([], [], [], []))
        try:
            global_idx = f_global.result()
        except Exception:
            global_idx = []

    top_chg, bot_chg, top_net, bot_net = sectors
    max_lbc = max((s["lbc"] for s in zt), default=0)

    # —— 以下均为纯本地计算 ——
    score, level, items = _emotion_score(stats, zt, dt, zb, max_lbc, indexes)
    ladder_rows = _ladder(zt)
    mainlines = _mainlines(top_net, top_chg, ladder_rows)
    warns = _warnings(stats, zt, dt, bot_net, indexes, max_lbc)

    # 两市成交额（上证 + 深证）
    sh_amt = next((i["amount_yi"] for i in indexes if i["code"] == "sh000001"), 0)
    sz_amt = next((i["amount_yi"] for i in indexes if i["code"] == "sz399001"), 0)
    total_amt = round((sh_amt + sz_amt) / 1e4, 2)  # 亿 → 万亿

    return {
        "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "trade_date": _trade_date(),
        "indexes": _display_indexes(indexes),
        "stats": stats,
        "total_amt_wy": total_amt,
        "zt": zt, "dt_count": len(dt), "zb_count": len(zb),
        "ladder": ladder_rows,
        "max_lbc": max_lbc,
        "emotion": {"score": score, "level": level, "items": items},
        "top_chg": top_chg, "bot_chg": bot_chg,
        "top_net": top_net, "bot_net": bot_net,
        "mainlines": mainlines,
        "warnings": warns,
        "global_indexes": global_idx,
    }


def get_emotion(force: bool = False) -> dict[str, Any]:
    """带缓存的入口。"""
    global _cache_expires
    now = time.time()
    if _cache and _cache_expires > now and not force:
        return _cache
    data = collect_emotion()
    _cache.clear()
    _cache.update(data)
    _cache_expires = now + CACHE_TTL
    return data
