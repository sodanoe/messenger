"""Private account and membership notification settings."""
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from app.schemas.common import ApiResponse, IsoDateTime, NotificationLevel


class NotificationPreferenceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    level: NotificationLevel
    if_unset: StrictBool = False


class NotificationPreferenceResponse(ApiResponse):
    notification_level: NotificationLevel | None


class ChatNotificationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    muted: StrictBool
    if_unset: StrictBool = False


class ChatNotificationResponse(ApiResponse):
    notifications_muted: bool | None

class TemporaryDndRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # 0 clears; durations are chosen against the server clock.
    minutes: int = Field(strict=True, ge=0, le=7*24*60)


class TemporaryDndResponse(ApiResponse):
    dnd_until: IsoDateTime | None
    dnd_server_time: IsoDateTime
