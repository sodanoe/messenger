"""One-way integration request and administrator list contracts."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.common import ApiResponse, IsoDateTime
from app.schemas.ids import EntityId


class IncomingWebhookCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=64, pattern=r"\S")
    chat_id: EntityId
    ttl_days: int = Field(default=30, ge=1, le=365)


class IncomingWebhookResponse(ApiResponse):
    id: int
    name: str
    chat_id: int
    chat_name: str | None
    prefix: str
    created_at: IsoDateTime
    expires_at: IsoDateTime
    revoked_at: IsoDateTime | None
    status: Literal["active", "expired", "revoked"]


class IncomingWebhookCreatedResponse(IncomingWebhookResponse):
    token: str


class IncomingWebhooksResponse(ApiResponse):
    webhooks: list[IncomingWebhookResponse]
    next_cursor: int | None


class IncomingWebhookChat(ApiResponse):
    id: int
    name: str | None


class IncomingWebhookChatsResponse(ApiResponse):
    chats: list[IncomingWebhookChat]
    next_cursor: int | None


class IncomingEventRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event_id: str | None = Field(default=None, min_length=1, max_length=128, pattern=r"\S")
    text: str = Field(min_length=1, max_length=32768, pattern=r"\S")


class IncomingEventResponse(ApiResponse):
    id: int
    deduplicated: bool = False
