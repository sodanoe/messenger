"""Admin-only invitation management responses; inactive codes are redacted."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.common import ApiResponse, IsoDateTime

InviteStatus = Literal["active", "used", "expired", "revoked"]
InviteFilter = Literal["all", "active", "used", "expired", "revoked"]
InviteCleanupFilter = Literal["used", "expired", "revoked", "inactive"]
DEFAULT_INVITE_HOURS = 168


class InviteCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ttl_hours: int = Field(default=DEFAULT_INVITE_HOURS, ge=1, le=720, strict=True)


class AdminInviteResponse(ApiResponse):
    id: int
    code: str | None
    status: InviteStatus
    created_by: int
    created_by_username: str
    created_at: IsoDateTime | None
    expires_at: IsoDateTime | None
    used_by: int | None
    used_by_username: str | None
    used_at: IsoDateTime | None
    revoked_at: IsoDateTime | None


class AdminInvitesResponse(ApiResponse):
    invites: list[AdminInviteResponse]
    next_cursor: int | None


class InviteRevokeResponse(ApiResponse):
    id: int
    status: InviteStatus
    revoked_at: IsoDateTime | None

class InviteCleanupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: InviteCleanupFilter


class InviteCleanupResponse(ApiResponse):
    deleted: int
