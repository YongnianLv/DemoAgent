# -*- coding: utf-8 -*-
"""
运行时设置中心 —— LLM 配置与用户权限的持久化存储（data/settings.json）。

优先级：运行时设置（settings.json） > 环境变量（.env）。
保存后即时生效，无需重启服务。
"""
from __future__ import annotations

import json
import logging
import threading
from typing import Any

from config import (
    AUTH_PASSWORD,
    AUTH_ROLE,
    AUTH_USERNAME,
    AUTH_USERS_JSON,
    DATA_DIR,
    LLM_API_KEY,
    LLM_BASE_URL,
    LLM_FALLBACK_MODELS,
    LLM_MAX_TOKENS,
    LLM_MODEL,
    LLM_TEMPERATURE,
    LLM_TIMEOUT,
)

logger = logging.getLogger(__name__)

SETTINGS_FILE = DATA_DIR / "settings.json"

_lock = threading.Lock()

# 进程内缓存：load() 位于几乎所有请求路径上（get_llm / get_monitor / get_users），
# 旧实现每次调用都要开一次 MySQL 连接再查表。缓存以 settings.json 的 mtime 作为
# 失效依据（save() 同时写文件与 DB，故本地写入必然改变 mtime），并在 save() 内
# 主动置空 —— 保证「保存后即时生效」。进程内单例部署下不会出现跨进程脏读。
_cache_lock = threading.Lock()
_cache_data: dict[str, Any] | None = None
_cache_mtime: float = -1.0


def _file_mtime() -> float:
    try:
        return SETTINGS_FILE.stat().st_mtime
    except OSError:
        return -1.0


def _invalidate_cache() -> None:
    global _cache_data, _cache_mtime
    with _cache_lock:
        _cache_data = None
        _cache_mtime = -1.0


def _load_uncached() -> dict[str, Any]:
    """真正读取设置：数据库优先，失败回退 settings.json。"""
    from services.db import load_settings_db
    db_data = load_settings_db()
    if db_data:
        return db_data
    try:
        if SETTINGS_FILE.exists():
            data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception as e:
        logger.warning("settings.json 读取失败: %s", e)
    return {}


def load() -> dict[str, Any]:
    """读取完整设置：数据库优先，失败回退 settings.json。结果按文件 mtime 缓存。"""
    global _cache_data, _cache_mtime
    mtime = _file_mtime()
    cached = _cache_data
    if cached is not None and mtime == _cache_mtime:
        return cached
    data = _load_uncached()
    with _cache_lock:
        _cache_data = data
        _cache_mtime = mtime
    return data


def save(data: dict[str, Any]) -> None:
    """整体保存设置：写入 settings.json，并同步到数据库。保存后清缓存即时生效。"""
    with _lock:
        SETTINGS_FILE.write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    _invalidate_cache()
    from services.db import save_settings_db
    save_settings_db(data)


# ---------- LLM 配置 ----------

def get_llm() -> dict[str, Any]:
    """合并运行时 + 环境变量，返回完整 LLM 配置（含未配置时的默认值）。"""
    cfg = (load().get("llm") or {}) or {}
    return {
        "api_key": cfg.get("api_key") or LLM_API_KEY or "",
        "base_url": cfg.get("base_url") or LLM_BASE_URL,
        "model": cfg.get("model") or LLM_MODEL,
        "timeout": cfg.get("timeout") or LLM_TIMEOUT,
        "temperature": cfg.get("temperature") if cfg.get("temperature") is not None else LLM_TEMPERATURE,
        "max_tokens": cfg.get("max_tokens") or LLM_MAX_TOKENS,
        # 备选模型链：主模型额度耗尽/下线时按序自动切换，见 agent/llm.py::_model_chain
        "fallback_models": cfg.get("fallback_models") or LLM_FALLBACK_MODELS,
    }


def update_llm(patch: dict[str, Any]) -> dict[str, Any]:
    """部分更新 LLM 配置并保存。空字符串视为“不修改”。"""
    data = load()
    llm = dict(data.get("llm") or {})
    for k in ("api_key", "base_url", "model", "timeout", "temperature", "max_tokens",
              "fallback_models"):
        if k in patch and patch[k] not in (None, ""):
            llm[k] = patch[k]
    data["llm"] = llm
    save(data)
    return get_llm()


# ---------- 用户管理 ----------

def _env_users() -> list[dict[str, str]]:
    """从环境变量加载用户列表（.env 或 AUTH_USERS_JSON）。"""
    users: list[dict[str, str]] = []
    if AUTH_USERS_JSON:
        try:
            parsed = json.loads(AUTH_USERS_JSON)
            if isinstance(parsed, list):
                for u in parsed:
                    if "username" in u and "password" in u:
                        users.append({
                            "username": str(u["username"]),
                            "password": str(u["password"]),
                            "role": str(u.get("role", "viewer")),
                        })
        except Exception as e:
            logger.warning("AUTH_USERS_JSON 解析失败: %s", e)
    if not users:
        users.append({"username": AUTH_USERNAME, "password": AUTH_PASSWORD, "role": AUTH_ROLE})
    return users


def get_users() -> list[dict[str, str]]:
    """返回用户表：运行时设置优先，否则环境变量。"""
    data = load()
    rt_users = data.get("users")
    if isinstance(rt_users, list) and rt_users:
        return [{"username": str(u["username"]), "password": str(u.get("password", "")),
                 "role": str(u.get("role", "viewer"))}
                for u in rt_users if u.get("username")]
    return _env_users()


def update_users(users: list[dict[str, str]]) -> list[dict[str, str]]:
    """保存用户表（覆盖式）。明文口令一律哈希后落盘。"""
    from services.passwords import ensure_hashed

    clean = [{"username": str(u["username"]),
              "password": ensure_hashed(str(u.get("password", ""))),
              "role": str(u.get("role", "viewer"))}
             for u in users if u.get("username")]
    data = load()
    data["users"] = clean
    save(data)
    return get_users()


def upgrade_user_password(username: str, password: str) -> None:
    """把运行时用户表（settings.json / DB）中的明文口令就地升级为哈希。

    仅当用户来自运行时用户表时才改写；纯环境变量（.env / AUTH_USERS_JSON）来源
    的用户不受影响，避免把 .env 的用户表“固化”进 settings.json 后失去同步能力。
    """
    from services.passwords import ensure_hashed, is_hash

    data = load()
    rt_users = data.get("users")
    if not isinstance(rt_users, list) or not rt_users:
        return
    changed = False
    for u in rt_users:
        if u.get("username") == username and not is_hash(u.get("password")):
            u["password"] = ensure_hashed(password)
            changed = True
            break
    if changed:
        data["users"] = rt_users
        save(data)
        logger.info("用户 %s 的口令已从明文升级为哈希存储", username)


# ---------- 监控策略配置 ----------

def get_monitor() -> dict[str, Any]:
    """合并运行时 + 环境变量，返回完整监控策略配置。"""
    cfg = (load().get("monitor") or {}) or {}
    from config import (
        KLINE_MA_PERIOD,
        WATCHLIST_MAX_STOCKS,
        WENCAI_QUESTION,
        WENCAI_QUESTION_LOOSE,
    )

    def _flag(v: Any, default: bool = False) -> bool:
        if v is None or v == "":
            return default
        return str(v).strip().lower() in ("1", "true", "yes", "on")

    return {
        "wencai_question": cfg.get("wencai_question") or WENCAI_QUESTION,
        "wencai_question_loose": cfg.get("wencai_question_loose") or WENCAI_QUESTION_LOOSE,
        "wencai_top_n": cfg.get("wencai_top_n") or 15,
        "watchlist_max": cfg.get("watchlist_max") or WATCHLIST_MAX_STOCKS,
        "kline_ma_period": cfg.get("kline_ma_period") or KLINE_MA_PERIOD,
        "volume_min_multiple": cfg.get("volume_min_multiple") or 3.0,
        # 默认开启：v3 设置页没有这个开关，默认关会让「监控信号」永远停在
        # 最后一次手动扫描的时间（2026-11-10 线上表现为停在 11-04）。
        "auto_scan_enabled": _flag(cfg.get("auto_scan_enabled"), True),
        "kline_scan_interval": cfg.get("kline_scan_interval") or 30,
        "volume_scan_interval": cfg.get("volume_scan_interval") or 5,
        "resonance_p75": cfg.get("resonance_p75") or 75,
        "resonance_min_ratio": cfg.get("resonance_min_ratio") or 5,
        "resonance_breakout_mode": cfg.get("resonance_breakout_mode") or "high",
        "resonance_momentum_days": cfg.get("resonance_momentum_days") or 14,
        "resonance_momentum_min": cfg.get("resonance_momentum_min") or 0,
        "resonance_volume_enabled": _flag(cfg.get("resonance_volume_enabled")),
        "resonance_volume_multiple": cfg.get("resonance_volume_multiple") or 0.8,
        "resonance_ma20_enabled": _flag(cfg.get("resonance_ma20_enabled")),
        "resonance_ma20_mode": cfg.get("resonance_ma20_mode") or "rising",
        "resonance_weak_days": cfg.get("resonance_weak_days") or 2,
        "resonance_stop_loss": cfg.get("resonance_stop_loss") or 5,
        "resonance_weak_use_p75": _flag(cfg.get("resonance_weak_use_p75"), True),
        "resonance_weak_pct": cfg.get("resonance_weak_pct") or 5,
    }


def update_monitor(patch: dict[str, Any]) -> dict[str, Any]:
    """部分更新监控策略配置并保存。空字符串视为“不修改”。"""
    data = load()
    mon = dict(data.get("monitor") or {})
    for k in ("wencai_question", "wencai_question_loose", "wencai_top_n", "watchlist_max",
              "kline_ma_period", "volume_min_multiple", "auto_scan_enabled",
              "kline_scan_interval", "volume_scan_interval",
              "resonance_p75", "resonance_min_ratio", "resonance_breakout_mode",
              "resonance_momentum_days", "resonance_momentum_min",
              "resonance_volume_enabled", "resonance_volume_multiple",
              "resonance_ma20_enabled", "resonance_ma20_mode",
              "resonance_weak_days", "resonance_stop_loss",
              "resonance_weak_use_p75", "resonance_weak_pct"):
        if k in patch and patch[k] not in (None, ""):
            mon[k] = patch[k]
    data["monitor"] = mon
    save(data)
    return get_monitor()


# ---------- 每日行情总结提示词（用户可自定义） ----------

def get_review_prompts() -> dict[str, str]:
    """读取自定义行情总结提示词；为空则使用内置模板。"""
    cfg = (load().get("review_prompts") or {}) or {}
    return {
        "system_prompt": cfg.get("system_prompt") or "",
        "user_prompt": cfg.get("user_prompt") or "",
    }


def update_review_prompts(system_prompt: str = "", user_prompt: str = "") -> dict[str, str]:
    """保存自定义提示词（传空字符串即清空/恢复默认）。"""
    data = load()
    prompts = {
        "system_prompt": (system_prompt or "").strip(),
        "user_prompt": (user_prompt or "").strip(),
    }
    data["review_prompts"] = prompts
    save(data)
    return get_review_prompts()
