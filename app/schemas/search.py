"""Bounded encrypted-history search contracts."""

from typing import Literal

from pydantic import AwareDatetime, BaseModel, Field, field_validator, model_validator

from app.schemas.common import ApiResponse, IsoDateTime
from app.schemas.ids import EntityId
from app.schemas.text import NO_NUL_PATTERN


class MessageSearchRequest(BaseModel):
    q: str = Field(default="", max_length=128, pattern=NO_NUL_PATTERN)
    chat_id: EntityId | None = None
    cursor: EntityId | None = None
    limit: int = Field(default=30, ge=1, le=100)
    sender: str | None = Field(default=None, max_length=64, pattern=NO_NUL_PATTERN)
    since: AwareDatetime | None = None
    until: AwareDatetime | None = None
    attachment: Literal["any", "image", "file", "none"] | None = None

    @field_validator("sender")
    @classmethod
    def normalize_sender(cls, value: str | None):
        if value is None:
            return None
        value = value.strip().removeprefix("@").strip()
        if not value:
            raise ValueError("Empty sender filter")
        return value

    @model_validator(mode="after")
    def valid_filters(self):
        if self.since is not None and self.until is not None and self.since >= self.until:
            raise ValueError("Invalid date range")
        if not self.q.strip() and not any((self.sender,self.since,self.until,self.attachment,self.chat_id)):
            raise ValueError("Provide text or a filter")
        return self


class MessageSearchResult(ApiResponse):
    message_id: int
    chat_id: int
    chat_name: str | None
    sender_id: int
    sender_username: str | None
    excerpt: str
    created_at: IsoDateTime
    thread_root_id: int | None
    attachment_kind: Literal["image", "file"] | None = None
    file_name: str | None = None


class MessageSearchResponse(ApiResponse):
    results: list[MessageSearchResult]
    next_cursor: int | None
    scanned: int
