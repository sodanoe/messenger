"""Explicit, additive rich-v1 human write API; legacy routes are unchanged."""
from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.deps import get_db, get_message_writer
from app.core.rich_route import RichWriteRoute
from app.models.user import User
from app.schemas.chat import SentMessageResponse
from app.schemas.ids import PathId
from app.schemas.mention import GroupMention, MentionResponse
from app.schemas.rich import (
    MARKDOWN_FORMAT, MAX_BLOCKS, MAX_CANONICAL_BYTES, MAX_HREF_CODEPOINTS, MAX_JSON_DEPTH,
    MAX_LANGUAGE_ASCII, MAX_LINK_RUNS, MAX_LIST_ITEMS, MAX_MARKS, MAX_MENTION_OCCURRENCES, MAX_PLAIN_CODEPOINTS,
    MAX_RAW_HTTP_BYTES, MAX_RUNS, MAX_TITLE_CODEPOINTS, RICH_FORMAT, RichDirectSendRequest,
    RichEditRequest, RichMessageFields, RichSendRequest,
)
from app.services.direct_message_service import DirectMessageService
from app.services.message_service import MessageService

router = APIRouter(tags=["rich-v1"], route_class=RichWriteRoute)


class RichEditedResponse(RichMessageFields):
    content: str
    change_version: int
    mentions: list[MentionResponse]
    group_mention: GroupMention | None


def require_rich_write_enabled():
    if not settings.RICH_V1_WRITE_ENABLED:
        raise HTTPException(409, "Rich message writes are disabled")


@router.get("/capabilities")
async def capabilities(response: Response):
    response.headers["Cache-Control"] = "no-store"
    return {
        "message_content_formats": [MARKDOWN_FORMAT, RICH_FORMAT],
        "rich_v1_write_enabled": settings.RICH_V1_WRITE_ENABLED,
        "rich_v1_limits": {
            "plain_codepoints": MAX_PLAIN_CODEPOINTS, "canonical_utf8_bytes": MAX_CANONICAL_BYTES,
            "raw_http_bytes": MAX_RAW_HTTP_BYTES, "blocks": MAX_BLOCKS,
            "list_items_total": MAX_LIST_ITEMS, "runs_total": MAX_RUNS, "marks_per_run": MAX_MARKS,
            "link_runs_raw": MAX_LINK_RUNS, "href_codepoints": MAX_HREF_CODEPOINTS,
            "title_codepoints": MAX_TITLE_CODEPOINTS, "language_ascii": MAX_LANGUAGE_ASCII,
            "json_depth": MAX_JSON_DEPTH, "mention_occurrences": MAX_MENTION_OCCURRENCES,
        },
    }


# Register the static direct route before the parameterized chat route.
@router.post("/chats/direct/messages/rich", status_code=status.HTTP_201_CREATED,
             response_model=SentMessageResponse, response_model_exclude_unset=True)
async def send_direct_rich(
    body: RichDirectSendRequest,
    current_user: User = Depends(get_message_writer),
    db: AsyncSession = Depends(get_db),
):
    require_rich_write_enabled()
    return await DirectMessageService(db).send(
        current_user.id, body.user_id, "", body.media_id, body.client_id, rich=body.rich_content,
        **({"media_ids": body.media_ids} if body.media_ids is not None else {}),
    )


@router.post("/chats/{chat_id}/messages/rich", status_code=status.HTTP_201_CREATED,
             response_model=SentMessageResponse, response_model_exclude_unset=True)
async def send_rich(
    chat_id: PathId,
    body: RichSendRequest,
    current_user: User = Depends(get_message_writer),
    db: AsyncSession = Depends(get_db),
):
    require_rich_write_enabled()
    return await MessageService(db).send_message(
        chat_id, current_user.id, "", body.media_id, body.reply_to_id, body.client_id,
        body.thread_root_id, rich=body.rich_content,
        **({"media_ids": body.media_ids} if body.media_ids is not None else {}),
    )


@router.put("/chats/{chat_id}/messages/{message_id}/rich", response_model=RichEditedResponse,
            response_model_exclude_unset=True)
async def edit_rich(
    chat_id: PathId,
    message_id: PathId,
    body: RichEditRequest,
    current_user: User = Depends(get_message_writer),
    db: AsyncSession = Depends(get_db),
):
    require_rich_write_enabled()
    return await MessageService(db).edit_message(
        chat_id, current_user.id, message_id, "", rich=body.rich_content,
        expected_content_revision=body.expected_content_revision,
    )
