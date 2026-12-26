"""Password recovery request bodies; never echo credentials in validation."""
from pydantic import BaseModel, ConfigDict, Field

from app.schemas.common import ApiResponse, IsoDateTime


class PasswordRecoveryIssueRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    admin_password: str = Field(min_length=1, max_length=128)


class PasswordRecoveryIssueResponse(ApiResponse):
    code: str
    expires_in: int


class PasswordRecoveryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=1, max_length=64)
    code: str = Field(min_length=54, max_length=54, pattern=r"^msng_(reset|saved)_[A-Za-z0-9_-]{43}$")
    new_password: str = Field(min_length=6, max_length=72)


class PersonalRecoveryPassword(BaseModel):
    model_config = ConfigDict(extra="forbid")
    password: str = Field(min_length=1, max_length=128)


class PersonalRecoveryStatus(ApiResponse):
    count: int
    expires_at: IsoDateTime | None


class PersonalRecoveryIssue(PersonalRecoveryStatus):
    codes: list[str]
