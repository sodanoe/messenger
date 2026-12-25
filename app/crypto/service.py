"""
AES-256-GCM encryption service.

Public API:
    encrypt_text(text: str) -> str
    decrypt_text(ciphertext: str) -> str

Storage format: base64(nonce[12] + ciphertext + tag[16])
"""

import base64
import logging
import os
from functools import lru_cache
import asyncio as _asyncio

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

logger = logging.getLogger(__name__)

_NONCE_SIZE = 12


@lru_cache(maxsize=1)
def _get_key() -> bytes:
    from app.core.config import settings

    key = bytes.fromhex(settings.CRYPTO_KEY)
    if len(key) != 32:
        raise ValueError("CRYPTO_KEY must be 32 bytes (64 hex chars)")
    return key


def validate_key() -> None:
    _get_key()


def encrypt_text(text: str) -> str:
    nonce = os.urandom(_NONCE_SIZE)
    ct = AESGCM(_get_key()).encrypt(nonce, text.encode(), None)
    return base64.b64encode(nonce + ct).decode()


def decrypt_text(ciphertext: str) -> str:
    raw = base64.b64decode(ciphertext)
    nonce, ct = raw[:_NONCE_SIZE], raw[_NONCE_SIZE:]
    return AESGCM(_get_key()).decrypt(nonce, ct, None).decode()


# ── Async обёртки ─────────────────────────────────────────────────────
# Используй их в async-контексте (FastAPI handlers, services).
# Синхронные версии оставлены для скриптов (migrate_to_gcm.py и т.д.).


async def async_encrypt_text(text: str) -> str:
    """Non-blocking encrypt: runs in thread pool to free event loop."""
    return await _asyncio.get_running_loop().run_in_executor(None, encrypt_text, text)


async def async_decrypt_text(ciphertext: str) -> str:
    """Non-blocking decrypt: runs in thread pool to free event loop."""
    return await _asyncio.get_running_loop().run_in_executor(
        None, decrypt_text, ciphertext
    )


async def async_decrypt_safe(ciphertext: str | None) -> str:
    """Decrypt with fallback: возвращает '' для None/пустой строки, и
    маркер при ЛЮБОЙ ошибке расшифровки — включая
    InvalidTag (повреждённые данные, неверный ключ, немигрированные
    пред-GCM записи), которые НЕ являются ValueError и поэтому
    пробивали старый except (ValueError, TypeError, UnicodeDecodeError).

    Одно "плохое" сообщение не должно валить gather() для всего
    списка чатов / всей истории."""
    if not ciphertext:
        return ""
    try:
        return await async_decrypt_text(ciphertext)
    except Exception as exc:
        logger.error("Message decryption failed (%s)", type(exc).__name__)
        return "[Сообщение недоступно]"
