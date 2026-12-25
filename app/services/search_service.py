"""Search encrypted history in bounded batches, without building a plaintext index."""

import asyncio
import logging

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.crypto.service import async_decrypt_text
from app.core.media_types import FILE_EXTENSION
from app.repositories.chat.member_repo import MemberRepo
from app.repositories.chat.search_repo import SearchRepo
from app.schemas.search import MessageSearchRequest

logger = logging.getLogger(__name__)
SCAN_BUDGET = 250
DECRYPT_BATCH = 32
CONTEXT = 90


def match_excerpt(content: str, folded_query: str) -> str | None:
    """Find Unicode caseless substring and return bounded original-text context."""
    folded = content.casefold()
    position = folded.find(folded_query)
    if position < 0:
        return None
    end_position = position + len(folded_query)
    if len(folded) == len(content):
        start, end = position, end_position
    else:
        # Unicode casefold can expand a single character (ß -> ss).
        start = 0
        end = len(content)
        offset = 0
        for index, character in enumerate(content):
            next_offset = offset + len(character.casefold())
            if offset <= position < next_offset:
                start = index
            if next_offset >= end_position:
                end = index + 1
                break
            offset = next_offset
    left, right = max(0, start - CONTEXT), min(len(content), end + CONTEXT)
    return ("…" if left else "") + content[left:right] + ("…" if right < len(content) else "")


async def decode(ciphertext: str) -> str | None:
    try:
        return await async_decrypt_text(ciphertext)
    except Exception as error:
        # Do not log either the search query or message contents. A corrupt
        # record cannot match the query and doesn't block the rest of history.
        logger.warning("Search skipped unreadable message (%s)", type(error).__name__)
        return None


class SearchService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.repo = SearchRepo(db)
        self.members = MemberRepo(db)

    async def search(self, user_id: int, body: MessageSearchRequest) -> dict:
        q = body.q.strip().casefold()
        if body.chat_id is not None and not await self.members.get_single_member(body.chat_id, user_id):
            raise HTTPException(403, "Not a member")
        budget = SCAN_BUDGET if q else min(SCAN_BUDGET, body.limit)
        rows = await self.repo.candidates(
            user_id, body.chat_id, body.cursor, budget + 1,
            sender=body.sender, since=body.since, until=body.until, attachment=body.attachment,
        )
        # Loaded rows contain scalar ciphertext and authorized metadata only. Release the DB transaction
        # during CPU work, then recheck the selected IDs before disclosure.
        await self.db.rollback()
        results = []
        scanned = 0
        window = rows[:budget]
        for start in range(0, len(window), DECRYPT_BATCH):
            batch = window[start:start + DECRYPT_BATCH]
            texts = await asyncio.gather(*(decode(row.content_encrypted) for row in batch))
            for row, content in zip(batch, texts):
                scanned += 1
                kind = ("file" if row.media_path.endswith(FILE_EXTENSION) else "image") if row.media_path else None
                file_name = row.media_name if kind == "file" else None
                if q:
                    excerpt = match_excerpt(content, q) if content is not None else None
                    if excerpt is None and file_name:
                        excerpt = match_excerpt(file_name, q)
                    if excerpt is None:
                        continue
                else:
                    # Filter-only views don't need to decrypt more than one page.
                    preview = content or file_name or ""
                    excerpt = preview[:2 * CONTEXT] + ("…" if len(preview) > 2 * CONTEXT else "")
                results.append({
                    "message_id": row.id, "chat_id": row.chat_id, "chat_name": row.chat_name,
                    "sender_id": row.sender_id, "sender_username": row.sender_username,
                    "excerpt": excerpt, "created_at": row.created_at, "thread_root_id": row.thread_root_id,
                    "attachment_kind": kind, "file_name": file_name,
                })
                if len(results) >= body.limit:
                    break
            if len(results) >= body.limit:
                break
        allowed = await self.repo.still_visible(user_id, [item["message_id"] for item in results])
        return {
            "results": [item for item in results if item["message_id"] in allowed],
            "next_cursor": rows[scanned - 1].id if 0 < scanned < len(rows) else None,
            "scanned": scanned,
        }
