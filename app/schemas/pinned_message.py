"""Shared pinned-message response contracts."""
from pydantic import BaseModel, ConfigDict, StrictBool

from app.schemas.common import ApiResponse, IsoDateTime


class PinMessageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pinned: StrictBool


class PinnedMessageState(ApiResponse):
    pinned: bool
    can_modify: bool


class PinnedMessageResponse(ApiResponse):
    id: int
    chat_id: int
    message_id: int
    thread_root_id: int | None
    sender_username: str | None
    pinned_by_username: str | None
    content_preview: str
    has_media: bool
    pinned_at: IsoDateTime


class PinnedMessagesResponse(ApiResponse):
    messages: list[PinnedMessageResponse]
    next_cursor: int | None
    can_modify: bool
