"""Organization account administration; no credential or private profile fields."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, StrictBool

from app.schemas.common import ApiResponse, IsoDateTime

AccountFilter = Literal["all","active","inactive"]


class AdminUserResponse(ApiResponse):
    id: int
    username: str
    is_admin: bool
    is_primary_admin: bool
    is_active: bool
    deactivated_at: IsoDateTime | None


class AdminUsersResponse(ApiResponse):
    users: list[AdminUserResponse]
    next_cursor: int | None


class AccountActivationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    active: StrictBool


class AccountRoleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["admin","member"]
