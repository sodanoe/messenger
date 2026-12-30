"""Purpose-separated encrypted subscription storage, bound to user and row."""
import base64
import hashlib
import hmac
import json
import os
from functools import lru_cache

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.core.config import settings


@lru_cache(maxsize=4)
def _key(master: str, purpose: bytes) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None,
                info=b"messenger/push/v1/" + purpose).derive(bytes.fromhex(master))


def endpoint_digest(endpoint: str) -> str:
    return hmac.new(_key(settings.CRYPTO_KEY, b"digest"), endpoint.encode("ascii"), hashlib.sha256).hexdigest()


def _aad(user_id, subscription_id) -> bytes:
    return f"messenger/push/v1/{user_id}/{subscription_id}".encode("ascii")


def encrypt_subscription(user_id, subscription_id, value: dict) -> str:
    nonce = os.urandom(12)
    raw = json.dumps(value, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    encrypted = AESGCM(_key(settings.CRYPTO_KEY, b"cipher")).encrypt(nonce, raw, _aad(user_id, subscription_id))
    return base64.b64encode(nonce + encrypted).decode("ascii")


def decrypt_subscription(user_id, subscription_id, ciphertext: str) -> dict:
    raw = base64.b64decode(ciphertext, validate=True)
    result = AESGCM(_key(settings.CRYPTO_KEY, b"cipher")).decrypt(raw[:12], raw[12:], _aad(user_id, subscription_id))
    return json.loads(result)
