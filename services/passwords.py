# -*- coding: utf-8 -*-
"""口令哈希工具 —— 统一使用 werkzeug PBKDF2 哈希，并兼容历史明文口令。

设计要点：
- 新写入的用户口令一律哈希存储（`pbkdf2:sha256:...`）。
- 校验时同时支持哈希与历史明文，便于平滑迁移（明文比对使用常量时间比较）。
- 不引入额外依赖：werkzeug 随 Flask 一起安装。
"""
from __future__ import annotations

import hmac

# werkzeug 各版本生成的哈希前缀
_HASH_PREFIXES = ("pbkdf2:", "scrypt:", "argon2")


def is_hash(value: str | None) -> bool:
    """判断字符串是否已是哈希值。"""
    return bool(value) and str(value).startswith(_HASH_PREFIXES)


def hash_password(password: str) -> str:
    """生成口令哈希。"""
    from werkzeug.security import generate_password_hash
    return generate_password_hash(str(password), method="pbkdf2:sha256", salt_length=16)


def verify_password(stored: str | None, password: str) -> bool:
    """校验口令：哈希走 check_password_hash，明文走常量时间比较。"""
    stored = str(stored or "")
    if not stored:
        return False
    if is_hash(stored):
        try:
            from werkzeug.security import check_password_hash
            return check_password_hash(stored, password)
        except Exception:
            return False
    return hmac.compare_digest(stored, str(password or ""))


def ensure_hashed(password: str) -> str:
    """已是哈希则原样返回；明文则哈希后返回；空值原样返回。"""
    if not password:
        return password
    return password if is_hash(password) else hash_password(password)
