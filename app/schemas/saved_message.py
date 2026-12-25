"""Personal saved message contracts."""
from pydantic import BaseModel, ConfigDict, StrictBool

from app.schemas.common import ApiResponse, IsoDateTime


class SaveMessageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    saved: StrictBool


class SavedMessageState(ApiResponse):
    saved: bool


class SavedMessageResponse(ApiResponse):
    id: int
    chat_id: int
    message_id: int
    thread_root_id: int | None
    chat_name: str | None
    sender_username: str | None
    content_preview: str
    has_media: bool
    saved_at: IsoDateTime


class SavedMessagesResponse(ApiResponse):
    messages: list[SavedMessageResponse]
    next_cursor: int | None
