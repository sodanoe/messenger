from typing import Literal

from app.schemas.common import ApiResponse, IsoDateTime

GroupMention = Literal["channel", "here"]


class MentionResponse(ApiResponse):
    user_id: int
    username: str


class MentionCandidateResponse(ApiResponse):
    user_id: int | None
    username: str
    token: str
    group: GroupMention | None = None


class InboxMentionResponse(ApiResponse):
    message_id: int
    chat_id: int
    chat_name: str | None
    sender_id: int
    sender_username: str | None
    content_preview: str
    created_at: IsoDateTime
    thread_root_id: int | None
    read: bool


class MentionListResponse(ApiResponse):
    mentions: list[InboxMentionResponse]
    next_cursor: int | None
