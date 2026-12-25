import uuid
from datetime import datetime, timedelta, timezone

import jwt
from jwt.exceptions import InvalidTokenError as JWTError

from app.core.config import settings

ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = settings.JWT_EXPIRE_MINUTES
REFRESH_TOKEN_EXPIRE_DAYS = 30


def create_access_token(user_id: int, sid: str) -> str:
    expire = datetime.now(timezone.utc) + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    payload = {"sub": str(user_id), "exp": expire, "type": "access", "sid": sid}
    return jwt.encode(payload, settings.JWT_SECRET, algorithm=ALGORITHM)


def create_refresh_token(user_id: int) -> str:
    expire = datetime.now(timezone.utc) + timedelta(days=REFRESH_TOKEN_EXPIRE_DAYS)
    payload = {
        "sub": str(user_id),
        "exp": expire,
        "type": "refresh",
        "jti": str(uuid.uuid4()),
    }
    return jwt.encode(payload, settings.JWT_SECRET, algorithm=ALGORITHM)


def _decode_session(token: str, kind: str, session_claim: str) -> tuple[int, str]:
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
    return user_id, sid


def decode_access_token(token: str) -> tuple[int, str]:
    return _decode_session(token, "access", "sid")


def decode_refresh_token(token: str) -> tuple[int, str]:
    return _decode_session(token, "refresh", "jti")
