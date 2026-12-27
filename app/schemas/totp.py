"""Public password-verified challenge and second-factor exchange contracts."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictStr

from app.schemas.common import ApiResponse


class TotpChallenge(ApiResponse):
    mfa_required: Literal[True] = True
    login_ticket: str = Field(repr=False)
    expires_in: int


class TotpLoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    login_ticket: StrictStr = Field(min_length=1, max_length=128, repr=False)
    method: Literal["totp", "backup"]
    code: StrictStr = Field(min_length=1, max_length=128, repr=False)


class TotpCancelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    login_ticket: StrictStr = Field(min_length=1, max_length=128, repr=False)


class TotpStepUp(BaseModel):
    model_config = ConfigDict(extra="forbid")
    password: StrictStr = Field(min_length=1, max_length=128, repr=False)
    method: Literal["totp", "backup"] | None = None
    code: StrictStr | None = Field(default=None, max_length=128, repr=False)


class TotpPrepare(TotpStepUp):
    purpose: Literal["enable", "replace", "rotate"]


class TotpSetup(ApiResponse):
    setup_ticket: str = Field(repr=False)
    purpose: Literal["enable", "replace", "rotate", "recovery"]
    expires_in: int
    seed: str | None = Field(repr=False)
    backup_codes: list[str] = Field(repr=False)


class TotpRecoveryChallenge(TotpSetup):
    purpose: Literal["recovery"] = "recovery"
    recovery_required: Literal[True] = True


class TotpSetupCancel(BaseModel):
    model_config = ConfigDict(extra="forbid")
    setup_ticket: StrictStr = Field(min_length=1, max_length=128, repr=False)


class TotpConfirm(BaseModel):
    model_config = ConfigDict(extra="forbid")
    setup_ticket: StrictStr = Field(min_length=1, max_length=128, repr=False)
    acknowledged: Literal[True]
    code: StrictStr | None = Field(default=None, max_length=128, repr=False)


class TotpRecoveryConfirm(TotpConfirm):
    action: Literal["replace", "disable"]


class TotpStatus(ApiResponse):
    enabled: bool
    enrollment_available: bool
    backup_count: int
    last_backup_recovery_only: bool
    last_action: str | None
    last_changed_at: str | None
