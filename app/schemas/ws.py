"""Public server-to-client WebSocket frames (legacy and v1).

The Redis-only revoke control message is deliberately not a public event.
"""
from typing import Literal

from app.core.branding import BRAND_NAME
from pydantic import TypeAdapter

from app.schemas.chat import AlbumAttachmentResponse, AttachmentResponse, ReactionResponse, ReplyResponse
from app.schemas.common import ApiResponse, IsoDateTime
from app.schemas.mention import GroupMention, MentionResponse
from app.schemas.rich import RichMessageFields


class MessageEvent(RichMessageFields):
    type: Literal["new_message"]
    id: int
    chat_id: int
    sender_id: int
    sender_username: str | None
    sender_is_bot: bool = False
    content: str
    created_at: IsoDateTime
    media_url: str | None
    attachment: AttachmentResponse | None = None
    attachments: list[AlbumAttachmentResponse] | None = None
    thread_root_id: int | None = None
    mentions: list[MentionResponse] | None = None
    group_mention: GroupMention | None = None
    group_mentioned: bool = False


class NewMessageEvent(MessageEvent):
    change_version: int
    reply_to: ReplyResponse | None


class ReplayMessageEvent(MessageEvent):
    replay: Literal[True]


class ChatEvent(ApiResponse):
    chat_id: int


class ThreadUpdatedEvent(ChatEvent):
    type: Literal["thread_updated"]
    root_id: int
    reply_count: int
    change_version: int


class ThreadFollowUpdatedEvent(ChatEvent):
    type: Literal["thread_follow_updated"]
    root_id: int


class MessageReferenceEvent(ChatEvent):
    message_id: int


class MessageEditedEvent(MessageReferenceEvent, RichMessageFields):
    type: Literal["message_edited"]
    change_version: int
    content: str
    mentions: list[MentionResponse] | None = None
    new_mention_user_ids: list[int] | None = None
    group_mention: GroupMention | None = None


class ReactionUpdateEvent(MessageReferenceEvent):
    type: Literal["reaction_update"]
    change_version: int
    reactions: list[ReactionResponse]


class MessageReferenceUpdateEvent(MessageReferenceEvent):
    type: Literal["message_deleted", "chat_read", "messages_read"]


class MembershipEvent(ChatEvent):
    type: Literal["group_member_added", "member_removed"]
    chat_name: str | None


class ChatUpdateEvent(ChatEvent):
    type: Literal["chat_deleted", "chat_updated", "pins_updated", "chat_notification_updated"]


class UserEvent(ApiResponse):
    type: Literal["user_online", "user_offline", "profile_updated", "contact_updated", "presence_privacy_updated", "saved_messages_updated", "notification_preferences_updated", "appearance_preferences_updated", "chat_categories_updated", "account_role_updated", "password_recovery_requested", "password_recovery_used", "password_recovery_cancelled", "totp_security_updated"]
    user_id: int


class ContactsOnlineEvent(ApiResponse):
    type: Literal["contacts_online"]
    user_ids: list[int]


class ControlEvent(ApiResponse):
    type: Literal["pong", "resync_required"]


ServerEvent = (
    NewMessageEvent | ReplayMessageEvent | MessageEditedEvent | ReactionUpdateEvent
    | ThreadUpdatedEvent | ThreadFollowUpdatedEvent | MessageReferenceUpdateEvent | MembershipEvent | ChatUpdateEvent | UserEvent
    | ContactsOnlineEvent | ControlEvent
)
server_event_adapter = TypeAdapter(ServerEvent)


def server_event_schema() -> dict:
    """JSON Schema 2020-12 describing the current payloads, not Redis internals."""
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": f"{BRAND_NAME} WebSocket server event v1",
        **server_event_adapter.json_schema(mode="serialization"),
    }
