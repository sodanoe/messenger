import uuid
from datetime import datetime, timedelta, timezone

import jwt
from jwt.exceptions import InvalidTokenError as JWTError

from app.core.config import settings

ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = settings.JWT_EXPIRE_MINUTES
REFRESH_TOKEN_EXPIRE_DAYS = 30


def create_access_token(user_id: int, sid: str, factor_epoch: int = 0) -> str:
    expire = datetime.now(timezone.utc) + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    payload = {"sub": str(user_id), "exp": expire, "type": "access", "sid": sid, "factor_epoch": factor_epoch}
    return jwt.encode(payload, settings.JWT_SECRET, algorithm=ALGORITHM)


def create_refresh_token(user_id: int, factor_epoch: int = 0) -> str:
    expire = datetime.now(timezone.utc) + timedelta(days=REFRESH_TOKEN_EXPIRE_DAYS)
    payload = {
        "sub": str(user_id),
        "exp": expire,
        "type": "refresh",
        "jti": str(uuid.uuid4()),
        "factor_epoch": factor_epoch,
    }
    return jwt.encode(payload, settings.JWT_SECRET, algorithm=ALGORITHM)


def valid_factor_epoch(value) -> bool:
    return type(value) is int and 0 <= value <= 2**63 - 1


def _decode_session(token: str, kind: str, session_claim: str) -> tuple[int, str, int]:
    # Preserve the existing HS256 wire format and reject missing expiry/claims.
    payload = jwt.decode(
        token, settings.JWT_SECRET, algorithms=[ALGORITHM],
        options={"require": ["exp", "sub", "type", session_claim]},
    )
    sid = payload.get(session_claim)
    sub = payload.get("sub")
    if payload.get("type") != kind or not isinstance(sid, str) or not sid or len(sid) > 128:
        raise JWTError("Invalid token type or session")
    try:
        if not isinstance(sub, str):
            raise ValueError
        user_id = int(sub)
        if not 1 <= user_id <= 2147483647 or str(user_id) != sub:
            raise ValueError
    except (ValueError, TypeError):
        raise JWTError("Invalid token subject") from None
    # Legacy signed tokens are epoch zero only; never coerce arbitrary values.
    factor_epoch = payload.get("factor_epoch", 0)
    if not valid_factor_epoch(factor_epoch):
        raise JWTError("Invalid token epoch")
    return user_id, sid, factor_epoch


def decode_access_token_with_epoch(token: str) -> tuple[int, str, int]:
    return _decode_session(token, "access", "sid")


def decode_refresh_token_with_epoch(token: str) -> tuple[int, str, int]:
    return _decode_session(token, "refresh", "jti")


def decode_access_token(token: str) -> tuple[int, str]:
    uid, sid, _ = decode_access_token_with_epoch(token)
    return uid, sid


def decode_refresh_token(token: str) -> tuple[int, str]:
    uid, sid, _ = decode_refresh_token_with_epoch(token)
    return uid, sid
