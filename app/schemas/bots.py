"""Public bot and token contracts: never serialize a stored credential digest."""
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.common import ApiResponse, IsoDateTime
from app.schemas.identity import normalize_username
from app.schemas.ids import EntityId

BotScope = Literal["chats:read", "messages:read", "messages:write"]


class BotCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=3, max_length=64)

    @field_validator("username")
    @classmethod
    def validate_username(cls, value: str) -> str:
        return normalize_username(value)


class BotResponse(ApiResponse):
    id: int
    username: str
    is_active: bool
    deactivated_at: IsoDateTime | None


class BotListResponse(ApiResponse):
    bots: list[BotResponse]
    next_cursor: int | None


class BotTokenCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=64, pattern=r"\S")
    scopes: list[BotScope] = Field(min_length=1, max_length=3)
    ttl_days: int = Field(default=30, ge=1, le=365)

    @field_validator("scopes")
    @classmethod
    def unique_scopes(cls, scopes):
        if len(set(scopes)) != len(scopes):
            raise ValueError("Duplicate scopes")
        return scopes


class BotTokenResponse(ApiResponse):
    id: int
    name: str
    prefix: str
    scopes: list[BotScope]
    created_at: IsoDateTime
    expires_at: IsoDateTime
    revoked_at: IsoDateTime | None
    status: Literal["active", "expired", "revoked"]


class BotTokenCreatedResponse(BotTokenResponse):
    token: str


class BotTokensResponse(ApiResponse):
    tokens: list[BotTokenResponse]
    next_cursor: int | None


class BotChatResponse(ApiResponse):
    id: int
    type: Literal["direct", "group"]
    name: str | None
    archived: bool


class BotChatsResponse(ApiResponse):
    chats: list[BotChatResponse]
    next_cursor: int | None


class BotSendMessageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    content: str = Field(min_length=1, max_length=32768, pattern=r"\S")
    client_id: UUID
    reply_to_id: EntityId | None = None
    thread_root_id: EntityId | None = None


class BotSentMessageResponse(ApiResponse):
    id: int
    chat_id: int
    client_id: UUID
    created_at: IsoDateTime
    deduplicated: bool = False
