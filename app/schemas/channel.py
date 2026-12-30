"""Additive API v1 channel contracts."""

from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.common import ApiResponse, IsoDateTime
from app.schemas.ids import EntityId, MAX_ENTITY_ID

Visibility = Literal["public", "private"]
PostingPolicy = Literal["open", "news"]
AuthorId = Annotated[int, Field(strict=True, ge=1, le=MAX_ENTITY_ID)]


class CreateChannelRequest(BaseModel):
    name: str = Field(min_length=1, max_length=128, pattern=r"\S")
    slug: str = Field(min_length=3, max_length=64, pattern=r"^[a-z0-9][a-z0-9-]{1,62}[a-z0-9]$")
    visibility: Visibility = "public"
    posting_policy: PostingPolicy = "open"
    description: str = Field(default="", max_length=512)


class UpdateChannelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Slug and visibility are deliberately immutable in this operation.
    name: str | None = Field(default=None, max_length=128, pattern=r"\S")
    description: str | None = Field(default=None, max_length=512)

    posting_policy: PostingPolicy | None = None
    author_ids: list[AuthorId] | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def require_field(self) -> Self:
        if all(value is None for value in (self.name, self.description, self.posting_policy, self.author_ids)):
            raise ValueError("Provide channel changes")
        if self.author_ids is not None and len(set(self.author_ids)) != len(self.author_ids):
            raise ValueError("Duplicate author IDs")
        return self


class TransferOwnershipRequest(BaseModel):
    user_id: EntityId


class ChannelSummary(ApiResponse):
    posting_policy: PostingPolicy = "open"
    can_post: bool = True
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
