"""Encrypted full-history search, bounded work and current member ACL."""
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from app.schemas.search import MessageSearchRequest
from app.services.search_service import SearchService, match_excerpt


class SearchUnit(unittest.IsolatedAsyncioTestCase):
    def test_unicode_casefold_and_excerpt(self):
        self.assertIn("Straße", match_excerpt("A Straße!", "strasse"))
        self.assertEqual(match_excerpt("Ж" * 100 + "Straße" + "Я" * 100, "strasse"),
                         "…" + "Ж" * 90 + "Straße" + "Я" * 90 + "…")
        self.assertIsNone(match_excerpt("Nothing", "other"))

    async def test_empty_page_cursor_and_recheck(self):
        db = AsyncMock()
        svc = SearchService(db)
        svc.repo = AsyncMock()
        rows = [SimpleNamespace(id=i, chat_id=1, chat_name="A", sender_id=2,
                                sender_username="peer", content_encrypted=str(i),
                                created_at=datetime.now(timezone.utc), thread_root_id=None, media_path=None, media_name=None)
                for i in range(10, 0, -1)]
        with patch("app.services.search_service.SCAN_BUDGET", 4), patch("app.services.search_service.decode", new=AsyncMock(side_effect=lambda s: s)):
            svc.repo.candidates.return_value = rows[:5]
            svc.repo.still_visible.return_value = set()
            result = await svc.search(2, MessageSearchRequest(q="missing"))
            self.assertEqual(result, {"results": [], "next_cursor": 7, "scanned": 4})
            svc.repo.candidates.assert_awaited_once_with(2, None, None, 5, sender=None, since=None, until=None, attachment=None)
            db.rollback.assert_awaited_once()
            result = await svc.search(2, MessageSearchRequest(q="10", limit=1))
            self.assertEqual(result, {"results": [], "next_cursor": 10, "scanned": 1})
            svc.repo.still_visible.assert_awaited_with(2, [10])
