"""Personal thread subscription and inbox contracts."""
from pydantic import BaseModel, ConfigDict, StrictBool

from app.schemas.common import ApiResponse, IsoDateTime
from app.schemas.ids import EntityId


class ThreadFollowRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    following: StrictBool


class ThreadReadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message_id: EntityId


class ThreadReadResponse(ApiResponse):
    following: bool
    read_through: int | None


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
    unread_count: int
    read_through: int | None


class FollowedThreadListResponse(ApiResponse):
    threads: list[FollowedThreadResponse]
    next_cursor: int | None
