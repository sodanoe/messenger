"""Actual disposable PostgreSQL guard, encrypted storage and corruption proofs."""
import asyncio
import os
from uuid import uuid4

import asyncpg
import pytest

from tests.local.guard import require_local_qa

AUTHORITY = "https://hidden-rich-only.invalid/secret-title"


@pytest.fixture
def rich_row(local_client, local_users):
    owner, peer = local_users["owner"], local_users["member"]
    group = local_client.post("/chats/group", headers=owner["headers"], json={
        "name": "rich storage proof", "member_ids": [peer["id"]],
    }).raise_for_status().json()
    path = f"/chats/{group['id']}"
    doc = {"blocks": [{"type": "paragraph", "runs": [
        {"text": "literal", "marks": [{"type": "bold"}]},
        {"text": " visible", "marks": [{"type": "link", "href": AUTHORITY}]},
    ]}]}
    sent = local_client.post(path + "/messages/rich", headers=owner["headers"], json={
        "client_id": str(uuid4()), "content_format": "rich-v1", "rich_content": doc,
    }).raise_for_status().json()
    try:
        yield path, owner, peer, sent, doc
    finally:
        local_client.delete(path, headers=owner["headers"]).raise_for_status()


def test_db_pair_trigger_ciphertext_cas_and_corrupt_read(local_client, rich_row):
    require_local_qa(os.environ)
    path, owner, peer, sent, doc = rich_row
    mid = sent["id"]

    async def db_proof():
        from app.crypto.service import encrypt_text
        from app.crypto.rich import decrypt_rich_document

        dsn = os.environ["DATABASE_URL"].replace("postgresql+asyncpg://", "postgresql://")
        db = await asyncpg.connect(dsn)
        original = None
        try:
            original = await db.fetchrow(
                "SELECT id,chat_id,sender_id,content_encrypted,rich_content_encrypted,content_format FROM chat_messages WHERE id=$1", mid,
            )
            assert original["content_format"] == "rich-v1"
            assert "literal" not in original["content_encrypted"] and AUTHORITY not in original["rich_content_encrypted"]
            assert original["rich_content_encrypted"].startswith("rv1:")
            decoded = decrypt_rich_document(*(original[key] for key in ("id", "chat_id", "sender_id", "content_encrypted", "rich_content_encrypted")))
            assert decoded.document.model_dump(mode="json", exclude_none=True) == doc
            assert decoded.projection == sent["content"] and decoded.revision == sent["content_revision"]
            for sql in (
                "UPDATE chat_messages SET content_encrypted='changed' WHERE id=$1",
                "UPDATE chat_messages SET rich_content_encrypted='rv1:'||repeat('A',44) WHERE id=$1",
                "UPDATE chat_messages SET content_format='markdown-v1',rich_content_encrypted=NULL WHERE id=$1",
                "UPDATE chat_messages SET sender_id=sender_id+1 WHERE id=$1",
            ):
                with pytest.raises(asyncpg.CheckViolationError):
                    await db.execute(sql, mid)
            # Other updates and soft deletion are not blocked by the trigger.
            tx = db.transaction()
            await tx.start()
            await db.execute("UPDATE chat_messages SET is_deleted=true WHERE id=$1", mid)
            await tx.rollback()
            # Simulate authenticated storage mismatch (both ciphertexts rotated
            # to syntactically valid but unrelated values). Restore in finally.
            bad_projection = encrypt_text("corrupt projection sentinel")
            bad_doc = original["rich_content_encrypted"][:-8] + "A" * 8
            await db.execute("UPDATE chat_messages SET content_encrypted=$1,rich_content_encrypted=$2 WHERE id=$3",
                             bad_projection, bad_doc, mid)
            result = local_client.get(path + "/messages", headers=peer["headers"], params={"mark_read": False}).raise_for_status().json()["messages"][0]
            assert result["content_format"] == "rich-v1" and result["content"] == "[Сообщение недоступно]"
            assert "rich_content" not in result and "content_revision" not in result
            denied = local_client.put(path + f"/messages/{mid}/rich", headers=owner["headers"], json={
                "content_format": "rich-v1", "rich_content": doc, "expected_content_revision": sent["content_revision"],
            })
            assert denied.status_code == 409
            ready = local_client.get("/health/ready")
            # Health belongs to the root, not /api/v1.
            import httpx
            with httpx.Client(base_url=str(local_client.base_url).rstrip("/").removesuffix("/api/v1"), timeout=5) as root:
                assert root.get("/health/ready").status_code == 503
            assert ready.status_code == 404
        finally:
            if original is not None:
                await db.execute("UPDATE chat_messages SET content_encrypted=$1,rich_content_encrypted=$2 WHERE id=$3",
                                 original["content_encrypted"], original["rich_content_encrypted"], mid)
            await db.close()

    asyncio.run(db_proof())
    result = local_client.get(path + "/messages", headers=peer["headers"], params={"mark_read": False}).raise_for_status().json()["messages"][0]
    assert result["rich_content"] == doc and result["content_revision"] == sent["content_revision"]
