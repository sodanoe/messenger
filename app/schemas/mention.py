from app.schemas.common import ApiResponse, IsoDateTime


class MentionResponse(ApiResponse):
    user_id: int
    username: str


class MentionCandidateResponse(MentionResponse):
    token: str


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
