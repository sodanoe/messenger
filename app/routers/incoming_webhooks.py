"""Incoming event delivery: no chat selector, read API or secrets in URLs."""
from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import limit_message_writes
from app.core.incoming_webhook_auth import IncomingPrincipal, get_incoming_webhook
from app.schemas.webhooks import IncomingEventRequest, IncomingEventResponse
from app.services.incoming_webhook_service import delivery_id
from app.services.message_service import MessageService

router = APIRouter(prefix="/hooks", tags=["webhooks"])


@router.post("/incoming", response_model=IncomingEventResponse, status_code=201)
async def receive_event(body: IncomingEventRequest, hook: IncomingPrincipal = Depends(get_incoming_webhook),
                        db: AsyncSession = Depends(get_db)):
    await limit_message_writes(hook.bot_id)
    result = await MessageService(db).send_message(
        hook.chat_id, hook.bot_id, body.text, client_id=delivery_id(hook.hook_id,body.event_id) if body.event_id is not None else None,
    )
    return {"id":result["id"], "deduplicated":result.get("deduplicated",False)}
