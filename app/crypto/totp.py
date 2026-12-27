"""Versioned, account-bound TOTP encryption and keyed recovery digests."""
import base64
import hashlib
import hmac
import os
import re
from functools import lru_cache

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.core.config import settings

_SEED = re.compile(r"[A-Z2-7]{32}")
_BACKUP = re.compile(r"msng_2fa_[A-Za-z0-9_-]{22,64}")


@lru_cache(maxsize=4)
def _key(master_hex: str, purpose: bytes) -> bytes:
    master = bytes.fromhex(master_hex)
    if len(master) != 32:
        raise ValueError("Invalid TOTP encryption key")
    return HKDF(
        algorithm=hashes.SHA256(), length=32, salt=None,
        info=b"messenger/totp/v1/" + purpose,
    ).derive(master)


def _aad(uid: int, credential_id: str) -> bytes:
    return f"messenger/totp/v1/{uid}/{credential_id}".encode("ascii")


def encrypt_seed(uid: int, credential_id: str, seed: str) -> str:
    if not _SEED.fullmatch(seed):
        raise ValueError("Invalid TOTP seed")
    nonce = os.urandom(12)
    cipher = AESGCM(_key(settings.CRYPTO_KEY, b"seed")).encrypt(nonce, seed.encode("ascii"), _aad(uid, credential_id))
    return "v1:" + base64.b64encode(nonce + cipher).decode("ascii")


def decrypt_seed(uid: int, credential_id: str, ciphertext: str) -> str:
    if not ciphertext.startswith("v1:") or len(ciphertext) > 160:
        raise ValueError("Invalid TOTP ciphertext")
    raw = base64.b64decode(ciphertext[3:], validate=True)
    if len(raw) != 12 + 32 + 16:
        raise ValueError("Invalid TOTP ciphertext")
    seed = AESGCM(_key(settings.CRYPTO_KEY, b"seed")).decrypt(raw[:12], raw[12:], _aad(uid, credential_id)).decode("ascii")
    if not _SEED.fullmatch(seed):
        raise ValueError("Invalid TOTP seed")
    return seed


def backup_digest(uid: int, credential_id: str, code: str) -> str | None:
    if not _BACKUP.fullmatch(code):
        return None
    data = _aad(uid, credential_id) + b"/" + code.encode("ascii")
    return hmac.new(_key(settings.CRYPTO_KEY, b"backup"), data, hashlib.sha256).hexdigest()
