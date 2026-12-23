import uuid
from datetime import datetime, timedelta, timezone

from jose import JWTError, jwt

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


def decode_access_token(token: str) -> tuple[int, str]:
    payload = jwt.decode(token, settings.JWT_SECRET, algorithms=[ALGORITHM])
    if (
        payload.get("type") != "access"
        or not payload.get("sid")
        or not payload.get("sub")
    ):
        raise JWTError("Invalid access token")
    return int(payload["sub"]), payload["sid"]


def decode_refresh_token(token: str) -> tuple[int, str]:
    payload = jwt.decode(token, settings.JWT_SECRET, algorithms=[ALGORITHM])
    if payload.get("type") != "refresh":
        raise JWTError("Wrong token type")
    sub = payload.get("sub")
    jti = payload.get("jti")
    if sub is None or jti is None:
        raise JWTError("Missing sub or jti claim")
    return int(sub), jti
