"""Outbound integration configuration and bounded delivery diagnostics."""
from typing import Literal
import unicodedata

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.common import ApiResponse, IsoDateTime
from app.schemas.ids import EntityId


class OutgoingWebhookCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1,max_length=64,pattern=r"\S")
    chat_id: EntityId
    target_url: str = Field(min_length=1,max_length=1024)
    trigger: str = Field(min_length=1,max_length=64,pattern=r"^\S+$")
    ttl_days: int = Field(default=30,ge=1,le=365)

    @field_validator("name","trigger")
    @classmethod
    def reject_controls(cls,value: str) -> str:
        if any(unicodedata.category(char).startswith("C") for char in value):
            raise ValueError("Invalid control character")
        return value



class OutgoingWebhookResponse(ApiResponse):
    id: int
    name: str
    chat_id: int
    chat_name: str | None
    target_url: str
    trigger: str
    created_at: IsoDateTime
    expires_at: IsoDateTime
    revoked_at: IsoDateTime | None
    status: Literal["active","expired","revoked","blocked"]
    last_result: str | None
    last_http_status: int | None
    last_attempt_at: IsoDateTime | None
    dropped_count: int


class OutgoingWebhookCreatedResponse(OutgoingWebhookResponse):
    token: str


class OutgoingWebhooksResponse(ApiResponse):
    allowed_hosts: list[str]
    webhooks: list[OutgoingWebhookResponse]
    next_cursor: int | None
