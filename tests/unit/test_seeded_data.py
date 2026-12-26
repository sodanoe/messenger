"""Seeded invariants complement fixed regressions; reproduce with --qa-seed."""
from datetime import datetime, timedelta, timezone
import unicodedata
from uuid import UUID

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.core.config import settings
from app.repositories.chat.mention_repo import mention_names, mention_token
from app.schemas.search import MessageSearchRequest
from app.services.attachment import attachment_name, check_file_content
from app.services.media_policy import effective_limit
from app.services.session_store import valid_sid


def test_generated_attachment_names_and_utf8(qa_rng):
    alphabet = "abcXYZ012_-абв漢字é e\u0301🦊"
    for length in (1, 2, 250, 251, 252, 253, 256, 257, 1024, *[qa_rng.randint(3, 500) for _ in range(80)]):
        stem = "x" + "".join(qa_rng.choices(alphabet, k=length)) + "x"
        suffix = qa_rng.choice((".txt", ".pdf", ".docx", ".MP4"))
        raw = qa_rng.choice(("folder/", "C:\\path\\", "../", "")) + stem + "\u202e" + suffix
        result = attachment_name(raw)
        assert 1 <= len(result) <= 256
        assert "/" not in result and "\\" not in result
        assert result.lower().endswith(suffix.lower())
        assert not any(unicodedata.category(char).startswith("C") for char in result)
        assert unicodedata.is_normalized("NFC", result)
        data = stem.encode()
        assert check_file_content(data, ".txt")
        assert not check_file_content(data + b"\x00", ".txt")
        assert not check_file_content(data + b"\xff", ".txt")


def test_generated_mentions_and_ignored_context(qa_rng):
    alphabet = "abcd123_Жя漢字"
    for _ in range(100):
        name = "u" + "".join(qa_rng.choices(alphabet, k=qa_rng.randint(1, 20)))
        if qa_rng.choice((False, True)):
            name += " " + qa_rng.choice(("Иван", "Müller", "漢字"))
        token = mention_token(name)
        assert token is not None
        text = f"hello {token}! {token} `@notified` https://example.test/@hidden x@email.example"
        assert mention_names(text) == {name}


def test_generated_upload_limits_and_session_ids(qa_rng, monkeypatch):
    for _ in range(100):
        hard = qa_rng.randint(1, 1000)
        requested = qa_rng.choice((1, hard, hard + 1, qa_rng.randint(1, 10**9 - 1)))
        monkeypatch.setattr(settings, "MEDIA_MAX_UPLOAD_MB", hard)
        assert effective_limit(str(requested)) == min(hard, requested)
        with pytest.raises(HTTPException) as error:
            effective_limit(qa_rng.choice(("-1", "0", "１２", "1.5", "1e2", " ")))
        assert error.value.status_code == 503
        sid = str(UUID(int=qa_rng.getrandbits(128), version=4))
        assert valid_sid(sid)
        assert not valid_sid("{" + sid + "}")
        assert not valid_sid(sid.replace("-", ""))

def test_generated_search_date_ranges(qa_rng):
    for _ in range(100):
        offset = timezone(timedelta(minutes=15 * qa_rng.randint(-48, 56)))
        start = datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(days=qa_rng.randint(-3650, 3650))
        end = start + timedelta(seconds=qa_rng.randint(1, 86400))
        request = MessageSearchRequest(q="", since=start.astimezone(offset), until=end)
        assert request.since == start and request.until == end
        for lower, upper in ((end, start), (start, start), (start.replace(tzinfo=None), end)):
            with pytest.raises(ValidationError):
                MessageSearchRequest(q="", since=lower, until=upper)
