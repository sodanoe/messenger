"""Admin-only creation, revocation and non-destructive activation of bots."""
from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_admin_user
from app.core.rate_limit import rate_limit
from app.core.redis_client import get_redis
from app.models.user import User
from app.schemas.admin_users import AccountActivationRequest
from app.schemas.bots import BotCreateRequest, BotListResponse, BotResponse, BotTokenCreatedResponse, BotTokenCreateRequest, BotTokensResponse
from app.schemas.ids import CursorId, PathId
from app.services.admin_user_service import AdminUserService
from app.services.bot_service import BotService

router = APIRouter(prefix="/admin/bots", tags=["admin"])


@router.get("", response_model=BotListResponse)
async def list_bots(q: str = Query("", max_length=64), cursor: CursorId = None,
                    limit: int = Query(50, ge=1, le=100), _=Depends(get_admin_user), db: AsyncSession = Depends(get_db)):
    return await BotService(db).list_bots(q.strip(), cursor, limit)


@router.post("", response_model=BotResponse, status_code=201)
async def create_bot(body: BotCreateRequest, admin: User = Depends(get_admin_user), db: AsyncSession = Depends(get_db)):
    await rate_limit(get_redis(), f"bot:create:{admin.id}", 30)
    return await BotService(db).create(body.username)


@router.patch("/{bot_id}/active", response_model=BotResponse)
async def set_active(bot_id: PathId, body: AccountActivationRequest, _=Depends(get_admin_user), db: AsyncSession = Depends(get_db)):
    service = BotService(db)
    bot = await service.require_bot(bot_id)
    await AdminUserService(db).set_active(bot_id, body.active)
    return service.render_bot(bot)


@router.get("/{bot_id}/tokens", response_model=BotTokensResponse)
async def list_tokens(bot_id: PathId, cursor: CursorId = None, limit: int = Query(30, ge=1, le=100),
                      _=Depends(get_admin_user), db: AsyncSession = Depends(get_db)):
    return await BotService(db).list_tokens(bot_id, cursor, limit)


@router.post("/{bot_id}/tokens", response_model=BotTokenCreatedResponse, status_code=201)
async def issue_token(bot_id: PathId, body: BotTokenCreateRequest,
                      admin: User = Depends(get_admin_user), db: AsyncSession = Depends(get_db)):
    await rate_limit(get_redis(), f"bot:issue:{admin.id}", 30)
    return await BotService(db).issue(bot_id, body.name, body.scopes, body.ttl_days)


@router.delete("/{bot_id}/tokens/{token_id}", status_code=204)
async def revoke_token(bot_id: PathId, token_id: PathId, _=Depends(get_admin_user), db: AsyncSession = Depends(get_db)):
    await BotService(db).revoke(bot_id, token_id)
