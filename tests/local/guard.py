"""Hard guards against accidental local-QA requests to normal or live services."""
from pathlib import Path
import tempfile
from urllib.parse import urlparse


def require_local_qa(env) -> None:
    if env.get("MESSENGER_LOCAL_QA") != "1":
        raise RuntimeError("Run opt-in checks through python -m tests.local.runner")
    references = {
        "BASE_URL": ("http", {80, 443, 8000, 8001}),
        "SECOND_BASE_URL": ("http", {80, 443, 8000, 8001}),
        "REDIS_URL": ("redis", {6379}),
        "DATABASE_URL": ("postgresql+asyncpg", {5432}),
    }
    ports = set()
    for name, (scheme, reserved) in references.items():
        try:
            url = urlparse(env.get(name, ""))
            port = url.port
        except ValueError as exc:
            raise RuntimeError(f"Invalid disposable {name}") from exc
        if url.scheme != scheme or url.hostname != "127.0.0.1" or not port or port < 1024 or port in reserved:
            raise RuntimeError(f"Refusing non-disposable {name}")
        if port in ports:
            raise RuntimeError("Disposable services must have distinct ports")
        ports.add(port)
    if env.get("BASE_URL", "").split("/")[-2:] != ["api", "v1"]:
        raise RuntimeError("Local QA must use the versioned API")
    root_value = env.get("MESSENGER_LOCAL_QA_ROOT", "")
    if not root_value:
        raise RuntimeError("Disposable QA directory missing")
    root = Path(root_value).resolve()
    temp = Path(tempfile.gettempdir()).resolve()
    if not root.is_relative_to(temp) or not root.name.startswith("messenger-local-qa-"):
        raise RuntimeError("Refusing non-temporary QA directory")
    marker = root / ".qa-marker"
    token = env.get("MESSENGER_LOCAL_QA_NONCE", "")
    if not token or len(token) != 64 or not marker.is_file() or marker.read_text() != token:
        raise RuntimeError("Disposable QA marker mismatch")
    media = Path(env.get("MEDIA_DIR", "")).resolve()
    if media != root / "media" or not media.is_dir():
        raise RuntimeError("Refusing non-disposable media directory")
    if env.get("OUTGOING_WEBHOOK_ALLOWED_HOSTS"):
        raise RuntimeError("External webhooks must be disabled")
