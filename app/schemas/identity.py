"""Validation for new or edited display names, without rewriting legacy names."""
import unicodedata


def normalize_username(value: str) -> str:
    name = value.strip()
    if not 3 <= len(name) <= 64 or any(unicodedata.category(c).startswith("C") for c in name):
        raise ValueError("Invalid username")
    return name
