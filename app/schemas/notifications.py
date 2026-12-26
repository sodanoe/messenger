"""Private account and membership notification settings."""
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator

from app.schemas.common import ApiResponse, DndSchedule, IsoDateTime, NotificationLevel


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

class DndPreferencesResponse(TemporaryDndResponse):
    dnd_schedule: DndSchedule | None


class ScheduledDndRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schedule: DndSchedule | None

    @field_validator("schedule")
    @classmethod
    def validate_timezone(cls, schedule):
        if schedule is None:
            return None
        name = schedule.timezone
        if (name != "UTC" and "/" not in name) or name.startswith(("posix/", "right/")):
            raise ValueError("Choose an IANA time zone")
        try:
            ZoneInfo(name)
        except (ValueError, ZoneInfoNotFoundError):
            raise ValueError("Unknown IANA time zone") from None
        return schedule


class ScheduledDndResponse(ApiResponse):
    dnd_schedule: DndSchedule | None
    dnd_server_time: IsoDateTime
