"""Encrypted full-history search, bounded work and current member ACL."""
import unittest
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from app.schemas.search import MessageSearchRequest
from app.services.search_service import SearchService, match_excerpt
from tests.test_channels import create
from tests.test_review_regressions import auth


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
                                created_at=datetime.now(timezone.utc), thread_root_id=None)
                for i in range(10, 0, -1)]
        with patch("app.services.search_service.SCAN_BUDGET", 4), patch("app.services.search_service.decode", new=AsyncMock(side_effect=lambda s: s)):
            svc.repo.candidates.return_value = rows[:5]
            svc.repo.still_visible.return_value = set()
            result = await svc.search(2, MessageSearchRequest(q="missing"))
            self.assertEqual(result, {"results": [], "next_cursor": 7, "scanned": 4})
            svc.repo.candidates.assert_awaited_once_with(2, None, None, 5)
            db.rollback.assert_awaited_once()
            result = await svc.search(2, MessageSearchRequest(q="10", limit=1))
            self.assertEqual(result, {"results": [], "next_cursor": 10, "scanned": 1})
            svc.repo.still_visible.assert_awaited_with(2, [10])


def test_search_member_acl_deleted_thread_and_cursor(client, make_user):
    owner, peer, outsider = make_user(), make_user(), make_user()
    a, b, c = map(auth, (owner, peer, outsider))
    slug = "search-" + uuid.uuid4().hex[:12]
    public = create(client, a, slug)["id"]
    private = create(client, a, slug + "-private", "private")["id"]
    word = "Straße" + uuid.uuid4().hex[:8]
    q = word.casefold()

    def post(cid, content, **extra):
        return client.post(f"/chats/{cid}/messages", headers=a, json={"content": content, **extra}).raise_for_status().json()["id"]

    def search(headers, **extra):
        return client.post("/search/messages", headers=headers, json={"q": q, **extra})

    try:
        root = post(public, word + " root")
        reply = post(public, word + " reply", thread_root_id=root)
        deleted = post(public, word + " deleted")
        secret = post(private, word + " private")
        client.delete(f"/chats/{public}/messages/{deleted}", headers=a).raise_for_status()
        assert search(b, chat_id=public).status_code == 403
        assert search(c, chat_id=private).status_code == 403
        assert search(c).raise_for_status().json()["results"] == []
        assert client.get(f"/chats/{public}/mentionable", headers=b, params={"q": owner["username"]}).status_code == 403
        client.post(f"/channels/{public}/join", headers=b).raise_for_status()
        first = search(b, limit=1).raise_for_status().json()
        assert first["results"][0]["message_id"] == reply
        assert first["results"][0]["thread_root_id"] == root
        second = search(b, cursor=first["next_cursor"]).raise_for_status().json()
        assert [x["message_id"] for x in second["results"]] == [root]
        all_results = search(a).raise_for_status().json()["results"]
        assert {x["message_id"] for x in all_results} == {root, reply, secret}
        assert [x["message_id"] for x in search(a, chat_id=private).raise_for_status().json()["results"]] == [secret]
        client.delete(f"/channels/{public}/membership", headers=b).raise_for_status()
        assert search(b).raise_for_status().json()["results"] == []
        assert search(a, q="   ").status_code == 422
        assert search(a, cursor=0).status_code == 422
        assert search(a, limit=101).status_code == 422
        assert client.post("/search/messages", json={"q": q}).status_code == 401
    finally:
        for cid in (public,private):
            client.delete(f"/chats/{cid}", headers=a).raise_for_status()
