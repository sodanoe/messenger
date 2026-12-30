"""Reusable, secret-safe request type only for newly set passwords."""
from typing import Annotated

from pydantic import AfterValidator, Field, StrictStr
from pydantic_core import PydanticCustomError

from app.core.password_policy import (
    MAX_PASSWORD_UTF8_BYTES, MIN_NEW_PASSWORD_SCALARS, NEW_PASSWORD_POLICY_MESSAGE,
    NewPasswordPolicyError, validate_new_password,
)


def _new_password(value: str) -> str:
    try:
        return validate_new_password(value)
    except NewPasswordPolicyError:
        # Static message only, and the existing API errors omit raw input.
        raise PydanticCustomError("new_password_policy", NEW_PASSWORD_POLICY_MESSAGE) from None


NewPassword = Annotated[
    StrictStr,
    AfterValidator(_new_password),
    Field(json_schema_extra={
        "minLength": MIN_NEW_PASSWORD_SCALARS, "maxLength": MAX_PASSWORD_UTF8_BYTES,
        "description": "At least 12 Unicode scalars and at most 72 UTF-8 bytes; no normalization.",
    }),
]
