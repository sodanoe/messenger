"""Safe defaults allow offline tests without reading the developer's local .env."""
import os
from tempfile import TemporaryDirectory

_media = TemporaryDirectory(prefix="messenger-unit-")
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://127.0.0.1:1/unused")
os.environ.setdefault("REDIS_URL", "redis://127.0.0.1:1")
os.environ.setdefault("JWT_SECRET", "offline-unit-test-only")
os.environ.setdefault("CRYPTO_KEY", "11" * 32)
os.environ.setdefault("MEDIA_DIR", _media.name)
