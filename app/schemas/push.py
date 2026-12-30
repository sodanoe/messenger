"""Authenticated opt-in enrollment API. No endpoint/key fields in responses."""
from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator

from app.core.push_enrollment import decode_key, validate_public_key


class PushKeys(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    p256dh: str = Field(min_length=87, max_length=87)
    auth: str = Field(min_length=22, max_length=22)

    @field_validator("p256dh")
    @classmethod
    def valid_p256dh(cls, value):
        return validate_public_key(value)

    @field_validator("auth")
    @classmethod
    def valid_auth(cls, value):
        decode_key(value, 16)
        return value


class PushEnrollment(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    endpoint: str = Field(min_length=1, max_length=2048)
    keys: PushKeys
    expirationTime: StrictInt | None = Field(default=None, ge=1, le=253402300799999)


class PushEnrollmentRecord(BaseModel):
    id: UUID
    created_at: datetime
    expires_at: datetime


class PushEnrollmentStatus(BaseModel):
    enrollment_enabled: bool
    delivery_available: bool
    application_server_key: str | None
    subscriptions: list[PushEnrollmentRecord]
