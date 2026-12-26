import os

import pytest


@pytest.fixture
def cleaner(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://localhost/unused")
    monkeypatch.setenv("JWT_SECRET", "unused")
    monkeypatch.setenv("CRYPTO_KEY", "0" * 64)
    from app.scripts import orphan_media

    return orphan_media


def test_audit_quarantine_recovery_and_purge(tmp_path, cleaner):
    media = tmp_path / "uploads"
    day = cleaner.DAY
    now = 1800000000

    def create(path, age=2 * day):
        file = media / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(b"test")
        os.utime(file, (now - age, now - age))
        return file

    keep = create("2026/01/01/" + "0" * 32 + ".jpg")
    blob = create("blobs/2026/01/01/" + "9" * 32 + ".bin")
    recent = create("2026/01/01/" + "1" * 32 + ".jpg", 60)
    old = create("2026/01/01/" + "2" * 32 + ".jpg")
    avatar = create("avatars/users/" + "3" * 32 + ".gif")
    emoji = create("emojis/fox_abcde123.png")
    unknown = create("avatars/chats/other.jpg")
    external = tmp_path / "outside"
    external.write_bytes(b"safety")
    symlink = media / ("avatars/users/" + "7" * 32 + ".jpg")
    symlink.symlink_to(external)
    known = {keep.name, avatar.name, emoji.name, blob.name}

    def audit(action="report", age=0):
        return cleaner.audit(media, known, action, now + age)

    assert audit() == [("quarantine", old.relative_to(media).as_posix(), 4)]
    assert old.exists()
    assert len(audit("quarantine")) == 1
    assert not old.exists()
    assert not audit("purge", day)
    known.add(old.name)
    assert not audit("purge", 8 * day)
    assert len(audit("restore")) == 1
    assert old.read_bytes() == b"test"
    known.remove(old.name)
    audit("quarantine")
    assert len(audit("purge", 8 * day)) == 1
    assert not audit("purge", 9 * day)
    assert all(
        f.exists() for f in [keep, avatar, emoji, unknown, recent, symlink, external, blob]
    )


def test_trash_symlink_fails_closed(cleaner, tmp_path):
    media = tmp_path / "uploads"
    file = media / "emojis/foo_12345678.gif"
    file.parent.mkdir(parents=True)
    file.touch()
    os.utime(file, (1, 1))
    (media / cleaner.TRASH).symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(RuntimeError):
        cleaner.audit(media, set(), "quarantine")
    assert file.exists()
