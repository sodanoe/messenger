"""Owner-managed GIPHY Web API key preparation; no provider network I/O."""
import json
import re
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, SecretStr, field_validator, model_validator
from redis.exceptions import RedisError

from app.core.config import settings
from app.schemas.common import ApiResponse

# Not a portable backup key: new installations/restores start unconfigured.
# This is a browser-visible vendor app key once online viewing is approved,
# not a Messenger authentication credential or a server-only secret.
GIPHY_KEY = "admin:giphy:web_config"
KEY_PATTERN = re.compile(r"[A-Za-z0-9_-]{16,128}")


def valid_giphy_key(value: str) -> bool:
    return isinstance(value, str) and KEY_PATTERN.fullmatch(value) is not None


class GiphySettingsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["save", "clear", "enable", "disable"]
    api_key: SecretStr | None = None

    @field_validator("api_key")
    @classmethod
    def validate_key(cls, value: SecretStr | None):
        if value is not None and not valid_giphy_key(value.get_secret_value()):
            raise ValueError("Invalid GIPHY Web API key format")
        return value

    @model_validator(mode="after")
    def validate_action(self):
        if (self.action == "save") != (self.api_key is not None):
            raise ValueError("A GIPHY key is required only for save")
        return self


class GiphySettingsResponse(ApiResponse):
    configured: bool
    enabled: bool
    deployment_ready: bool
    online_available: bool


class GiphyPublicStatus(ApiResponse):
    online_available: bool


class GiphyConsentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # Strict bool prevents numeric coercion and explicit false is not consent.
    accepted: bool

    @field_validator("accepted", mode="before")
    @classmethod
    def explicit_true(cls, value):
        if value is not True:
            raise ValueError("Explicit GIPHY consent required")
        return value


class GiphyBrowserKey(ApiResponse):
    api_key: str


async def _read(redis) -> tuple[str | None, bool]:
    try:
        raw = await redis.get(GIPHY_KEY)
        if raw is None:
            return None, False
        record = json.loads(raw)
        if (not isinstance(record, dict) or set(record) != {"key", "enabled"}
            or not valid_giphy_key(record["key"]) or type(record["enabled"]) is not bool):
            raise ValueError
        return record["key"], record["enabled"]
    except (RedisError, ValueError, TypeError):
        raise HTTPException(503, "GIPHY settings unavailable") from None


def _status(key: str | None, enabled: bool) -> GiphySettingsResponse:
    ready = settings.GIPHY_SEARCH_ENABLED
    return GiphySettingsResponse(configured=key is not None, enabled=bool(key and enabled),
                                 deployment_ready=ready, online_available=bool(key and enabled and ready))


async def giphy_settings(redis) -> GiphySettingsResponse:
    return _status(*await _read(redis))


async def update_giphy_settings(redis, request: GiphySettingsRequest) -> GiphySettingsResponse:
    try:
        async with redis.lock("admin:giphy:write_lock", timeout=10, blocking_timeout=2):
            # Clearing or replacing a bad restored record is always possible.
            if request.action == "clear":
                await redis.delete(GIPHY_KEY)
                return _status(None, False)
            if request.action == "save":
                key, enabled = request.api_key.get_secret_value(), False
            else:
                key, enabled = await _read(redis)
                if request.action == "enable":
                    if not key or not settings.GIPHY_SEARCH_ENABLED:
                        raise HTTPException(409, "GIPHY activation unavailable")
                    enabled = True
                else:
                    enabled = False
            if key:
                await redis.set(GIPHY_KEY, json.dumps({"key": key, "enabled": enabled}, separators=(",", ":")))
            return _status(key, enabled)
    except RedisError:
        raise HTTPException(503, "GIPHY settings unavailable") from None


async def giphy_public_status(redis) -> GiphyPublicStatus:
    # Preserve the local-only path even if a disabled installation's Redis
    # record is absent/corrupted; no provider call or key read required.
    if not settings.GIPHY_SEARCH_ENABLED:
        return GiphyPublicStatus(online_available=False)
    return GiphyPublicStatus(online_available=(await giphy_settings(redis)).online_available)


async def giphy_browser_key(redis) -> GiphyBrowserKey:
    if not settings.GIPHY_SEARCH_ENABLED:
        raise HTTPException(409, "GIPHY activation unavailable")
    key, enabled = await _read(redis)
    if not key or not enabled:
        raise HTTPException(409, "GIPHY activation unavailable")
    return GiphyBrowserKey(api_key=key)
