# -*- coding: utf-8 -*-
"""
资金流向数据源 — 东方财富个股/ETF 资金流向。

数据获取链路（数据库优先）：
1. 内存缓存 / 本地 MySQL 缓存（fund_flow_daily）—— 优先读取，零网络开销；
2. 数据库最新日期不是今天（或缺失）时，才调东财接口刷新并更新数据库：
   - push2his fflow 历史资金流（收盘后含当日全量明细）
   - push2 实时资金流（盘中当日数据，弥补 fflow 滞后一天）
3. 本地种子 data/fund_flow_seed.json、push2 近5日兜底。

字段映射（fflow/daykline kline 一行按顺序）：
  f51 主力净流入(元) | f52 小单净流入(元) | f53 中单净流入(元) | f54 大单净流入(元) | f55 超大单净流入(元)
  f56 主力净占比(%) | f57 小单净占比(%) | f58 中单净占比(%) | f59 大单净占比(%) | f60 超大单净占比(%)
  收盘价 | 涨跌幅(%) | f63 | f64 | f65

返回结构：
{
  "code": "159516",
  "name": "半导体设备ETF国泰",
  "is_etf": true,
  "updated_at": "2026-08-21",
  "today": {...},
  "accum": {"60d": ..., "20d": ..., "5d": ..., "3d": ...},
  "history": [...],
  "source": "mysql_cache|push2his_fflow|seed|push2_today_fallback"
}
"""
from __future__ import annotations

import json
import logging
import re
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from data_sources.http import get
# 外部接口数值归一化（东财无数据时返回 "-"，直接 float() 会抛 ValueError）
from data_sources.numeric import to_float as _num
from services.cache import TTLCache
from services.symbols import is_etf_code

logger = logging.getLogger(__name__)

# 历史资金流返回上限（天）。
# 取值必须 ≥ 前端最大消费量，否则会静默截断可见数据：
#   前端「每日资金流向明细」表提供“全部(500)”选项，图表提供 1y(365) 范围，
#   两处均按 history.slice(0, 500) 消费 → 上限取 500 刚好覆盖且不浪费。
# 东财接口默认 lmt=1000（约 4 年），单条 JSON 可达 300KB+，是资金流向页
# 首屏最大的传输负担。统一截断到 HISTORY_LIMIT，并同步下调接口 lmt，
# 既减少上行解析，也显著压缩响应体（实测 2xx KB → 1xx KB）。
HISTORY_LIMIT = 500

# 资金流专用接口（含 f51-f65 全字段）
# 注意：本机环境 https 会被东财限速(RemoteDisconnected)，http 可用，故提供双通道
PUSH2HIS_FFLOW_URL = "https://push2his.eastmoney.com/api/qt/stock/fflow/daykline/get"
PUSH2HIS_FFLOW_URL_HTTP = "http://push2his.eastmoney.com/api/qt/stock/fflow/daykline/get"
H5_FFLOW_URL = "https://emdatah5.eastmoney.com/dc/ZJLX/getDBHistoryData"
PUSH2_QUOTE_URL = "https://push2.eastmoney.com/api/qt/stock/get"
PUSH2_QUOTE_URL_HTTP = "http://push2.eastmoney.com/api/qt/stock/get"
PUSH2HIS_HEADERS = {
    "Referer": "https://data.eastmoney.com/",
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0 Safari/537.36",
}

# 东财 H5 数据中心：当日实时资金流（个股 + ETF 通用）。
# 为什么不用 push2 stock/get：该接口对 ETF 的 f62/f184 恒返回 0，
# 导致今日实时行永远合并不进来 → 页面只能显示上一交易日（2026-11-10 实测）。
H5_ZJLX_URL = "https://emdatah5.eastmoney.com/dc/ZJLX/getZJLXData"
H5_ZJLX_UT = "b2884a393a59ad64002292a3e90d46a5"
# f86=数据时间戳；f135/f136=主力流入/流出，f137=主力净额；
# f138~f140=小单流入/流出/净额；f141~f143=中单；f144~f146=大单；f147~f149=超大单（元）
H5_ZJLX_FIELDS = (
    "f57,f58,f86,f135,f136,f137,f138,f139,f140,f141,f142,"
    "f143,f144,f145,f146,f147,f148,f149"
)
# 今日实时行缓存：盘中最多 60 秒延迟（历史部分仍按 CACHE_TTL 缓存）
RT_CACHE_TTL = 60
RT_FAIL_COOL = 30   # 实时接口失败冷却，避免反复等 5 秒超时

SEED_FILE = Path(__file__).resolve().parent.parent / "data" / "fund_flow_seed.json"

CACHE_TTL = 1800  # 30 分钟（push2his 对本机 IP 间歇限速，加长缓存降低请求频率）
# 带 TTL + 容量上限：单条 payload 含最多 HISTORY_LIMIT 日历史，属大对象；
# 旧实现是裸 dict，键按标的累积且过期项从不删除 → 长跑内存只增不减。
_cache: TTLCache = TTLCache(ttl=CACHE_TTL, maxsize=256)

# 今日实时行单独缓存：60 秒。历史部分没必要重复拉，但「今天主力净流入」
# 必须跟着盘面走 —— 共用 30 分钟缓存会让用户看到半小时前的资金数据。
_rt_cache: TTLCache = TTLCache(ttl=RT_CACHE_TTL, maxsize=512)
_rt_fail: dict[str, float] = {}   # code → 最近失败时间戳（冷却期内不再请求）

# 当日“已尝试刷新”标记 {code: YYYY-MM-DD}：
# 东财接口故障/限速时，同一天内不再反复发起慢请求，页面直接读库兜底；
# 点击“刷新”（force=true）仍会强制重试。
_stale_attempted: dict[str, str] = {}


def _latest_is_stale(latest: str) -> bool:
    """判断数据库最新日期是否已过期（需要调接口更新）。

    规则：最新日期 < 今天（交易日）视为过期；周末/节假日按最近一个周五
    作为期望值，避免非交易日反复调接口。
    """
    if not latest:
        return True
    try:
        latest_d = datetime.strptime(str(latest)[:10], "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return True
    today = datetime.now().date()
    expected = today
    if expected.weekday() >= 5:  # 周六/周日 → 期望数据到最近周五
        expected = expected - timedelta(days=expected.weekday() - 4)
    return latest_d < expected


def _market_for(code: str) -> str:
    """根据 6 位代码推断东方财富 secid 前缀：0=深, 1=沪, 2=北。"""
    if not code or len(code) < 6:
        return "0"
    c = code[0]
    if c in ("5", "6", "7", "9"):
        return "1"
    if c in ("0", "1", "2", "3"):
        return "0"
    if c == "8":
        return "2"
    return "0"


def _row_to_dict(parts: list[str], is_etf: bool) -> dict[str, Any] | None:
    """把 fflow/daykline 一行解析为资金流 dict。

    parts 顺序（16 列）：
      0=日期, 1=f51 主力净额, 2=f52 小单净额, 3=f53 中单净额, 4=f54 大单净额, 5=f55 超大单净额,
      6=f56 主力占比, 7=f57 小单占比, 8=f58 中单占比, 9=f59 大单占比, 10=f60 超大单占比,
      11=收盘价, 12=涨跌幅, 13=f63, 14=f64, 15=f65
    """
    if len(parts) < 13:
        return None
    try:
        date = parts[0]
        main_net = float(parts[1])   # 主力净流入(元)
        small_net = float(parts[2])  # 小单净流入(元)
        mid_net = float(parts[3])    # 中单净流入(元)
        big_net = float(parts[4])    # 大单净流入(元)
        super_net = float(parts[5])  # 超大单净流入(元)
        main_ratio = float(parts[6])
        small_ratio = float(parts[7])
        mid_ratio = float(parts[8])
        big_ratio = float(parts[9])
        super_ratio = float(parts[10])
        close = float(parts[11])
        change_pct = float(parts[12])
    except (ValueError, IndexError):
        return None

    return {
        "date": date,
        "close": close,
        "change_pct": change_pct,
        # 主力(超大+大) 换算为亿，保留 6 位小数（×10000 转万时不丢精度）
        "main_net_yi": round(main_net / 1e8, 6),
        "main_ratio": main_ratio,
        # 超大单(元) 转万元，保留 4 位小数（元÷1e4 精确至 4 位）
        "super_net_wan": round(super_net / 1e4, 4),
        "super_ratio": super_ratio,
        # 大单(元) 转亿，保留 6 位小数
        "big_net_yi": round(big_net / 1e8, 6),
        "big_ratio": big_ratio,
        # 中单(元) 转万元，保留 4 位小数
        "mid_net_wan": round(mid_net / 1e4, 4),
        "mid_ratio": mid_ratio,
        # 小单(元) 转万元，保留 4 位小数
        "small_net_wan": round(small_net / 1e4, 4),
        "small_ratio": small_ratio,
    }


def _fetch_push2his_fflow(code: str) -> dict[str, Any] | None:
    """从 push2his.eastmoney.com fflow/daykline 拉取历史资金流向。

    网络适配（本机实测）：https 直连被东财限速、http 直连同样受限、
    走系统代理可正常访问。依次尝试：项目 get(https) → 项目 get(http) → 系统代理。
    超时与重试均从严（东财对本机 IP 间歇限速，避免长时间阻塞页面）。
    """
    secid = f"{_market_for(code)}.{code}"
    params = (
        f"secid={secid}"
        f"&fields1=f1,f2,f3,f7"
        f"&fields2=f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61,f62,f63,f64,f65"
        f"&klt=101&fqt=0&lmt={HISTORY_LIMIT}"
        f"&ut=b2884a393a59ad64002292a3e90d46a5"
    )

    def _parse(text: str) -> dict[str, Any] | None:
        try:
            j = json.loads(text)
        except Exception:
            return None
        d = j.get("data") or {}
        klines = d.get("klines") or []
        if not klines:
            return None
        is_etf = is_etf_code(code)
        history: list[dict[str, Any]] = []
        for line in klines:
            parts = line.split(",")
            rec = _row_to_dict(parts, is_etf)
            if rec:
                history.append(rec)
        if not history:
            return None
        history.reverse()  # 旧→新 → 新→旧

        def _sum(days: int) -> float:
            return round(sum(h["main_net_yi"] for h in history[:days]), 2)

        first = history[0]
        return {
            "code": code,
            "name": d.get("name") or code,
            "is_etf": is_etf,
            "updated_at": first["date"],
            "today": first,
            "accum": {"60d": _sum(60), "20d": _sum(20), "5d": _sum(5), "3d": _sum(3)},
            "history": history,
            "source": "push2his_fflow",
        }

    # 1) 项目 get（无代理直连）双通道，短超时、少重试
    for url in (PUSH2HIS_FFLOW_URL, PUSH2HIS_FFLOW_URL_HTTP):
        try:
            r = get(url + "?" + params, timeout=6, retries=0,
                    headers=PUSH2HIS_HEADERS, source="ef_fflow")
            if r.ok:
                parsed = _parse(r.text)
                if parsed:
                    return parsed
        except Exception as e:
            logger.debug("fflow direct failed: %s", e)

    # 2) 系统代理直连（requests 默认 trust_env=True，适配本机网络环境）
    import requests as _requests
    for url in (PUSH2HIS_FFLOW_URL_HTTP, PUSH2HIS_FFLOW_URL):
        try:
            resp = _requests.get(url + "?" + params, timeout=6,
                                 headers=PUSH2HIS_HEADERS, verify=True)
            if resp.status_code == 200:
                parsed = _parse(resp.text)
                if parsed:
                    return parsed
        except Exception as e:
            logger.debug("fflow proxy fetch failed: %s", e)
    return None


def _fetch_h5_fflow(code: str) -> dict[str, Any] | None:
    """东财 H5 数据中心接口（push2his 被限速/拦截时的同源兜底）。

    与 push2his fflow/daykline 完全同源、同样的 klines 字段顺序（f51-f65），
    且该主机在本机网络可达、盘中即含当日数据（实测 8/21 数据已返回）。
    返回结构与 _fetch_push2his_fflow 一致（history 新→旧）。
    """
    secid = f"{_market_for(code)}.{code}"
    params = (
        f"secid={secid}"
        f"&fields1=f1,f2,f3"
        f"&fields2=f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61,f62,f63,f64,f65"
        f"&ut=b2884a393a59ad64002292a3e90d46a5"
    )

    def _parse(text: str) -> dict[str, Any] | None:
        try:
            j = json.loads(text)
        except Exception:
            return None
        d = j.get("data") or {}
        klines = d.get("klines") or []
        if not klines:
            return None
        is_etf = is_etf_code(code)
        history: list[dict[str, Any]] = []
        for line in klines:
            rec = _row_to_dict(line.split(","), is_etf)
            if rec:
                history.append(rec)
        if not history:
            return None
        history.reverse()  # 旧→新 → 新→旧

        def _sum(days: int) -> float:
            return round(sum(h["main_net_yi"] for h in history[:days]), 2)

        first = history[0]
        return {
            "code": code,
            "name": d.get("name") or code,
            "is_etf": is_etf,
            "updated_at": first["date"],
            "today": first,
            "accum": {"60d": _sum(60), "20d": _sum(20), "5d": _sum(5), "3d": _sum(3)},
            "history": history,
            "source": "h5_fflow",
        }

    try:
        r = get(H5_FFLOW_URL + "?" + params, timeout=6, retries=0,
                headers=PUSH2HIS_HEADERS, source="ef_h5_fflow")
        if r.ok:
            return _parse(r.text)
    except Exception as e:
        logger.debug("h5 fflow failed: %s", e)
    return None


def _fetch_push2_fallback(code: str) -> dict[str, Any] | None:
    """push2his 被限速时的兜底：从 push2 主接口 stock/get 取当日行情 + 近5日主力净流入(f178)。

    该接口返回字段：
      f57=代码 f58=名称 f43=最新价 f60=昨收 f169=涨跌幅(%) f170=涨跌额 f178=[{date,mainNetAmt},...]
    仅覆盖近 5 日主力净流入，明细维度（大中小单/占比）不可用，故 history 仅含主力净流入+收盘价。
    """
    secid = f"{_market_for(code)}.{code}"
    url = (
        "https://push2.eastmoney.com/api/qt/stock/get"
        f"?secid={secid}"
        "&fields=f43,f57,f58,f60,f169,f170,f178"
    )
    try:
        import requests as _requests
        resp = _requests.get(url, timeout=6, headers=PUSH2HIS_HEADERS, verify=True)
        if resp.status_code != 200:
            return None
        d = (resp.json().get("data") or {})
        if not d:
            return None
        name = str(d.get("f58") or code)
        close = _num(d.get("f43"), 0.0)
        change_pct = _num(d.get("f169"), 0.0)
        hist_raw = d.get("f178") or []
        if not hist_raw:
            return None
        is_etf = is_etf_code(code)
        history = []
        for item in hist_raw:
            date = str(item.get("date") or "")
            main_amt = _num(item.get("mainNetAmt"))   # 无数据时为 "-"，归一化为 None
            if not date or main_amt is None:
                continue
            history.append({
                "date": date,
                "close": close,
                "change_pct": change_pct,
                "main_net_yi": round(main_amt / 1e8, 6),
                "main_ratio": None,
                "super_net_wan": None, "super_ratio": None,
                "big_net_yi": None, "big_ratio": None,
                "mid_net_wan": None, "mid_ratio": None,
                "small_net_wan": None, "small_ratio": None,
            })
        if not history:
            return None
        first = history[0]
        return {
            "code": code,
            "name": name,
            "is_etf": is_etf,
            "updated_at": first["date"],
            "today": first,
            "accum": {
                "60d": None, "20d": None,
                "5d": round(sum(h["main_net_yi"] for h in history[:5]), 2),
                "3d": round(sum(h["main_net_yi"] for h in history[:3]), 2),
            },
            "history": history,
            "source": "push2_today_fallback",
        }
    except Exception as e:
        logger.debug("push2 fallback failed: %s", e)
        return None


def _quote_snapshot(code: str) -> dict[str, Any]:
    """腾讯行情快照（价格 / 涨跌幅 / 成交额），给实时资金流行补全口径字段。

    资金流接口只给资金、不给价格；缺了 close/change_pct，前端图表与
    「今日资金流向」表头都会空一列。腾讯行情与首页同源，稳定性最好。
    """
    try:
        from data_sources.quotes import fetch_quote
        return fetch_quote(code) or {}
    except Exception as e:
        logger.debug("实时资金流补行情失败 %s: %s", code, e)
        return {}


def _fetch_today_realtime_h5(code: str) -> dict[str, Any] | None:
    """东财 H5：当日实时资金流（个股与 ETF 通用，含各单净额）。

    返回结构与 fflow 历史行一致，可直接插入 history[0]。

    日期取接口自带的 f86 时间戳，**绝不能用 now()**：盘前/周末/停牌时
    接口返回的是上一交易日，用 now() 会把昨天的数据伪装成今天 ——
    这正是「今天打开还是昨天的数据」的根因之一。
    """
    url = (
        H5_ZJLX_URL
        + f"?secid={_market_for(code)}.{code}"
        + f"&fields={H5_ZJLX_FIELDS}&ut={H5_ZJLX_UT}"
    )

    def _parse(text: str) -> dict[str, Any] | None:
        try:
            d = (json.loads(text).get("data") or {})
        except Exception:
            return None
        if not d:
            return None
        # f137 主力净额(元)；"-"/缺失 = 当日暂无数据（盘前 / 停牌）
        main_net = _num(d.get("f137"))
        if main_net is None:
            return None

        ts = _num(d.get("f86"))
        if ts and ts > 1e11:          # 毫秒时间戳
            ts = ts / 1000.0
        date = (datetime.fromtimestamp(ts).strftime("%Y-%m-%d")
                if ts and ts > 0 else datetime.now().strftime("%Y-%m-%d"))

        q = _quote_snapshot(code)
        amount_yuan = (_num(q.get("amount_wan"), 0.0) or 0.0) * 1e4
        if amount_yuan <= 0:
            # 行情不可用时用各单流入之和近似成交额：误差只影响占比小数位，
            # 不影响主力净额与方向。
            amount_yuan = sum(
                _num(d.get(k), 0.0) or 0.0 for k in ("f138", "f141", "f144", "f147")
            )

        def ratio(key: str) -> float | None:
            v = _num(d.get(key))
            if v is None or amount_yuan <= 0:
                return None
            return round(v / amount_yuan * 100, 2)

        row: dict[str, Any] = {
            "date": date,
            "main_net_yi": round(main_net / 1e8, 6),
            "main_ratio": ratio("f137"),
            "super_net_wan": round((_num(d.get("f149")) or 0.0) / 1e4, 4),
            "super_ratio": ratio("f149"),
            "big_net_yi": round((_num(d.get("f146")) or 0.0) / 1e8, 6),
            "big_ratio": ratio("f146"),
            "mid_net_wan": round((_num(d.get("f143")) or 0.0) / 1e4, 4),
            "mid_ratio": ratio("f143"),
            "small_net_wan": round((_num(d.get("f140")) or 0.0) / 1e4, 4),
            "small_ratio": ratio("f140"),
            "realtime": True,
            "source": "h5_realtime",
        }
        for src, dst in (("price", "close"), ("change_percent", "change_pct")):
            v = _num(q.get(src))
            if v is not None:
                row[dst] = v
        if d.get("f58"):
            row["name"] = str(d.get("f58"))
        return row

    try:
        r = get(url, timeout=5, retries=0,
                headers={"Referer": "https://emdatah5.eastmoney.com/"},
                source="ef_h5_zjlx_rt")
        if r.ok:
            return _parse(r.text)
    except Exception as e:
        logger.debug("H5 实时资金流失败 %s: %s", code, e)
    return None


def _fetch_today_realtime(code: str) -> dict[str, Any] | None:
    """今日实时资金流调度：H5 优先（ETF 可靠）→ push2 兜底（个股）。

    成功结果缓存 60 秒；失败冷却 30 秒 —— 避免每个请求都等一次 5 秒超时。
    """
    hit = _rt_cache.get(code)
    if hit:
        return hit[1]
    failed_at = _rt_fail.get(code)
    if failed_at and time.time() - failed_at < RT_FAIL_COOL:
        return None

    rt = _fetch_today_realtime_h5(code)
    if not rt:
        rt = _fetch_today_realtime_push2(code)
    if rt:
        _rt_cache[code] = (time.time(), rt)
        _rt_fail.pop(code, None)
    else:
        _rt_fail[code] = time.time()
    return rt


def _fetch_today_realtime_push2(code: str) -> dict[str, Any] | None:
    """东财 push2 实时资金流（回退通道）。

    字段：f43 最新价、f169 涨跌幅(0.01%)、f62 主力净流入(元)、
    f184 主力净占比(0.01%)、f66/f72/f78/f84 超大/大/中/小单净额(元)。
    ⚠️ 实测该接口对 **ETF** 的 f62/f184 恒返回 0，不能作为今日资金流主来源；
    仅在 H5 接口不可用时对个股兜底。
    短超时（5s）、不重试：只用于“数据库已过期”的刷新路径，绝不拖慢页面。
    """
    # push2 不带「交易日」字段：非交易时段它返回上一交易日快照。
    # 直接标成今天等于伪造数据，所以只在 A 股连续竞价时段接受。
    from datetime import time as _dt_time
    _now = datetime.now()
    _t = _now.time()
    if _now.weekday() >= 5 or not (
        _dt_time(9, 30) <= _t <= _dt_time(11, 30) or _dt_time(13, 0) <= _t <= _dt_time(15, 0)
    ):
        return None

    secid = f"{_market_for(code)}.{code}"
    params = f"secid={secid}&fields=f43,f57,f58,f60,f62,f66,f72,f78,f84,f169,f184"

    def _parse(text: str) -> dict[str, Any] | None:
        try:
            d = (json.loads(text).get("data") or {})
        except Exception:
            return None
        if not d:
            return None
        main_net = d.get("f62")
        main_ratio = d.get("f184")
        # 盘前/无成交时东财返回 "-"，直接视为暂无实时数据
        if main_net is None or main_ratio is None or str(main_net) in ("-", "") or str(main_ratio) in ("-", ""):
            return None

        def _v(x) -> float | None:
            try:
                return float(x)
            except (TypeError, ValueError):
                return None

        main_net_v = _v(main_net)
        main_ratio_v = _v(main_ratio)
        if main_net_v is None or main_ratio_v is None:
            return None

        return {
            "date": datetime.now().strftime("%Y-%m-%d"),
            "close": round((_v(d.get("f43")) or 0) / 100.0, 4),
            "change_pct": round((_v(d.get("f169")) or 0) / 100.0, 2),
            "main_net_yi": round(main_net_v / 1e8, 6),
            "main_ratio": round(main_ratio_v / 100.0, 2),
            "super_net_wan": round((_v(d.get("f66")) or 0) / 1e4, 4),
            "big_net_yi": round((_v(d.get("f72")) or 0) / 1e8, 6),
            "mid_net_wan": round((_v(d.get("f78")) or 0) / 1e4, 4),
            "small_net_wan": round((_v(d.get("f84")) or 0) / 1e4, 4),
            "realtime": True,
        }

    for url in (PUSH2_QUOTE_URL, PUSH2_QUOTE_URL_HTTP):
        try:
            r = get(url + "?" + params, timeout=5, retries=0,
                    headers=PUSH2HIS_HEADERS, source="ef_rt_flow")
            if r.ok:
                parsed = _parse(r.text)
                if parsed:
                    return parsed
        except Exception as e:
            logger.debug("实时资金流 direct failed: %s", e)

    import requests as _requests
    try:
        resp = _requests.get(PUSH2_QUOTE_URL + "?" + params, timeout=5,
                             headers=PUSH2HIS_HEADERS, verify=True)
        if resp.status_code == 200:
            parsed = _parse(resp.text)
            if parsed:
                return parsed
    except Exception as e:
        logger.debug("实时资金流 proxy fetch failed: %s", e)
    return None


def _merge_realtime(code: str, data: dict[str, Any]) -> dict[str, Any]:
    """把今日实时资金流合并进 payload：today 更新 + 历史表头插入/刷新今日行。"""
    if data.get("realtime_today"):
        return data
    rt = _fetch_today_realtime(code)
    if not rt:
        return data
    history = data.setdefault("history", [])
    head_date = str((history[0] or {}).get("date") or "")[:10] if history else ""
    rt_date = str(rt.get("date") or "")[:10]
    if head_date and rt_date == head_date:
        # 同一交易日：用实时值刷新表头（补齐 fflow 有而实时接口没有的占比字段）
        old = history[0]
        for k in ("super_ratio", "big_ratio", "mid_ratio", "small_ratio"):
            if rt.get(k) is None:
                rt[k] = old.get(k)
        history[0] = rt
        data["realtime_new_day"] = False
    elif not head_date or rt_date > head_date:
        # 新交易日：插入表头（周末/长假时实时接口返回最近交易日，不会大于表头，自然跳过）
        history.insert(0, rt)
        data["realtime_new_day"] = True
    else:
        return data
    data["today"] = rt
    data["updated_at"] = rt_date
    data["realtime_today"] = True
    data["source"] = str(data.get("source") or "unknown") + "+realtime"
    return data


def _load_seed() -> dict[str, dict[str, Any]]:
    """读取本地种子数据，返回 {code: payload}。"""
    if not SEED_FILE.exists():
        return {}
    try:
        data = json.loads(SEED_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception as e:
        logger.warning("seed 读取失败: %s", e)
        return {}


def popular_fund_flow_symbols(top_n: int = 30) -> list[dict[str, Any]]:
    """资金流搜索默认展示：ETF 行情 · 主力净流入榜 前 N（默认 50）。

    数据来自 ETF 榜 + 东财 H5 实时主力净额，按今日主力净流入降序；
    失败时回退内置 ETF 清单（按类别取样）。
    返回: [{code, name, category, market, main_net_yi, main_net_wan}]。
    """
    try:
        from data_sources.etf import top_flow_etfs
        items = top_flow_etfs(top_n)
        if items:
            return [{
                "code": it["code"],
                "name": it["name"],
                "category": "ETF",
                "market": _market_for(it["code"]),
                "main_net_yi": it.get("main_net_yi"),
                "main_net_wan": it.get("main_net_wan"),
                "main_ratio": it.get("main_ratio"),
                "price": it.get("price"),
                "change_percent": it.get("change_percent"),
            } for it in items]
    except Exception:
        pass

    # 兜底：内置清单（按类别均衡取样，保证覆盖主流类别）
    try:
        from config import BUILTIN_ETFS
    except Exception:
        return []
    by_cat: dict[str, list[tuple[str, str]]] = {}
    for c, n, cat in BUILTIN_ETFS:
        by_cat.setdefault(cat or "其他", []).append((c, n))
    out: list[dict[str, Any]] = []
    cats = list(by_cat.keys())
    idx = {cat: 0 for cat in cats}
    while len(out) < top_n:
        added = False
        for cat in cats:
            if idx[cat] >= len(by_cat[cat]):
                continue
            c, n = by_cat[cat][idx[cat]]
            idx[cat] += 1
            out.append({"code": c, "name": n, "category": cat, "market": _market_for(c)})
            added = True
            if len(out) >= top_n:
                break
        if not added:
            break
    return out


def search_fund_flow_symbols(keyword: str, top_n: int = 10) -> list[dict[str, Any]]:
    """按名称模糊 / 代码搜索资金流标的（A 股 + ETF）。

    搜索顺序：
    1. 本地内置 ETF 清单（config.BUILTIN_ETFS）—— 快速稳定，覆盖主流 300+ ETF
    2. 东方财富 suggest 接口 —— 兜底，覆盖 A 股 / 其他 ETF
    返回: [{code, name, category, market}]，market 为东财 secid 前缀（沪1/深0）。
    """
    keyword = (keyword or "").strip().lower()
    if not keyword:
        return []

    out: list[dict[str, Any]] = []
    seen: set[str] = set()

    # 1) 本地内置 ETF 清单（子串模糊匹配）
    try:
        from config import BUILTIN_ETFS
        for c, n, cat in BUILTIN_ETFS:
            if keyword in c.lower() or keyword in n.lower():
                if c not in seen:
                    seen.add(c)
                    out.append({"code": c, "name": n, "category": cat or "ETF", "market": _market_for(c)})
                if len(out) >= top_n:
                    return out
    except Exception as e:
        logger.debug("builtin etf search failed: %s", e)

    # 2) 东方财富 suggest 搜索接口（覆盖 A 股 / 全市场 ETF）
    try:
        from data_sources.http import get as _http_get
        url = (
            "https://searchapi.eastmoney.com/api/suggest/get"
            f"?input={_urlencode(keyword)}"
            "&type=14&token=D43BF722C8E33BDC906FB84D85E326E8"
        )
        r = _http_get(url, timeout=10, retries=1,
                      headers={"User-Agent": "Mozilla/5.0", "Referer": "https://www.eastmoney.com/"},
                      source="ef_suggest")
        if r.ok:
            j = json.loads(r.text)
            for item in ((j.get("QuotationCodeTable") or {}).get("Data") or []):
                code = str(item.get("Code") or "")
                name = str(item.get("Name") or "")
                if not (len(code) == 6 and code.isdigit()):
                    continue  # 只保留 6 位数字代码（A股/ETF），跳过板块/指数/港美股
                if code in seen:
                    continue
                seen.add(code)
                out.append({
                    "code": code, "name": name,
                    "category": "ETF" if is_etf_code(code) else "A股",
                    "market": _market_for(code),
                })
                if len(out) >= top_n:
                    break
    except Exception as e:
        logger.debug("suggest search failed: %s", e)

    return out


def _urlencode(s: str) -> str:
    from urllib.parse import quote
    return quote(s, safe="")


def get_fund_flow(code: str, force: bool = False) -> dict[str, Any] | None:
    """获取某标的的资金流向数据（数据库优先）。

    规则：
    - 数据库最新日期已是今天（或最近交易日）→ 直接返回库数据，不调任何接口；
    - 数据库缺失或最新日期过期 → 调东财接口刷新并更新数据库（当天只尝试一次，
      避免接口故障时反复慢请求拖垮页面；点击“刷新” force=true 可强制重试）；
    - 接口全部失败时回退数据库/seed，绝不因网络异常导致页面无数据。
    返回数据始终按日期倒序（新→旧）。
    """
    code = str(code).strip()
    if not code:
        return None

    now = time.time()
    if not force and code in _cache:
        ts, cached = _cache[code]
        # 历史部分按 CACHE_TTL（30 分钟）缓存；但盘中「今日实时行」最多 60 秒，
        # 否则资金页刷新后看到的还是半小时前的主力净额（用户会判定为“数据滞后”）。
        ttl = RT_CACHE_TTL if cached.get("realtime_today") else CACHE_TTL
        if now - ts < ttl:
            return cached

    from data_sources.fflow_db import load_history_records, save_history, db_available
    db_ok = db_available()

    data = None
    db_data = None
    latest = ""
    refresh_failed = False

    # 1) 本地 MySQL 缓存优先（东财非全时段可查，先读库）
    if db_ok:
        db_records = load_history_records(code)
        if db_records:
            db_data = _build_payload_from_history(code, db_records, source="mysql_cache")
            latest = str((db_records[0] or {}).get("date") or "")[:10]
            if not force:
                if not _latest_is_stale(latest):
                    # 数据库已是最新：零网络开销直接返回
                    _cache[code] = (now, db_data)
                    return db_data
                today_key = datetime.now().strftime("%Y-%m-%d")
                if _stale_attempted.get(code) == today_key:
                    # 历史接口今天已失败过（避免反复慢请求），但今日实时行走的是
                    # 轻量 H5（60 秒缓存 + 30 秒失败冷却），这里仍要合一次 ——
                    # 否则早盘 9 点那次失败会把整天的「今日数据」锁死。
                    db_data["refresh_failed"] = True
                    return _finalize(code, db_data, db_ok)

    # 2) 数据库缺失/过期 → 东财资金流接口（成功后立即更新数据库）
    fresh = _fetch_push2his_fflow(code)
    if not fresh:
        # push2his 被限速/拦截时的同源兜底：H5 数据中心接口（本机实测可达且含当日）
        fresh = _fetch_h5_fflow(code)
    if fresh:
        data = fresh
        if db_ok:
            save_history(code, data.get("name") or code, data.get("is_etf", False),
                         data.get("history") or [], source=data.get("source") or "push2his")
    elif db_data is not None:
        # 远程失败（东财非全时段可查/限速），回退到数据库缓存
        data = db_data
        refresh_failed = True

    # 3) seed 兜底（无缓存且 push2his 限速或网络异常时）
    if not data:
        seed = _load_seed().get(code)
        if seed:
            # 深拷贝，避免合并实时行时污染内存中的 seed 对象
            data = json.loads(json.dumps(seed, ensure_ascii=False))
            data.setdefault("is_etf", is_etf_code(code))
            data["source"] = "seed"
            data.setdefault("today", {})
            data.setdefault("accum", {})
            data.setdefault("history", [])

    # 4) push2 主接口兜底（近 5 日主力净流入，仅当 seed 也没有时）
    if not data and db_ok:
        data = _fetch_push2_fallback(code)
        if data and db_ok:
            save_history(code, data.get("name") or code, data.get("is_etf", False),
                         data.get("history") or [], source="push2_fallback")

    if not data:
        return None

    if refresh_failed:
        # 明确告知前端：今天的数据源刷新失败，当前是数据库缓存
        data["refresh_failed"] = True

    # 记录“今天已尝试刷新”（无论成败）：失败时同一天不再反复发起慢请求
    _stale_attempted[code] = datetime.now().strftime("%Y-%m-%d")

    return _finalize(code, data, db_ok)


def _finalize(code: str, data: dict[str, Any], db_ok: bool) -> dict[str, Any] | None:
    """统一收尾：合并今日实时资金流 → 落库（供下次快速读取，避免漏天）→ 写内存缓存。"""
    if not data:
        return None
    # 统一确保必要字段
    data.setdefault("is_etf", is_etf_code(code))
    data.setdefault("today", {})
    data.setdefault("accum", {})
    data.setdefault("history", [])

    data = _merge_realtime(code, data)

    # 确保基础字段齐全（seed 等来源可能缺少 updated_at/today）
    if not data.get("updated_at"):
        head = (data.get("history") or [{}])[0]
        data["updated_at"] = str(head.get("date") or "")[:10]
    if not data.get("today"):
        data["today"] = (data.get("history") or [{}])[0] or {}

    # 合并实时行后重算累计净流入（3d/5d/20d/60d 含最新交易日）
    if data.get("history"):
        def _sum(days: int) -> float:
            return round(sum(float(h.get("main_net_yi") or 0) for h in data["history"][:days]), 2)
        data["accum"] = {
            "60d": _sum(60), "20d": _sum(20), "5d": _sum(5), "3d": _sum(3),
        }
        # 统一截断（累加项已算完，截断不影响 3d/5d/20d/60d）。
        # 放在 _finalize 这个唯一收尾点，保证无论 push2his / H5 / seed / MySQL
        # 哪条链路进来，出去时 history 都不超过 HISTORY_LIMIT。
        if len(data["history"]) > HISTORY_LIMIT:
            data["history"] = data["history"][:HISTORY_LIMIT]

    # 实时行也落库（按 trade_date upsert）：盘中保存的是实时值，收盘后由 push2his 全量覆盖，
    # 避免“昨天看过实时、今天再看历史少了昨天”的天数断层；下次请求直接命中库缓存。
    # 只在「新交易日首次插入」时写库：同一交易日的实时值每 60 秒变一次，
    # 每次都 upsert 会在盘中产生大量无意义写入（小内存机器上尤其明显）。
    if db_ok and data.get("realtime_new_day") and data.get("history"):
        try:
            from data_sources.fflow_db import save_history as _save
            _save(code, data.get("name") or code, data.get("is_etf", False),
                  data["history"], source="realtime")
        except Exception as e:
            logger.debug("实时资金流落库失败 %s: %s", code, e)

    _cache[code] = (time.time(), data)
    return data


def _build_payload_from_history(code: str, records: list[dict[str, Any]], source: str) -> dict[str, Any]:
    """由 MySQL 记录重建标准 payload（records 为日期倒序）。"""
    records = list(records)
    # 排序确保倒序（新→旧）
    records.sort(key=lambda r: r.get("date") or "", reverse=True)
    # 与 _finalize 一致：库里有多年数据也不整包返回（SQL 已按需取）
    history = records[:HISTORY_LIMIT]

    def _sum(days: int) -> float:
        return round(sum(float(h["main_net_yi"] or 0) for h in history[:days]), 2)

    first = history[0] if history else {}
    return {
        "code": code,
        "name": first.get("name") or code,
        "is_etf": is_etf_code(code),
        "updated_at": first.get("date") or "",
        "today": first,
        "accum": {
            "60d": _sum(60), "20d": _sum(20), "5d": _sum(5), "3d": _sum(3),
        },
        "history": history,
        "source": source,
    }
