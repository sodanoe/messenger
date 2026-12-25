"""Additive API v1 channel contracts."""

from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.common import ApiResponse, IsoDateTime
from app.schemas.ids import EntityId

Visibility = Literal["public", "private"]


class CreateChannelRequest(BaseModel):
    name: str = Field(min_length=1, max_length=128, pattern=r"\S")
    slug: str = Field(min_length=3, max_length=64, pattern=r"^[a-z0-9][a-z0-9-]{1,62}[a-z0-9]$")
    visibility: Visibility = "public"
    description: str = Field(default="", max_length=512)


class UpdateChannelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Slug and visibility are deliberately immutable in this operation.
    name: str | None = Field(default=None, max_length=128, pattern=r"\S")
    description: str | None = Field(default=None, max_length=512)

    @model_validator(mode="after")
    def require_field(self) -> Self:
        if self.name is None and self.description is None:
            raise ValueError("Provide name or description")
        return self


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
    archived: bool = False


class ChannelListResponse(ApiResponse):
    channels: list[ChannelResponse]
    next_cursor: int | None
