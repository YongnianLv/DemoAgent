# -*- coding: utf-8 -*-
"""
每日机会引擎 —— 把「三类策略信号」和「资金方向」聚合到一张榜上。

为什么要有这一层：
  原来 B/S（资金共振）只能单只看，K线做多 / 5 分钟放量只写进信号日志里等用户去监控页翻。
  用户真正想知道的是「今天有什么机会」——这需要跨标的、跨策略地把信号汇到一起，
  并且说明「涨得最好的那批 ETF 到底有没有主力资金跟进」。

三类信号的性质不同，这里统一成同一种结构（kind + side + score）：
  · bs      资金共振 B/S —— 日线级，可回看近 N 日（来自 resonance.compute_signal_marks_and_details）
  · kline   K线做多     —— 当前状态（最近两根 30m 阳线 + 站上 MA50 + MA50 上行）
  · volume  5分钟放量   —— 当前状态（最新 5m 量 ≥ 前一根 N 倍），方向按当根 K 阴阳判断

候选池 = 主力资金榜 + 今日涨幅榜 + 监控池（去重后最多 MAX_CODES 只）。
涨幅榜单独输出 movers：涨得多的 ETF 若主力净流出，就是「价涨资金撤」的背离，比涨幅本身更有信息量。

性能：单只标的最多 3 次网络取数（日K + 30m/60m + 5m），冷启动 10-25 秒。
      所以接口永远秒回缓存 + warming，真正的扫描在后台线程里做。
"""
from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout, as_completed
from datetime import datetime, timedelta
from typing import Any

logger = logging.getLogger(__name__)

CACHE_TTL = 240          # 扫描结果缓存 4 分钟（盘中变化快，但单只要几秒，不能太短）
MAX_CODES = 28           # 一次最多扫多少只（再多，数据源不稳时整体会被拖垮）
WORKERS = 5              # 并发度：再高容易把东财/新浪打到限速
MAX_DAYS = 7             # B/S 最多回看几个自然日
PER_CODE_TIMEOUT = 28    # 单只扫描上限，超时跳过（数据源限速时避免整体卡死）
TOTAL_TIMEOUT = 75       # 整轮扫描上限

_cache: dict[str, Any] = {
    "at": 0.0, "items": [], "bs_rows": [], "movers": {}, "groups": {},
    "scanned": 0, "updated_at": "", "codes": [], "session": "", "session_label": "",
}
_lock = threading.Lock()
_warming = False

# 与 journal 里的 signal_type 对齐
STRATEGY_LABELS = {
    "1h_ma_long": "K线做多",
    "volume_5m": "5分钟放量",
    "resonance_daily": "日线共振",
}

KIND_LABEL = {
    "bs": "资金共振",
    "kline": "K线做多",
    "volume": "5分钟放量",
}

SESSION_LABELS = {
    "pre": "盘前",
    "trading": "盘中",
    "lunch": "午间",
    "post": "盘后",
    "closed": "休市",
}


# --------------------------------------------------------------------------
# 交易时段
# --------------------------------------------------------------------------

def current_session(now: datetime | None = None) -> str:
    """返回 pre / trading / lunch / post / closed。

    只按时间判断，不含节假日日历（节假日会显示为「盘中」但数据不更新，
    前端另有 trading_session 字段区分）。这里用于文案与 Agent 提示。
    """
    now = now or datetime.now()
    if now.weekday() >= 5:
        return "closed"
    t = now.time()
    if t < datetime.strptime("09:15", "%H:%M").time():
        return "pre"
    if t <= datetime.strptime("11:30", "%H:%M").time():
        return "trading"
    if t < datetime.strptime("13:00", "%H:%M").time():
        return "lunch"
    if t <= datetime.strptime("15:00", "%H:%M").time():
        return "trading"
    return "post"


# --------------------------------------------------------------------------
# 候选池
# --------------------------------------------------------------------------

def _rank_rows() -> list[dict[str, Any]]:
    """东财 ETF 榜（含涨幅与主力净额）。失败返回空列表。"""
    try:
        from data_sources.etf import fetch_etf_rank
        return fetch_etf_rank(200) or []
    except Exception as e:
        logger.warning("机会榜取 ETF 排行失败: %s", e)
        return []


def _candidate_codes(rank: list[dict[str, Any]]) -> list[str]:
    """候选池：主力资金榜 + 今日涨幅榜 + 监控池。"""
    codes: list[str] = []

    try:
        from data_sources.etf import top_flow_etfs
        codes += [e["code"] for e in top_flow_etfs(18) if e.get("code")]
    except Exception as e:
        logger.warning("机会榜取 ETF 资金榜失败: %s", e)

    # 涨幅榜（只取有真实涨幅的，避免盘前全是 None）
    ranked = [r for r in rank if r.get("change_percent") is not None and r.get("code")]
    ranked.sort(key=lambda r: float(r.get("change_percent") or 0), reverse=True)
    codes += [r["code"] for r in ranked[:14]]

    try:
        from services.watchlist import load_watchlist
        pool = load_watchlist() or {}
        codes += [s["code"] for s in (pool.get("stocks") or []) if s.get("code")]
    except Exception as e:
        logger.debug("机会榜取监控池失败: %s", e)

    seen: set[str] = set()
    out: list[str] = []
    for c in codes:
        c = str(c).strip()
        if c and c not in seen:
            seen.add(c)
            out.append(c)
    return out[:MAX_CODES]


def _recent_journal() -> dict[str, list[str]]:
    """近 3 日的其他策略信号：{code: ['K线做多', '5分钟放量']}，用于算共振。"""
    out: dict[str, list[str]] = {}
    try:
        from services.journal import list_signals
        for s in list_signals(None, 300):
            code = str(s.get("code") or "")
            if not code:
                continue
            label = STRATEGY_LABELS.get(s.get("signal_type"), "")
            if not label:
                continue
            bucket = out.setdefault(code, [])
            if label not in bucket:
                bucket.append(label)
    except Exception as e:
        logger.debug("读取信号日志失败: %s", e)
    return out


# --------------------------------------------------------------------------
# 单只标的扫描
# --------------------------------------------------------------------------

def _today_flow(code: str) -> dict[str, Any]:
    """今日实时资金（接口日期必须是今天，否则返回空）。

    机会榜的 B/S 是日线口径：盘中当天日线未确认，信号日期只能停在上一交易日。
    行里补一条「今日主力净占比」，用户才看得到今天资金在往哪走，
    而不是误以为整页数据都是昨天的。
    """
    try:
        from data_sources.fund_flow import get_fund_flow
        flow = get_fund_flow(code) or {}
        today = flow.get("today") or {}
        if str(today.get("date") or "")[:10] == datetime.now().strftime("%Y-%m-%d"):
            return today
    except Exception as e:
        logger.debug("读取今日资金失败 %s: %s", code, e)
    return {}


def _scan_bs(code: str, since: str, name: str) -> tuple[list[dict[str, Any]], str]:
    """资金共振 B/S（日线级）。返回 (items, name)。"""
    from data_sources.resonance import compute_signal_marks_and_details

    marks, details = compute_signal_marks_and_details(code)
    if not marks:
        return [], name

    hits = [(d, m) for d, m in marks.items() if d >= since]
    if not hits:
        return [], name

    hits.sort(key=lambda x: x[0], reverse=True)

    today = _today_flow(code)
    items: list[dict[str, Any]] = []
    for date, mark in hits[:3]:                       # 一只最多贡献 3 条，避免刷屏
        det = details.get(date) or {}
        name = name or det.get("name") or ""
        is_buy = "B" in str(mark)
        ratio = det.get("main_ratio")
        items.append({
            "code": code,
            "name": "",
            "kind": "bs",
            "side": "buy" if is_buy else "sell",
            "label": "B 买点" if is_buy else "S 卖点",
            "mark": mark,
            "date": date,
            "time": "",
            "price": det.get("close"),
            "main_ratio": ratio,
            "main_net_yi": det.get("main_net_yi"),
            # 今日盘中资金（date=今天才有值）；前端用它区分「信号日」与「今天」
            "today_ratio": today.get("main_ratio"),
            "today_net_yi": today.get("main_net_yi"),
            "today_date": today.get("date") or "",
            "detail": f"主力净占比 {float(ratio or 0):+.2f}%",
            "reason": det.get("reason") or "",
            "strategies": [],
            "base_score": 80 if is_buy else 55,
        })
    return items, name


def _scan_kline(code: str, since: str, name: str) -> tuple[list[dict[str, Any]], str]:
    """K线做多（当前状态：双阳 + 高低点抬高 + 站上 MA50 + MA50 向上）。"""
    from data_sources.kline import check_long_signal

    sig = check_long_signal(code)
    if not sig:
        return [], name

    kt = str(sig.get("kline_time") or "")
    date = kt[:10] if len(kt) >= 10 else datetime.now().strftime("%Y-%m-%d")
    if date < since:
        return [], name

    return [{
        "code": code,
        "name": "",
        "kind": "kline",
        "side": "buy",
        "label": "K线做多",
        "mark": "K",
        "date": date,
        "time": kt[11:16] if len(kt) >= 16 else "",
        "price": sig.get("price"),
        "main_ratio": None,
        "main_net_yi": None,
        "detail": f"站上 1h MA50（{sig.get('ma_1h')}）",
        "reason": "",
        "strategies": [],
        "base_score": 72,
    }], name


def _scan_volume(code: str, since: str, name: str) -> tuple[list[dict[str, Any]], str]:
    """5 分钟放量（方向按当根 K 线阴阳判断：放量上攻 / 放量下杀）。"""
    from data_sources.kline import check_volume_spike

    sig = check_volume_spike(code)
    if not sig:
        return [], name

    kt = str(sig.get("kline_time") or "")
    date = kt[:10] if len(kt) >= 10 else datetime.now().strftime("%Y-%m-%d")
    if date < since:
        return [], name

    up = str(sig.get("direction") or "up") == "up"
    mult = float(sig.get("volume_multiple") or 0)
    return [{
        "code": code,
        "name": "",
        "kind": "volume",
        "side": "buy" if up else "sell",
        "label": "放量上攻" if up else "放量下杀",
        "mark": "V",
        "date": date,
        "time": kt[11:16] if len(kt) >= 16 else "",
        "price": sig.get("price"),
        "main_ratio": None,
        "main_net_yi": None,
        "detail": f"量能 {mult:.1f} 倍于前一根",
        "reason": "",
        "strategies": [],
        "base_score": 60 if up else 48,
    }], name


def _scan_one(code: str, since: str, name_hint: str) -> list[dict[str, Any]]:
    """扫描单只标的的三类信号。任一子项失败不影响其他子项。"""
    items: list[dict[str, Any]] = []
    name = name_hint

    for fn in (_scan_bs, _scan_kline, _scan_volume):
        try:
            got, name = fn(code, since, name)
            items.extend(got)
        except Exception as e:
            logger.debug("机会扫描 %s 的 %s 失败: %s", code, fn.__name__, e)

    for it in items:
        it["name"] = name
    return items


# --------------------------------------------------------------------------
# 涨幅榜（资金方向）
# --------------------------------------------------------------------------

def _build_movers(rank: list[dict[str, Any]]) -> dict[str, Any]:
    """今日涨幅榜 + 主力资金，回答「涨得最好的是谁，钱有没有跟上」。"""
    valid = [r for r in rank if r.get("change_percent") is not None and r.get("code")]
    if not valid:
        return {"gainers": [], "laggards": [], "up_count": 0, "down_count": 0,
                "flow_text": "", "flow_yi": 0.0}

    def pack(r: dict[str, Any]) -> dict[str, Any]:
        flow = r.get("main_net_flow")
        return {
            "code": str(r.get("code") or ""),
            "name": str(r.get("name") or ""),
            "price": r.get("price"),
            "change_pct": r.get("change_percent"),
            "main_net_yi": round(float(flow) / 1e8, 2) if flow is not None else None,
            "main_ratio": r.get("main_flow_ratio"),
        }

    asc = sorted(valid, key=lambda r: float(r.get("change_percent") or 0))
    gainers = [pack(r) for r in reversed(asc[-8:])]        # 涨幅最大 8 只
    laggards = [pack(r) for r in asc[:5]]                  # 跌幅最大 5 只

    up = sum(1 for r in valid if float(r.get("change_percent") or 0) > 0)
    down = sum(1 for r in valid if float(r.get("change_percent") or 0) < 0)

    flow_sum = 0.0
    for r in gainers:
        if r.get("main_net_yi") is not None:
            flow_sum += float(r["main_net_yi"])

    if flow_sum > 0.3 and up > down:
        if flow_sum < 1.0 and len(gainers) >= 5:
            text = f"涨幅榜资金净流入 {flow_sum:.2f} 亿，体量偏小，更像情绪推动"
        else:
            text = f"涨幅榜资金净流入 {flow_sum:.2f} 亿，上涨有主力资金支撑"
    elif flow_sum < -0.3:
        text = f"涨幅榜资金净流出 {abs(flow_sum):.2f} 亿，价涨钱走需警惕背离"
    else:
        text = f"涨幅榜资金基本平衡（{flow_sum:+.2f} 亿），方向待确认"

    return {
        "gainers": gainers,
        "laggards": laggards,
        "up_count": up,
        "down_count": down,
        "flow_yi": round(flow_sum, 2),
        "flow_text": text,
    }


# --------------------------------------------------------------------------
# 整轮扫描
# --------------------------------------------------------------------------

def _decorate(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """按 code 补共振标签与最终得分。"""
    by_code: dict[str, list[dict[str, Any]]] = {}
    for it in items:
        by_code.setdefault(it["code"], []).append(it)

    today = datetime.now().strftime("%Y-%m-%d")
    yesterday = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")

    for code, group in by_code.items():
        for it in group:
            # 只把「同一天 + 同方向」的信号算作共振；同一天的反向信号是分歧，要单独提示
            same_day = [x for x in group if x is not it and x.get("date") == it.get("date")]
            same_side = [KIND_LABEL[x["kind"]] for x in same_day if x["side"] == it["side"]]
            opposite = [KIND_LABEL[x["kind"]] for x in same_day if x["side"] != it["side"]]
            it["confluence"] = list(dict.fromkeys(same_side))
            it["conflict"] = list(dict.fromkeys(opposite))

            score = float(it.get("base_score") or 50)
            if it["confluence"]:
                score += 16
            if it["conflict"]:
                score -= 6                       # 多空分歧降权，但保留展示
            if abs(float(it.get("main_ratio") or 0)) > 1:
                score += min(abs(float(it.get("main_ratio") or 0)), 10)
            if it.get("date") == today:
                score += 8
            elif it.get("date") == yesterday:
                score += 4
            it["score"] = round(score, 1)
    return items


def _refresh() -> None:
    """后台扫描一次并写入缓存。"""
    global _warming
    started = time.time()
    try:
        rank = _rank_rows()
        movers = _build_movers(rank)
        codes = _candidate_codes(rank)

        if not codes:
            _cache.update(at=time.time(), items=[], bs_rows=[], groups={}, movers=movers,
                          scanned=0, updated_at=datetime.now().strftime("%H:%M"), codes=[])
            return

        # 名字从榜单反查，省一轮行情请求
        name_map = {str(r.get("code")): str(r.get("name") or "") for r in rank if r.get("code")}
        since = (datetime.now() - timedelta(days=MAX_DAYS)).strftime("%Y-%m-%d")
        journal = _recent_journal()

        items: list[dict[str, Any]] = []
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            futs = {pool.submit(_scan_one, c, since, name_map.get(c, "")): c for c in codes}
            try:
                for fut in as_completed(futs, timeout=TOTAL_TIMEOUT):
                    code = futs[fut]
                    try:
                        items.extend(fut.result(timeout=PER_CODE_TIMEOUT))
                    except Exception as e:
                        logger.debug("机会扫描跳过 %s: %s", code, e)
            except FutureTimeout:
                logger.warning("机会扫描整体超时，已完成的 %d 条先用着", len(items))

        for it in items:
            if not it.get("name"):
                it["name"] = name_map.get(it["code"]) or it["code"]
            # 合并信号日志里的共振（K线/放量由调度器写入，这里作补充）
            extra = [x for x in (journal.get(it["code"]) or []) if x not in it["strategies"]]
            if extra:
                it["strategies"] = (it.get("strategies") or []) + extra

        items = _decorate(items)
        # 排序即产品逻辑：买点（B/S）→ K线做多 → 放量 → 卖点。
        # 不按 score 混排，否则放量信号会把用户最关心的 B 买点挤到下面。
        kind_rank = {"bs": 0, "kline": 1, "volume": 2}
        items.sort(key=lambda r: (
            0 if r["side"] == "buy" else 1,
            kind_rank.get(r["kind"], 9),
            -float(r.get("score") or 0),
        ))

        groups = {
            "bs_buy": [r for r in items if r["kind"] == "bs" and r["side"] == "buy"],
            "bs_sell": [r for r in items if r["kind"] == "bs" and r["side"] == "sell"],
            "kline": [r for r in items if r["kind"] == "kline"],
            "volume": [r for r in items if r["kind"] == "volume"],
        }
        # B/S 兼容旧结构（agent 工具与旧接口读 rows）
        bs_rows = [{
            "code": r["code"], "name": r["name"], "date": r["date"], "mark": r.get("mark"),
            "main_ratio": r.get("main_ratio"), "main_net_yi": r.get("main_net_yi"),
            "close": r.get("price"), "reason": r.get("reason"),
            "strategies": (r.get("confluence") or []) + (r.get("strategies") or []),
        } for r in (groups["bs_buy"] + groups["bs_sell"])]
        bs_rows.sort(key=lambda r: (0 if "B" in str(r.get("mark")) else 1, r.get("date") or ""),
                     reverse=False)

        session = current_session()
        _cache.update(
            at=time.time(), items=items[:120], bs_rows=bs_rows[:80], groups=groups,
            movers=movers, scanned=len(codes), codes=codes,
            updated_at=datetime.now().strftime("%Y-%m-%d %H:%M"),
            session=session, session_label=SESSION_LABELS.get(session, ""),
        )

        # 研判账本：机会榜当日快照（按日期幂等覆盖，不阻塞、失败不影响扫描）
        try:
            from services.predictions import record_prediction
            record_prediction({
                "key": f"opp:{datetime.now():%Y-%m-%d}",
                "kind": "opportunities",
                "phase": session,
                "date": datetime.now().strftime("%Y-%m-%d"),
                "headline": (
                    f"机会榜 {len(items)} 条：B {len(groups['bs_buy'])} / K线 "
                    f"{len(groups['kline'])} / 放量 {len(groups['volume'])} / S {len(groups['bs_sell'])}"
                ),
                "actions": [f"{r.get('name')}·{r.get('kind')}" for r in items[:5]],
                "digest": movers.get("flow_text", ""),
            })
        except Exception as e:
            logger.debug("机会榜落账失败: %s", e)

        logger.info("机会扫描完成：%d 只 → %d 条信号（B %d / K线 %d / 放量 %d / S %d），耗时 %.1fs",
                    len(codes), len(items), len(groups["bs_buy"]), len(groups["kline"]),
                    len(groups["volume"]), len(groups["bs_sell"]), time.time() - started)
    except Exception as e:
        logger.warning("机会扫描异常: %s", e)
    finally:
        with _lock:
            _warming = False


def _ensure_refresh() -> None:
    global _warming
    with _lock:
        if _warming:
            return
        _warming = True
    threading.Thread(target=_refresh, daemon=True, name="opp-scan").start()


def _payload(days: int, limit: int) -> dict[str, Any]:
    since = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
    items = [r for r in (_cache.get("items") or []) if (r.get("date") or "") >= since]
    groups = _cache.get("groups") or {}
    bs_rows = [r for r in (_cache.get("bs_rows") or []) if (r.get("date") or "") >= since]

    # 计数用「窗口内全量」，返回条数才受 limit 限制；
    # 否则 limit=8 时会把计数也截到 8，Agent 会以为真的只有 8 个信号。
    def window(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [r for r in rows if (r.get("date") or "") >= since]

    full = {
        "bs_buy": window(groups.get("bs_buy") or []),
        "bs_sell": window(groups.get("bs_sell") or []),
        "kline": window(groups.get("kline") or []),
        "volume": window(groups.get("volume") or []),
    }

    session = _cache.get("session") or current_session()
    # 时间口径拆开给前端：行情/扫描是「此刻」，B/S 是「已确认的日线」。
    # 不拆开时用户只会看到一排 11-09，从而判定整页数据滞后。
    bs_dates = [str(r.get("date") or "") for r in bs_rows if r.get("date")]
    return {
        "items": items[:limit],
        "groups": {k: v[:limit] for k, v in full.items()},
        "counts": {k: len(v) for k, v in full.items()},
        "rows": bs_rows[:limit],                       # 兼容旧调用方（只含 B/S）
        "movers": _cache.get("movers") or {},
        "total": len(items),
        "bs_total": len(bs_rows),
        "scanned": _cache.get("scanned") or 0,
        "updated_at": _cache.get("updated_at") or "",
        "asof": datetime.now().strftime("%H:%M"),
        "bs_date": max(bs_dates) if bs_dates else "",
        "days": days,
        "session": session,
        "session_label": SESSION_LABELS.get(session, ""),
        "warming": bool(_warming) and not _cache["at"],
        "refreshing": bool(_warming),
    }


def get_opportunities(days: int = 3, limit: int = 30, force: bool = False) -> dict[str, Any]:
    """统一机会榜。永远立即返回；缓存过期时触发后台刷新。"""
    days = max(1, min(int(days or 3), MAX_DAYS))
    limit = max(1, min(int(limit or 30), 60))

    now = time.time()
    stale = force or not _cache["at"] or (now - _cache["at"]) > CACHE_TTL
    if stale:
        _ensure_refresh()

    return _payload(days, limit)


def get_board(days: int = 3, limit: int = 20, force: bool = False) -> dict[str, Any]:
    """旧接口兼容：B/S 榜（返回结构不变，额外字段可忽略）。"""
    data = get_opportunities(days=days, limit=limit, force=force)
    return {
        "rows": data["rows"],
        "total": data["bs_total"],
        "scanned": data["scanned"],
        "updated_at": data["updated_at"],
        "days": data["days"],
        "warming": data["warming"],
        "refreshing": data["refreshing"],
    }


def warm_up() -> None:
    """供后台调度器预热。"""
    _ensure_refresh()
