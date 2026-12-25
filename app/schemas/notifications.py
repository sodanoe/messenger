"""Private account and membership notification settings."""
from pydantic import BaseModel, ConfigDict, StrictBool

from app.schemas.common import ApiResponse, NotificationLevel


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
