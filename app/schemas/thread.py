"""Personal thread subscription and inbox contracts."""
from pydantic import BaseModel, ConfigDict, StrictBool

from app.schemas.common import ApiResponse, IsoDateTime


class ThreadFollowRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    following: StrictBool


class FollowedThreadResponse(ApiResponse):
    chat_id: int
    root_id: int
    chat_name: str | None
    root_preview: str | None
    root_has_media: bool
    last_preview: str
    last_has_media: bool
    sender_username: str | None
    last_message_id: int
    created_at: IsoDateTime
    reply_count: int


class FollowedThreadListResponse(ApiResponse):
    threads: list[FollowedThreadResponse]
    next_cursor: int | None
