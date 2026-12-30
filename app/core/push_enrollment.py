"""Static Web Push enrollment validation. No DNS, sockets, or provider traffic."""
import base64
import re
from urllib.parse import urlsplit

from cryptography.hazmat.primitives.asymmetric import ec

# Exact provider hosts, never arbitrary administrator/user-defined destinations.
PROVIDER_HOSTS = frozenset({"fcm.googleapis.com", "updates.push.services.mozilla.com", "web.push.apple.com"})
_BASE64URL = re.compile(r"[A-Za-z0-9_-]+")


def decode_key(value: str, length: int) -> bytes:
    if not isinstance(value, str) or not _BASE64URL.fullmatch(value) or len(value) > 100:
        raise ValueError("Invalid push key")
    try:
        raw = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    except ValueError:
        raise ValueError("Invalid push key") from None
    if len(raw) != length or base64.urlsafe_b64encode(raw).decode().rstrip("=") != value:
        raise ValueError("Invalid push key")
    return raw


def validate_public_key(value: str) -> str:
    raw = decode_key(value, 65)
    if raw[0] != 4:
        raise ValueError("Invalid push P-256 key")
    try:
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), raw)
    except ValueError:
        raise ValueError("Invalid push P-256 key") from None
    return value


def allowed_providers(raw: str) -> frozenset[str]:
    hosts = frozenset(host.strip() for host in raw.split(",") if host.strip())
    if not hosts <= PROVIDER_HOSTS:
        raise ValueError("Unknown Web Push provider hostname")
    return hosts


def validate_endpoint(endpoint: str, hosts: frozenset[str]) -> str:
    if not endpoint.isascii() or not 1 <= len(endpoint) <= 2048 or any(ord(char) <= 32 or ord(char) == 127 for char in endpoint) or "\\" in endpoint:
        raise ValueError("Invalid push endpoint")
    try:
        url = urlsplit(endpoint)
        port = url.port
    except ValueError:
        raise ValueError("Invalid push endpoint") from None
    if (url.scheme != "https" or url.netloc not in hosts or port is not None
            or url.username is not None or url.password is not None or url.query or url.fragment
            or "?" in endpoint or "#" in endpoint or not url.path.startswith("/") or url.path.startswith("//")
            or url.path == "/" or re.search(r"%0[ad]", url.path, re.I)):
        raise ValueError("Invalid push provider endpoint")
    return endpoint
