"""Rich I/O for callers that already authorized access to a message row."""
import logging

from app.crypto.rich import (
    DecodedRichContent, RichIntegrityError, async_decrypt_rich_document, async_encrypt_rich_document,
    rich_content_revision,
)
from app.crypto.service import async_decrypt_safe
from app.schemas.rich import RICH_FORMAT, RichDocument
from app.services.rich_content import resolved_rich_mentions

logger = logging.getLogger(__name__)
UNAVAILABLE = "[Сообщение недоступно]"


async def read_rich_message(message) -> DecodedRichContent:
    return await async_decrypt_rich_document(
        message.id, message.chat_id, message.sender_id,
        message.content_encrypted, message.rich_content_encrypted,
    )


def rich_fields(document: RichDocument, revision: str, mentions: list[dict], group: str | None, *, group_chat: bool) -> dict:
    return {
        "content_format": RICH_FORMAT, "rich_content": document.model_dump(mode="json", exclude_none=True),
        "content_revision": revision,
        "rich_mentions": resolved_rich_mentions(document, mentions, group, group_chat=group_chat),
    }


async def render_message_content(message, mentions: list[dict], *, group_chat: bool, include_rich: bool = True) -> dict:
    if message.content_format != RICH_FORMAT or not include_rich:
        return {"content": await async_decrypt_safe(message.content_encrypted)}
    try:
        decoded = await read_rich_message(message)
    except RichIntegrityError:
        logger.error("Rich message integrity check failed")
        return {"content": UNAVAILABLE, "content_format": RICH_FORMAT}
    return {
        "content": decoded.projection,
        **rich_fields(decoded.document, decoded.revision, mentions, message.group_mention, group_chat=group_chat),
    }


async def write_rich_message(message, projection_encrypted: str, document: RichDocument) -> str:
    """Assign both fields in one flush; never commit or publish independently."""
    ciphertext = await async_encrypt_rich_document(
        message.id, message.chat_id, message.sender_id, projection_encrypted, document,
    )
    message.content_encrypted = projection_encrypted
    message.rich_content_encrypted = ciphertext
    message.content_format = RICH_FORMAT
    return rich_content_revision(message.id, message.chat_id, message.sender_id, projection_encrypted, ciphertext)
