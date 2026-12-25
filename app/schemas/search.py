"""Bounded encrypted-history search contracts."""

from pydantic import BaseModel, Field

from app.schemas.common import ApiResponse, IsoDateTime


class MessageSearchRequest(BaseModel):
    q: str = Field(min_length=1, max_length=128, pattern=r"\S")
    chat_id: int | None = Field(default=None, ge=1, le=2147483647)
    cursor: int | None = Field(default=None, ge=1, le=2147483647)
    limit: int = Field(default=30, ge=1, le=100)


class MessageSearchResult(ApiResponse):
    message_id: int
    chat_id: int
    chat_name: str | None
    sender_id: int
    sender_username: str | None
    excerpt: str
    created_at: IsoDateTime
    thread_root_id: int | None


class MessageSearchResponse(ApiResponse):
    results: list[MessageSearchResult]
    next_cursor: int | None
    scanned: int
