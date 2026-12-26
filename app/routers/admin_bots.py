"""Admin-only creation, revocation and non-destructive activation of bots."""
from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_admin_user
from app.core.rate_limit import rate_limit
from app.core.redis_client import get_redis
from app.models.user import User
from app.schemas.text import NO_NUL_PATTERN
from app.schemas.admin_users import AccountActivationRequest
from app.schemas.bots import BotCreateRequest, BotListResponse, BotResponse, BotTokenCreatedResponse, BotTokenCreateRequest, BotTokensResponse
from app.schemas.ids import CursorId, PathId
from app.schemas.webhooks import IncomingWebhookChatsResponse, IncomingWebhookCreatedResponse, IncomingWebhookCreateRequest, IncomingWebhooksResponse
from app.services.admin_user_service import AdminUserService
from app.services.bot_service import BotService
from app.services.incoming_webhook_service import IncomingWebhookService
from app.schemas.outgoing_webhooks import OutgoingWebhookCreateRequest, OutgoingWebhookCreatedResponse, OutgoingWebhooksResponse
from app.services.outgoing_webhook_service import OutgoingWebhookService

router = APIRouter(prefix="/admin/bots", tags=["admin"])


@router.get("", response_model=BotListResponse)
async def list_bots(q: str = Query("", max_length=64, pattern=NO_NUL_PATTERN), cursor: CursorId = None,
                    limit: int = Query(50, ge=1, le=100), _=Depends(get_admin_user), db: AsyncSession = Depends(get_db)):
    return await BotService(db).list_bots(q.strip(), cursor, limit)


@router.post("", response_model=BotResponse, status_code=201)
async def create_bot(body: BotCreateRequest, admin: User = Depends(get_admin_user), db: AsyncSession = Depends(get_db)):
    await rate_limit(get_redis(), f"bot:create:{admin.id}", 30)
    return await BotService(db).create(body.username, admin.id)


@router.patch("/{bot_id}/active", response_model=BotResponse)
async def set_active(bot_id: PathId, body: AccountActivationRequest, admin: User = Depends(get_admin_user), db: AsyncSession = Depends(get_db)):
    service = BotService(db)
    bot = await service.require_bot(bot_id)
    await AdminUserService(db).set_active(bot_id, body.active, admin.id)
    return service.render_bot(bot)


@router.get("/{bot_id}/tokens", response_model=BotTokensResponse)
async def list_tokens(bot_id: PathId, cursor: CursorId = None, limit: int = Query(30, ge=1, le=100),
                      _=Depends(get_admin_user), db: AsyncSession = Depends(get_db)):
    return await BotService(db).list_tokens(bot_id, cursor, limit)


@router.post("/{bot_id}/tokens", response_model=BotTokenCreatedResponse, status_code=201)
async def issue_token(bot_id: PathId, body: BotTokenCreateRequest,
                      admin: User = Depends(get_admin_user), db: AsyncSession = Depends(get_db)):
    await rate_limit(get_redis(), f"bot:issue:{admin.id}", 30)
    return await BotService(db).issue(bot_id, body.name, body.scopes, body.ttl_days, admin.id)


@router.delete("/{bot_id}/tokens/{token_id}", status_code=204)
async def revoke_token(bot_id: PathId, token_id: PathId, admin: User = Depends(get_admin_user), db: AsyncSession = Depends(get_db)):
    await BotService(db).revoke(bot_id, token_id, admin.id)


@router.get("/{bot_id}/webhook-chats", response_model=IncomingWebhookChatsResponse)
async def list_webhook_chats(bot_id: PathId, q: str = Query("",max_length=128, pattern=NO_NUL_PATTERN), cursor: CursorId = None,
                             limit: int = Query(30,ge=1,le=100), _=Depends(get_admin_user),db: AsyncSession = Depends(get_db)):
    return await IncomingWebhookService(db).choices(bot_id,cursor,limit,q.strip())


@router.get("/{bot_id}/webhooks", response_model=IncomingWebhooksResponse)
async def list_webhooks(bot_id: PathId, cursor: CursorId = None, limit: int = Query(30,ge=1,le=100),
                        _=Depends(get_admin_user),db: AsyncSession = Depends(get_db)):
    return await IncomingWebhookService(db).list_hooks(bot_id,cursor,limit)


@router.post("/{bot_id}/webhooks", response_model=IncomingWebhookCreatedResponse, status_code=201)
async def issue_webhook(bot_id: PathId, body: IncomingWebhookCreateRequest,
                        admin: User = Depends(get_admin_user),db: AsyncSession = Depends(get_db)):
    await rate_limit(get_redis(), f"incoming:issue:{admin.id}",30)
    return await IncomingWebhookService(db).issue(bot_id,body.chat_id,body.name,body.ttl_days,admin.id)


@router.delete("/{bot_id}/webhooks/{hook_id}", status_code=204)
async def revoke_webhook(bot_id: PathId,hook_id: PathId,admin: User = Depends(get_admin_user),db: AsyncSession = Depends(get_db)):
    await IncomingWebhookService(db).revoke(bot_id,hook_id,admin.id)


@router.get("/{bot_id}/outgoing-webhooks", response_model=OutgoingWebhooksResponse)
async def list_outgoing_webhooks(bot_id: PathId,cursor: CursorId = None,limit: int = Query(30,ge=1,le=100),
                                 _=Depends(get_admin_user),db: AsyncSession = Depends(get_db)):
    return await OutgoingWebhookService(db).list_hooks(bot_id,cursor,limit)


@router.post("/{bot_id}/outgoing-webhooks", response_model=OutgoingWebhookCreatedResponse,status_code=201)
async def issue_outgoing_webhook(bot_id: PathId,body: OutgoingWebhookCreateRequest,
                                 admin: User = Depends(get_admin_user),db: AsyncSession = Depends(get_db)):
    await rate_limit(get_redis(),f"outgoing:issue:{admin.id}",30)
    return await OutgoingWebhookService(db).issue(bot_id,body.chat_id,body.name,body.target_url,body.trigger,body.ttl_days,admin.id)


@router.delete("/{bot_id}/outgoing-webhooks/{hook_id}",status_code=204)
async def revoke_outgoing_webhook(bot_id: PathId,hook_id: PathId,admin: User = Depends(get_admin_user),db: AsyncSession = Depends(get_db)):
    await OutgoingWebhookService(db).revoke(bot_id,hook_id,admin.id)
