"""Additive API v1 channel contracts."""

from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.common import ApiResponse, IsoDateTime
from app.schemas.ids import EntityId

Visibility = Literal["public", "private"]


class CreateChannelRequest(BaseModel):
    name: str = Field(min_length=1, max_length=128, pattern=r"\S")
    slug: str = Field(min_length=3, max_length=64, pattern=r"^[a-z0-9][a-z0-9-]{1,62}[a-z0-9]$")
    visibility: Visibility = "public"
    description: str = Field(default="", max_length=512)


class TransferOwnershipRequest(BaseModel):
    user_id: EntityId


class ChannelSummary(ApiResponse):
    slug: str
    visibility: Visibility
    description: str


class ChannelResponse(ChannelSummary):
    id: int
    name: str
    created_at: IsoDateTime
    role: Literal["admin", "member"] | None


class ChannelListResponse(ApiResponse):
    channels: list[ChannelResponse]
    next_cursor: int | None
