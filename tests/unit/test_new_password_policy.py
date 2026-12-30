"""New password policy uses Unicode scalars and exact bcrypt-compatible bytes."""
import pytest
from pydantic import TypeAdapter, ValidationError

from app.core.password_policy import NewPasswordPolicyError, validate_new_password
from app.schemas.password import NewPassword
from app.schemas.password_recovery import PasswordRecoveryRequest

adapter = TypeAdapter(NewPassword)


@pytest.mark.parametrize("value", [
    "a"*12, "a"*72, "😀"*12, "😀"*18, "é"*36, " abcdefghij ", "e\u0301"*6,
])
def test_new_password_exactly_preserved(value):
    assert validate_new_password(value) is value
    assert adapter.validate_python(value) == value


@pytest.mark.parametrize("value", [
    "a"*11, "a"*73, "😀"*11, "😀"*19, "é"*37, "a"*12+"\ud800", None, 123,
])
def test_new_password_limits(value):
    with pytest.raises(NewPasswordPolicyError):
        validate_new_password(value)
    with pytest.raises(ValidationError):
        adapter.validate_python(value)


def test_recovery_request_uses_new_policy():
    fields = {"username": "recipient", "code": "msng_saved_" + "a"*43}
    with pytest.raises(ValidationError):
        PasswordRecoveryRequest(**fields, new_password="short")
    value = " abcdefghij "
    request = PasswordRecoveryRequest(**fields, new_password=value)
    assert request.new_password == value
    assert value not in repr(request)


def test_legacy_short_hash_verification_unchanged():
    # Synthetic local fixture from the old policy, never a user credential.
    import bcrypt
    pytest.importorskip("pyotp")
    from app.services.auth_service import _verify_password, _hash_password
    from fastapi import HTTPException

    fixture = "oldpass"
    hashed = bcrypt.hashpw(fixture.encode(), bcrypt.gensalt(rounds=4)).decode()
    assert _verify_password(fixture, hashed)
    with pytest.raises(HTTPException) as error:
        _hash_password(fixture)
    assert error.value.status_code == 422
