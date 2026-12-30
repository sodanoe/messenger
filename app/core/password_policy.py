"""One policy for newly selected human passwords; existing hashes are untouched."""

MIN_NEW_PASSWORD_SCALARS = 12
MAX_PASSWORD_UTF8_BYTES = 72
NEW_PASSWORD_POLICY_MESSAGE = "Пароль: минимум 12 символов Unicode, максимум 72 байта UTF-8"


class NewPasswordPolicyError(ValueError):
    """Fixed advisory text without any password material."""


def validate_new_password(value: str) -> str:
    """Validate exact Unicode scalar text without normalization or trimming."""
    if not isinstance(value, str) or not MIN_NEW_PASSWORD_SCALARS <= len(value) <= MAX_PASSWORD_UTF8_BYTES:
        raise NewPasswordPolicyError(NEW_PASSWORD_POLICY_MESSAGE)
    try:
        # Strict UTF-8 encodes Unicode scalars and rejects isolated surrogates.
        encoded = value.encode("utf-8", errors="strict")
    except UnicodeError:
        raise NewPasswordPolicyError(NEW_PASSWORD_POLICY_MESSAGE) from None
    if len(encoded) > MAX_PASSWORD_UTF8_BYTES:
        raise NewPasswordPolicyError(NEW_PASSWORD_POLICY_MESSAGE)
    return value
