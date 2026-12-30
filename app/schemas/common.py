"""Public JSON response contracts shared by legacy HTTP and API v1."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer, WithJsonSchema, model_validator

# Match FastAPI's existing jsonable_encoder datetime representation, including
# the timezone offset (+00:00 rather than changing existing strings to Z).
IsoDateTime = Annotated[
    datetime,
    PlainSerializer(lambda value: value.isoformat(), return_type=str),
    WithJsonSchema({"type": "string", "format": "date-time"}, mode="serialization"),
]


class ApiResponse(BaseModel):
    # Explicit response fields prevent accidental leaks of internal attributes.
    model_config = ConfigDict(extra="forbid")


class TokenResponse(ApiResponse):
    access_token: str
    token_type: Literal["bearer"]


class InviteResponse(ApiResponse):
    code: str


class WsTicketResponse(ApiResponse):
    ticket: str


FontSize = Literal["default", "smaller", "smallest"]
NotificationLevel = Literal["all", "mentions", "off"]


class DndSchedule(ApiResponse):
    start_minute: int = Field(strict=True, ge=0, le=1439)
    end_minute: int = Field(strict=True, ge=0, le=1439)
    timezone: str = Field(strict=True, min_length=1, max_length=64)

    @model_validator(mode="after")
    def different_endpoints(self):
        if self.start_minute == self.end_minute:
            raise ValueError("Quiet hours must not have identical start and end")
        return self


class UserProfileResponse(ApiResponse):
    id: int
    username: str
    last_seen: IsoDateTime | None
    show_last_seen: bool = True
    font_size: FontSize = "default"
    notification_level: NotificationLevel | None = None
    dnd_until: IsoDateTime | None = None
    dnd_server_time: IsoDateTime | None = None
    dnd_schedule: DndSchedule | None = None
    recovery_requested_at: IsoDateTime | None = None
    recovery_used_at: IsoDateTime | None = None
    recovery_pending: bool = False
    avatar_url: str | None
    avatar_id: int | None
    is_admin: bool
    can_manage_roles: bool = False
    status: str


class UserSearchResponse(ApiResponse):
    is_bot: bool = Field(default=False, exclude_if=lambda value: not value)
    id: int
    username: str
    avatar_url: str | None


class UserDirectoryResponse(ApiResponse):
    users: list[UserSearchResponse]
    next_cursor: str | None


class ContactCreatedResponse(ApiResponse):
    id: int
    contact_user_id: int
    username: str


class ContactResponse(ApiResponse):
    is_bot: bool = False
    id: int
    contact_user_id: int
    avatar_url: str | None
    username: str | None
    status: Literal["pending", "accepted", "blocked"]
    has_unread: bool
    is_online: bool
    is_active: bool = True
    last_seen_at: IsoDateTime | None = None
    last_message: str | None


class BlockedUserResponse(ApiResponse):
    user_id: int
    username: str


class AvatarResponse(ApiResponse):
    id: int
    url: str
    created_at: IsoDateTime


class AvatarUploadResponse(ApiResponse):
    id: int
    url: str
    size: int


class MediaResponse(ApiResponse):
    id: int
    url: str
    original_name: str
    size: int


class MediaSettingsResponse(ApiResponse):
    quality: int
    max_size: int
    colors: int
    ttl_days: int
    max_upload_mb: int


class EmojiResponse(ApiResponse):
    id: int
    shortcode: str
    url: str
    can_delete: bool


class EmojiListResponse(ApiResponse):
    emojis: list[EmojiResponse]
