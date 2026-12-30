"""Password recovery request bodies; never echo credentials in validation."""
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field

from app.schemas.common import ApiResponse, IsoDateTime
from app.schemas.password import NewPassword


class PasswordRecoveryIssueRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    admin_password: str = Field(min_length=1, max_length=128)
    mfa_method: Literal["totp", "backup"] | None = None
    mfa_code: str | None = Field(default=None, max_length=128, repr=False)


class PasswordRecoveryIssueResponse(ApiResponse):
    code: str
    expires_in: int


class PasswordRecoveryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=1, max_length=64)
    code: str = Field(min_length=54, max_length=54, pattern=r"^msng_(reset|saved)_[A-Za-z0-9_-]{43}$")
    new_password: NewPassword = Field(repr=False)


class PersonalRecoveryPassword(BaseModel):
    model_config = ConfigDict(extra="forbid")
    password: str = Field(min_length=1, max_length=128)
    mfa_method: Literal["totp", "backup"] | None = None
    mfa_code: str | None = Field(default=None, max_length=128, repr=False)


class PersonalRecoveryStatus(ApiResponse):
    count: int
    expires_at: IsoDateTime | None


class PersonalRecoveryIssue(PersonalRecoveryStatus):
    codes: list[str]
