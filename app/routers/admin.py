"""
Admin API — приглашения и настройки медиа (Redis overrides).
"""

from datetime import datetime, timezone

from fastapi import Request, APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.models.user import User
from app.schemas.text import NO_NUL_PATTERN
from app.schemas.ids import CursorId, PathId
from app.schemas.admin_users import AccountActivationRequest, AccountRoleRequest, AccountFilter, AdminUserResponse, AdminUsersResponse
from app.services.admin_user_service import AdminUserService
from app.services.admin_audit import AuditPage, audit_page
from app.schemas.invites import AdminInviteResponse, AdminInvitesResponse, InviteCreateRequest, InviteFilter, InviteRevokeResponse, InviteCleanupRequest, InviteCleanupResponse
from app.services.invite_service import InviteService
from app.core.deps import bearer_scheme, get_admin_user, get_primary_admin
from app.core.jwt import decode_access_token, decode_access_token_with_epoch
from app.schemas.password_recovery import PasswordRecoveryIssueRequest, PasswordRecoveryIssueResponse
from app.services.password_recovery_service import PasswordRecoveryService
from app.core.redis_client import get_redis
from app.core.rate_limit import rate_limit
from app.schemas.storage import (MediaDiagnosticsResponse, MediaMaintenanceExecuteRequest, MediaMaintenanceExecuteResponse,
                                 MediaMaintenancePreviewRequest, MediaMaintenancePreviewResponse,
                                 StorageOverviewResponse, UploadPolicyRequest, UploadPolicyResponse)
from app.services.media_policy import UPLOAD_LIMIT_KEY, apply_overrides, effective_limit, validated_upload_limit
from app.services.storage_service import StorageService
from app.services.media_diagnostics_service import MediaDiagnosticsService
from app.services.media_maintenance_service import MediaMaintenanceService
from app.schemas.common import MediaSettingsResponse
from app.services.giphy_settings import GiphySettingsRequest, GiphySettingsResponse, giphy_settings, update_giphy_settings

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/audit", response_model=AuditPage)
async def list_audit(response: Response, cursor: CursorId = None, limit: int = Query(30, ge=1, le=100),
                     admin: User = Depends(get_primary_admin), db: AsyncSession = Depends(get_db)):
    await rate_limit(get_redis(), f"admin:audit:read:{admin.id}", 60)
    response.headers["Cache-Control"] = "private, no-store"
    return await audit_page(db, cursor, limit)


@router.get("/giphy", response_model=GiphySettingsResponse)
async def read_giphy_settings(response: Response, admin: User = Depends(get_primary_admin)):
    redis = get_redis()
    await rate_limit(redis, f"admin:giphy:read:{admin.id}", 30)
    response.headers["Cache-Control"] = "private, no-store"
    return await giphy_settings(redis)


@router.patch("/giphy", response_model=GiphySettingsResponse)
async def save_giphy_settings(
    body: GiphySettingsRequest, response: Response, admin: User = Depends(get_primary_admin),
):
    redis = get_redis()
    await rate_limit(redis, f"admin:giphy:write:{admin.id}", 10)
    response.headers["Cache-Control"] = "private, no-store"
    return await update_giphy_settings(redis, body)


class MediaSettings(BaseModel):
    quality: int | None = Field(None, ge=1, le=95)
    max_size: int | None = Field(None, ge=64, le=4096)
    colors: int | None = Field(None, ge=8, le=256)


@router.get("/media-settings", response_model=MediaSettingsResponse)
async def get_media_settings(_=Depends(get_admin_user)):
    """Текущие настройки сжатия (Redis override или defaults из config)."""
    redis = get_redis()
    async with redis.pipeline(transaction=False) as pipe:
        pipe.get("admin:media:quality")
        pipe.get("admin:media:max_size")
        pipe.get("admin:media:colors")
        pipe.get(UPLOAD_LIMIT_KEY)
        q, s, c, upload_limit = await pipe.execute()
    return {
        "quality": int(q) if q else settings.MEDIA_QUALITY,
        "max_size": int(s) if s else settings.MEDIA_MAX_SIZE,
        "colors": int(c) if c else settings.MEDIA_COLORS,
        "ttl_days": settings.MEDIA_TTL_DAYS,
        "max_upload_mb": effective_limit(upload_limit),
    }


@router.patch("/media-settings", status_code=204)
async def update_media_settings(body: MediaSettings, admin: User = Depends(get_admin_user), db: AsyncSession = Depends(get_db)):
    """Обновить настройки сжатия (сохраняются в Redis без перезапуска)."""
    changes = {f"admin:media:{key}": value for key, value in body.model_dump(exclude_none=True).items()}
    await apply_overrides(db, get_redis(), admin.id, changes)


@router.get("/storage", response_model=StorageOverviewResponse)
async def storage_overview(
    response: Response,
    admin: User = Depends(get_admin_user),
    db: AsyncSession = Depends(get_db),
):
    """Aggregated storage and policy, without private paths or file records."""
    redis = get_redis()
    await rate_limit(redis, f"admin:storage:read:{admin.id}", 12)
    response.headers["Cache-Control"] = "private, no-store"
    return await StorageService(db, redis).overview()


@router.get("/storage/orphan-report", response_model=MediaDiagnosticsResponse)
async def media_diagnostics(
    response: Response, admin: User = Depends(get_admin_user),
    db: AsyncSession = Depends(get_db),
):
    """Bounded read-only diagnostics; never remove or expose private files."""
    redis = get_redis()
    await rate_limit(redis, f"admin:storage:diagnostic:{admin.id}", 4)
    await rate_limit(redis, "admin:storage:diagnostic:all", 6)
    response.headers["Cache-Control"] = "private, no-store"
    return await MediaDiagnosticsService(db).report()


@router.post("/storage/orphan-preview", response_model=MediaMaintenancePreviewResponse)
async def media_maintenance_preview(
    body: MediaMaintenancePreviewRequest, response: Response,
    credentials=Depends(bearer_scheme), admin: User = Depends(get_primary_admin),
    db: AsyncSession = Depends(get_db),
):
    _, sid = decode_access_token(credentials.credentials)
    response.headers["Cache-Control"] = "private, no-store"
    return await MediaMaintenanceService(db,get_redis()).preview(admin.id,sid,body.action)


@router.post("/storage/orphan-execute", response_model=MediaMaintenanceExecuteResponse)
async def media_maintenance_execute(
    body: MediaMaintenanceExecuteRequest, request: Request, response: Response,
    credentials=Depends(bearer_scheme), admin: User = Depends(get_primary_admin),
    db: AsyncSession = Depends(get_db),
):
    _, sid, factor_epoch = decode_access_token_with_epoch(credentials.credentials)
    response.headers["Cache-Control"] = "private, no-store"
    return await MediaMaintenanceService(db,get_redis()).execute(
        admin.id,sid,body.action,body.ticket,body.password, method=body.mfa_method, code=body.mfa_code,
        ip=request.client.host if request.client else "unknown", factor_epoch=factor_epoch,
    )


@router.patch("/storage-policy", response_model=UploadPolicyResponse)
async def storage_policy(
    body: UploadPolicyRequest, response: Response, admin: User = Depends(get_primary_admin),
    db: AsyncSession = Depends(get_db),
):
    redis = get_redis()
    await rate_limit(redis, f"admin:storage:write:{admin.id}", 10)
    limit = validated_upload_limit(body.max_upload_mb)
    await apply_overrides(db, redis, admin.id, {UPLOAD_LIMIT_KEY: body.max_upload_mb})
    response.headers["Cache-Control"] = "private, no-store"
    return {"max_upload_mb": limit, "max_upload_bytes": limit * 1024**2}


@router.get("/invites",response_model=AdminInvitesResponse)
async def list_invites(
    status: InviteFilter = "active",
    cursor: CursorId = None,
    limit: int = Query(50,ge=1,le=100),
    _=Depends(get_admin_user),
    db: AsyncSession = Depends(get_db),
):
    return await InviteService(db).list(status,cursor,limit)


@router.post("/invites",status_code=201,response_model=AdminInviteResponse)
async def create_invite(
    body: InviteCreateRequest,
    admin: User = Depends(get_admin_user),
    db: AsyncSession = Depends(get_db),
):
    service = InviteService(db)
    invite = await service.create(admin.id,body.ttl_hours)
    return service.serialize(invite,admin.username,None,datetime.now(timezone.utc))


@router.patch("/invites/{invite_id}/revoke",response_model=InviteRevokeResponse)
async def revoke_invite(invite_id: PathId,admin: User = Depends(get_admin_user),db: AsyncSession = Depends(get_db)):
    return await InviteService(db).revoke(invite_id, admin.id)


@router.post("/invites/cleanup", response_model=InviteCleanupResponse)
async def cleanup_invites(body: InviteCleanupRequest, admin: User = Depends(get_primary_admin),
                          db: AsyncSession = Depends(get_db)):
    """Purge only completed invitations; never modify users or active codes."""
    return await InviteService(db).cleanup(body.status, admin.id)


@router.delete("/invites/{invite_id}", status_code=204)
async def delete_invite(invite_id: PathId, admin: User = Depends(get_primary_admin),
                        db: AsyncSession = Depends(get_db)):
    await InviteService(db).delete(invite_id, admin.id)


@router.get("/users",response_model=AdminUsersResponse)
async def list_users(q: str = Query("",max_length=64, pattern=NO_NUL_PATTERN),status: AccountFilter = "all",cursor: CursorId = None,
                     limit: int = Query(50,ge=1,le=100),_=Depends(get_admin_user),db: AsyncSession = Depends(get_db)):
    return await AdminUserService(db).list(q.strip(),status,cursor,limit)


@router.patch("/users/{user_id}/active",response_model=AdminUserResponse)
async def set_user_active(user_id: PathId,body: AccountActivationRequest,admin: User = Depends(get_admin_user),db: AsyncSession = Depends(get_db)):
    return await AdminUserService(db).set_active(user_id,body.active,admin.id)


@router.post("/users/{user_id}/revoke-sessions",status_code=204)
async def revoke_user_sessions(user_id: PathId,admin: User = Depends(get_admin_user),db: AsyncSession = Depends(get_db)):
    await AdminUserService(db).revoke_sessions(user_id,admin)


@router.post("/users/{user_id}/password-reset", status_code=201, response_model=PasswordRecoveryIssueResponse)
async def issue_password_reset(
    user_id: PathId, body: PasswordRecoveryIssueRequest, request: Request,
    credentials=Depends(bearer_scheme), admin: User = Depends(get_primary_admin),
    db: AsyncSession = Depends(get_db),
):
    """Primary owner only; issue a one-use recovery code for an active ordinary account."""
    _, sid, factor_epoch = decode_access_token_with_epoch(credentials.credentials)
    return await PasswordRecoveryService(db, get_redis()).issue(
        admin.id, sid, user_id, body.admin_password, method=body.mfa_method, code=body.mfa_code,
        ip=request.client.host if request.client else "unknown", factor_epoch=factor_epoch,
    )


@router.patch("/users/{user_id}/role",response_model=AdminUserResponse)
async def set_user_role(user_id: PathId,body: AccountRoleRequest,admin: User = Depends(get_primary_admin),db: AsyncSession = Depends(get_db)):
    return await AdminUserService(db).set_role(user_id,body.role,admin.id)
