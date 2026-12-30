from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator

from app.schemas.channel import ChannelSummary
from app.schemas.common import ApiResponse, IsoDateTime
from app.schemas.ids import EntityId
from app.schemas.rich import StrictEntityId
from app.schemas.mention import GroupMention, MentionResponse
from app.schemas.rich import RichMessageFields

# ---------------------------------------------------------------------------
# Requests
# ---------------------------------------------------------------------------


class CreateDirectChatRequest(BaseModel):
    user_id: EntityId


class CreateGroupChatRequest(BaseModel):
    name: str = Field(max_length=128, pattern=r"\S")
    member_ids: list[EntityId] = Field(default_factory=list, max_length=1000)


class RenameGroupRequest(BaseModel):
    name: str = Field(max_length=128, pattern=r"\S")


class ManualUnreadResponse(ApiResponse):
    manual_unread_token: UUID | None


class ChatUnreadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    unread: StrictBool


class ChatFavoriteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    favorite: StrictBool


class ChatArchiveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    archived: StrictBool


class DirectChatVisibilityRequest(BaseModel):
    hidden: bool


class MessageContentRequest(BaseModel):
    content: str | None = Field(default=None, max_length=32768)
    media_id: EntityId | None = None
    media_ids: list[StrictEntityId] | None = Field(default=None, min_length=1, max_length=10)

    @model_validator(mode="after")
    def check_content_or_media(self) -> Self:
        content_is_empty = not self.content or not self.content.strip()
        if self.media_ids is not None and (self.media_id is not None or len(set(self.media_ids)) != len(self.media_ids)):
            raise ValueError("Provide either media_id or distinct media_ids")
        if content_is_empty and self.media_id is None and not self.media_ids:
            raise ValueError(
                "Сообщение не может быть пустым. Введите текст или прикрепите файл."
            )
        return self


class SendMessageRequest(MessageContentRequest):
    client_id: UUID | None = None
    reply_to_id: EntityId | None = None
    thread_root_id: EntityId | None = None


class DirectMessageRequest(MessageContentRequest):
    user_id: EntityId
    client_id: UUID


class ReadRequest(BaseModel):
    message_id: EntityId
    manual_unread_token: UUID | None = None


class EditMessageRequest(BaseModel):
    new_content: str = Field(max_length=32768, pattern=r"\S")
    expected_content: str | None = Field(default=None, max_length=32768)


class AddMemberRequest(BaseModel):
    user_id: EntityId


class MemberRoleRequest(BaseModel):
    role: Literal["admin", "member"]


class AddReactionRequest(BaseModel):
    emoji: str = Field(max_length=32, pattern=r"\S")


# ---------------------------------------------------------------------------
# Responses
# ---------------------------------------------------------------------------


class DirectChatCreatedResponse(ApiResponse):
    id: int
    type: Literal["direct"]
    created_at: IsoDateTime


class GroupChatCreatedResponse(ApiResponse):
    id: int
    type: Literal["group"]
    name: str
    created_at: IsoDateTime


class ChatResponse(ApiResponse):
    id: int
    type: Literal["direct", "group"]
    name: str | None
    avatar_url: str | None
    last_message: str | None
    last_message_id: int | None
    last_sender_id: int | None
    last_incoming_id: int | None
    last_timeline_incoming_id: int | None = None
    timeline_has_unread: bool = False
    read_through: int | None
    last_msg_media_id: int | None
    last_msg_file_name: str | None = None
    updated_at: IsoDateTime
    is_online: bool
    last_seen_at: IsoDateTime | None = None
    peer_active: bool | None = None
    peer_is_bot: bool = False
    has_unread: bool
    other_user_id: int | None
    # These keys are only emitted for direct chats with the relevant data.
    # exclude_unset preserves omission vs explicit null on the wire.
    peer_read_through: int | None = None
    hidden: bool = False
    contact_status: Literal["pending", "accepted", "blocked"] | None = None
    status: str | None = None
    # Channels retain the legacy group type; metadata is additive.
    channel: ChannelSummary | None = None
    archived: bool = False
    favorite: bool = False
    notifications_muted: bool | None = None
    manual_unread_token: UUID | None = None


class ChatListResponse(ApiResponse):
    chats: list[ChatResponse]


class GalleryItem(ApiResponse):
    id: int
    url: str
    attachment_id: int


class GalleryResponse(ApiResponse):
    media: list[GalleryItem]
    next_cursor: int | None


class ReactionResponse(ApiResponse):
    emoji: str
    user_id: int
    custom_emoji_url: str | None = None


class AttachmentResponse(ApiResponse):
    url: str
    name: str
    size: int


class ChatFileItem(ApiResponse):
    message_id: int
    thread_root_id: int | None
    sender_username: str | None
    created_at: IsoDateTime
    attachment: AttachmentResponse


class ChatFilesResponse(ApiResponse):
    files: list[ChatFileItem]
    next_cursor: int | None


class ReplyResponse(ApiResponse):
    content_format: Literal["rich-v1"] | None = None
    id: int
    sender_id: int
    sender_username: str | None
    content: str
    media_url: str | None
    attachment: AttachmentResponse | None = None


class AlbumAttachmentResponse(ApiResponse):
    id: int
    url: str
    original_name: str
    size: int


class MessageFields(RichMessageFields):
    sender_is_bot: bool = False
    id: int
    change_version: int
    sender_id: int
    content: str
    created_at: IsoDateTime
    reactions: list[ReactionResponse]
    reply_to: ReplyResponse | None
    media_url: str | None
    attachment: AttachmentResponse | None = None
    attachments: list[AlbumAttachmentResponse] | None = None
    thread_root_id: int | None = None
    thread_reply_count: int | None = None
    mentions: list[MentionResponse] | None = None
    group_mention: GroupMention | None = None


class MessageResponse(MessageFields):
    # History/changes always include sender_username, even when null.
    sender_username: str | None


class SentMessageResponse(MessageFields):
    chat_id: int
    client_id: UUID | None
    reply_to_id: int | None
    # An idempotent retry uses _render and marks the result; a fresh send
    # lacks these keys. Do not insert defaults in its JSON.
    sender_username: str | None = None
    deduplicated: Literal[True] | None = None


class MessageLocationResponse(ApiResponse):
    chat_id: int
    message_id: int
    thread_root_id: int | None


class MessageHistoryResponse(ApiResponse):
    messages: list[MessageResponse]
    next_cursor: int | None
    sync_cursor: int | None


class ThreadSummaryResponse(ApiResponse):
    root_id: int
    root: MessageResponse | None
    last_reply: MessageResponse
    reply_count: int
    following: bool = False


class ThreadListResponse(ApiResponse):
    threads: list[ThreadSummaryResponse]
    next_cursor: int | None


class ThreadHistoryResponse(ApiResponse):
    root_id: int
    root: MessageResponse | None
    messages: list[MessageResponse]
    next_cursor: int | None
    reply_count: int
    following: bool = False
    read_through: int | None = None
    read_tracked: bool = False


class MessageChangesResponse(ApiResponse):
    messages: list[MessageResponse]
    deleted_ids: list[int]
    sync_cursor: int
    through: int
    has_more: bool


class ReadResponse(ApiResponse):
    has_unread: bool
    read_through: int
    manual_unread_token: UUID | None = None


class OkResponse(ApiResponse):
    ok: Literal[True]


class MemberResponse(ApiResponse):
    channel_author: bool = Field(default=False, exclude_if=lambda value: not value)
    is_bot: bool = False
    id: int
    avatar_url: str | None
    username: str | None
    role: Literal["admin", "member"]
    is_active: bool = True


class MemberListResponse(ApiResponse):
    members: list[MemberResponse]
