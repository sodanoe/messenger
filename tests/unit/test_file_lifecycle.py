"""No database access. All file operations use temporary directories."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest


@pytest.mark.parametrize("kind", ["media", "user", "group", "emoji"])
def test_failed_db_commit_keeps_image(monkeypatch, tmp_path, kind):
    # The services import configuration at module load time.
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://localhost/unused")
    monkeypatch.setenv("JWT_SECRET", "unused")
    monkeypatch.setenv("CRYPTO_KEY", "0" * 64)
    from app.core.config import settings
    from app.services.avatar_service import AvatarService
    from app.services.emoji_service import EmojiService
    from app.services.media_service import MediaService

    monkeypatch.setattr(settings, "MEDIA_DIR", str(tmp_path))
    img = tmp_path / "test.jpg"
    img.write_bytes(b"local test")
    row = SimpleNamespace(
        id=1,
        user_id=2,
        chat_id=3,
        path="/media/test.jpg",
        file_location=str(img),
        size=10,
    )
    db = AsyncMock()
    db.commit.side_effect = RuntimeError("transaction aborted")
    db.scalar.return_value = True
    db.execute.return_value = Mock()
    if kind == "media":
        service = MediaService(db)
        service.repo = AsyncMock()
        service.repo.prune_expired.return_value = [row.path]
        service.repo.get_total_size.return_value = 0
        action = service.cleanup_old_files()
    elif kind == "emoji":
        service = EmojiService(db)
        service.repo = AsyncMock()
        service.repo.get_by_id.return_value = row
        action = service.delete(1, 2, True)
    else:
        service = AvatarService(db)
        repo = service.user_repo if kind == "user" else service.chat_repo
        repo.get_by_id = AsyncMock(return_value=row)
        action = (
            service.delete_user_avatar(1, 2)
            if kind == "user"
            else service.delete_chat_avatar(1, 3)
        )
    with pytest.raises(RuntimeError, match="transaction aborted"):
        asyncio.run(action)
    assert img.read_bytes() == b"local test"


def test_cleanup_stays_in_media_directory(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://localhost/unused")
    monkeypatch.setenv("JWT_SECRET", "unused")
    monkeypatch.setenv("CRYPTO_KEY", "0" * 64)
    from app.core.config import settings
    from app.services.file_cleanup import remove_files

    root = tmp_path / "uploads"
    root.mkdir()
    monkeypatch.setattr(settings, "MEDIA_DIR", str(root))
    inside = root / "item.jpg"
    outside = tmp_path / "other.jpg"
    inside.touch()
    outside.touch()
    asyncio.run(
        remove_files(["/media/item.jpg", "/media/../other.jpg", outside, inside])
    )
    assert outside.is_file() and not inside.exists()
