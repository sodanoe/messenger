from uuid import UUID
from typing import Literal

from fastapi import APIRouter, Cookie, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, Field, field_validator
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.deps import bearer_scheme, get_admin_user, get_current_user
from app.core.jwt import decode_access_token, decode_access_token_with_epoch
from app.core.redis_client import get_redis
from app.core.rate_limit import rate_limit
from app.core.totp_exchange_route import TotpExchangeRoute
from app.models.user import User
from app.repositories.user_repo import UserRepository
from app.schemas.common import InviteResponse, TokenResponse, WsTicketResponse
from app.schemas.identity import normalize_username
from app.schemas.password import NewPassword
from app.schemas.sessions import SessionListResponse
from app.services.session_store import SessionStore
from app.services.auth_service import AuthService
from app.schemas.totp import (TotpChallenge, TotpLoginRequest, TotpCancelRequest, TotpRecoveryChallenge,
                              TotpStatus, TotpPrepare, TotpSetup, TotpStepUp, TotpConfirm, TotpRecoveryConfirm, TotpSetupCancel)
from app.services.totp_management_service import TotpManagementService
from app.services.totp_login_service import TotpLoginService
from app.schemas.password_recovery import (
    PasswordRecoveryRequest, PersonalRecoveryPassword, PersonalRecoveryStatus, PersonalRecoveryIssue,
)
from app.services.password_recovery_service import PasswordRecoveryService
from app.services.token_service import TokenService

router = APIRouter(prefix="/auth", tags=["auth"], route_class=TotpExchangeRoute)

REFRESH_COOKIE = "refresh_token"
COOKIE_OPTS = dict(
    key=REFRESH_COOKIE,
    httponly=True,
    secure=settings.COOKIE_SECURE,
    samesite="strict",
    max_age=30 * 86400,
)


class RegisterRequest(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    password: NewPassword = Field(repr=False)
    invite_code: str = Field(min_length=1, max_length=128)

    @field_validator("username")
    @classmethod
    def valid_username(cls, value: str) -> str:
        return normalize_username(value)


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(max_length=128)


def _refresh_cookie_path(request: Request) -> str:
    # Mounted APIs have a root_path; keep the cookies scoped to their auth routes.
    return request.scope.get("root_path", "").rstrip("/") + "/auth"


def _set_refresh_cookie(request: Request, response: Response, token: str) -> None:
    response.set_cookie(value=token, path=_refresh_cookie_path(request), **COOKIE_OPTS)


def _clear_refresh_cookie(request: Request, response: Response) -> None:
    response.delete_cookie(key=REFRESH_COOKIE, path=_refresh_cookie_path(request))


@router.post("/register", response_model=TokenResponse)
async def register(
    body: RegisterRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
):
    redis = get_redis()
    ip = request.client.host if request.client else "unknown"
    await rate_limit(redis, f"register:attempts:{ip}", 300)
    access, refresh = await AuthService(db).register(
        body.username, body.password, body.invite_code, redis, request.headers.get("user-agent")
    )
    _set_refresh_cookie(request, response, refresh)
    return {"access_token": access, "token_type": "bearer"}


def _auth_audience(request: Request) -> str:
    return "v1" if request.scope.get("root_path", "").rstrip("/").endswith("/api/v1") else "legacy"


@router.post("/login", response_model=TokenResponse, responses={202: {"model": TotpChallenge}})
async def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
):
    redis = get_redis()

    # Uvicorn учитывает заголовки только от доверенного прокси.
    ip = request.client.host if request.client else "unknown"

    service = AuthService(db)
    await service.check_rate_limit(ip, body.username, redis)
    result = await service.login(body.username, body.password, redis, request.headers.get("user-agent"),
                                 audience=_auth_audience(request))
    if isinstance(result, TotpChallenge):
        return JSONResponse(status_code=202, content=result.model_dump())
    access, refresh = result
    _set_refresh_cookie(request, response, refresh)
    return {"access_token": access, "token_type": "bearer"}


@router.post("/login/totp", response_model=TokenResponse, responses={202: {"model": TotpRecoveryChallenge}})
async def login_totp(body: TotpLoginRequest, request: Request, response: Response,
                     db: AsyncSession = Depends(get_db)):
    ip = request.client.host if request.client else "unknown"
    result = await TotpLoginService(db, get_redis()).complete(
        body.login_ticket, body.method, body.code, ip, _auth_audience(request), request.headers.get("user-agent"), prelimited=True,
    )
    if isinstance(result, TotpRecoveryChallenge):
        return JSONResponse(status_code=202, content=result.model_dump())
    access, refresh = result
    _set_refresh_cookie(request, response, refresh)
    return {"access_token": access, "token_type": "bearer"}


@router.post("/login/totp/cancel", status_code=204)
async def cancel_totp_login(body: TotpCancelRequest, request: Request, db: AsyncSession = Depends(get_db)):
    ip = request.client.host if request.client else "unknown"
    await TotpLoginService(db, get_redis()).cancel(body.login_ticket, ip, _auth_audience(request), prelimited=True)


@router.get("/totp", response_model=TotpStatus)
async def totp_status(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await TotpManagementService(db, get_redis()).status(user)


@router.post("/totp/setup", response_model=TotpSetup, status_code=201)
async def totp_setup(body: TotpPrepare, request: Request,
                     credentials=Depends(bearer_scheme), user: User = Depends(get_current_user),
                     db: AsyncSession = Depends(get_db)):
    _, sid, factor_epoch = decode_access_token_with_epoch(credentials.credentials)
    ip = request.client.host if request.client else "unknown"
    return await TotpManagementService(db, get_redis()).prepare(
        user.id, sid, body.password, body.method, body.code, body.purpose, _auth_audience(request), ip, factor_epoch=factor_epoch,
    )


@router.post("/totp/confirm", status_code=204)
async def totp_confirm(body: TotpConfirm, request: Request, response: Response,
                       credentials=Depends(bearer_scheme), user: User = Depends(get_current_user),
                       db: AsyncSession = Depends(get_db)):
    _, sid, factor_epoch = decode_access_token_with_epoch(credentials.credentials)
    ip = request.client.host if request.client else "unknown"
    await TotpManagementService(db, get_redis()).confirm(
        body.setup_ticket, body.code, _auth_audience(request), ip, uid=user.id, sid=sid, prelimited=True, factor_epoch=factor_epoch,
    )
    _clear_refresh_cookie(request, response)


@router.post("/totp/disable", status_code=204)
async def totp_disable(body: TotpStepUp, request: Request, response: Response,
                       credentials=Depends(bearer_scheme), user: User = Depends(get_current_user),
                       db: AsyncSession = Depends(get_db)):
    _, sid, factor_epoch = decode_access_token_with_epoch(credentials.credentials)
    ip = request.client.host if request.client else "unknown"
    await TotpManagementService(db, get_redis()).disable(
        user.id, sid, body.password, body.method, body.code, _auth_audience(request), ip, factor_epoch=factor_epoch,
    )
    _clear_refresh_cookie(request, response)


@router.post("/totp/cancel", status_code=204)
async def totp_setup_cancel(body: TotpSetupCancel, request: Request,
                            credentials=Depends(bearer_scheme), user: User = Depends(get_current_user),
                            db: AsyncSession = Depends(get_db)):
    _, sid, factor_epoch = decode_access_token_with_epoch(credentials.credentials)
    await TotpManagementService(db, get_redis()).cancel(
        body.setup_ticket, _auth_audience(request), uid=user.id, sid=sid, factor_epoch=factor_epoch,
    )


@router.post("/totp/recovery/cancel", status_code=204)
async def totp_recovery_cancel(body: TotpSetupCancel, request: Request, db: AsyncSession = Depends(get_db)):
    await TotpManagementService(db, get_redis()).cancel(body.setup_ticket, _auth_audience(request))


@router.post("/totp/recovery/confirm", status_code=204)
async def totp_recovery_confirm(body: TotpRecoveryConfirm, request: Request, db: AsyncSession = Depends(get_db)):
    ip = request.client.host if request.client else "unknown"
    await TotpManagementService(db, get_redis()).confirm(
        body.setup_ticket, body.code, _auth_audience(request), ip, action=body.action, prelimited=True,
    )


@router.post("/refresh", response_model=TokenResponse)
async def refresh_token(
    request: Request,
    response: Response,
    refresh: str | None = Cookie(default=None, alias=REFRESH_COOKIE),
    db: AsyncSession = Depends(get_db),
):
    if not refresh:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="No refresh token"
        )
    redis = get_redis()
    access = await TokenService().refresh(refresh, redis, request.headers.get("user-agent"))
    user_id, _, factor_epoch = decode_access_token_with_epoch(access)
    user = await UserRepository(db).get_by_id(user_id)
    if user is None or not user.is_active or user.is_bot or user.factor_session_epoch != factor_epoch:
        raise HTTPException(401,"Refresh token revoked")
    return {"access_token": access, "token_type": "bearer"}


@router.post("/logout", status_code=204)
async def logout(
    request: Request,
    response: Response,
    refresh: str | None = Cookie(default=None, alias=REFRESH_COOKIE),
):
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    await TokenService().logout(
        refresh, get_redis(), token if scheme.lower() == "bearer" else None
    )
    _clear_refresh_cookie(request, response)


class PasswordChange(BaseModel):
    old_password: str
    new_password: NewPassword = Field(repr=False)
    mfa_method: Literal["totp", "backup"] | None = None
    mfa_code: str | None = Field(default=None, max_length=128, repr=False)


@router.post("/change-password", status_code=204)
async def change_password(
    body: PasswordChange,
    request: Request,
    response: Response,
    current_user: User = Depends(get_current_user), credentials=Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
):
    _, sid, factor_epoch = decode_access_token_with_epoch(credentials.credentials)
    ip = request.client.host if request.client else "unknown"
    await AuthService(db).change_password(
        current_user.id, body.old_password, body.new_password, get_redis(), sid=sid, ip=ip,
        method=body.mfa_method, code=body.mfa_code, factor_epoch=factor_epoch,
    )
    _clear_refresh_cookie(request, response)


@router.post("/reset-password", status_code=204)
async def reset_password(
    body: PasswordRecoveryRequest, request: Request,
    db: AsyncSession = Depends(get_db),
):
    ip = request.client.host if request.client else "unknown"
    await PasswordRecoveryService(db, get_redis()).reset(body.username, body.code, body.new_password, ip)


@router.get("/recovery-codes", response_model=PersonalRecoveryStatus)
async def personal_recovery_status(
    response: Response, current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    response.headers["Cache-Control"] = "private, no-store"
    return await PasswordRecoveryService(db, get_redis()).personal_status(current_user)


@router.post("/recovery-codes", response_model=PersonalRecoveryIssue, status_code=201)
async def generate_personal_recovery(
    body: PersonalRecoveryPassword, request: Request, response: Response,
    current_user: User = Depends(get_current_user), credentials=Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
):
    response.headers["Cache-Control"] = "private, no-store"
    _, sid, factor_epoch = decode_access_token_with_epoch(credentials.credentials)
    return await PasswordRecoveryService(db, get_redis()).manage_personal(
        current_user.id, sid, body.password, generate=True, method=body.mfa_method, code=body.mfa_code,
        ip=request.client.host if request.client else "unknown", factor_epoch=factor_epoch,
    )


@router.delete("/recovery-codes", response_model=PersonalRecoveryStatus)
async def revoke_personal_recovery(
    body: PersonalRecoveryPassword, request: Request, response: Response,
    current_user: User = Depends(get_current_user), credentials=Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
):
    response.headers["Cache-Control"] = "private, no-store"
    _, sid, factor_epoch = decode_access_token_with_epoch(credentials.credentials)
    return await PasswordRecoveryService(db, get_redis()).manage_personal(
        current_user.id, sid, body.password, generate=False, method=body.mfa_method, code=body.mfa_code,
        ip=request.client.host if request.client else "unknown", factor_epoch=factor_epoch,
    )


@router.delete("/password-reset", status_code=204)
async def cancel_password_reset(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """The account holder can cancel an outstanding recovery code."""
    await PasswordRecoveryService(db, get_redis()).cancel(current_user.id)


@router.post("/invite", response_model=InviteResponse)
async def create_invite(
    admin: User = Depends(get_admin_user),
    db: AsyncSession = Depends(get_db),
):
    return await AuthService(db).generate_invite(admin.id)


@router.get("/sessions",response_model=SessionListResponse)
async def list_sessions(request: Request,offset: int = Query(0,ge=0,le=10000),limit: int = Query(30,ge=1,le=100),
                        credentials=Depends(bearer_scheme),current_user: User = Depends(get_current_user)):
    _, sid = decode_access_token(credentials.credentials)
    data = await SessionStore(get_redis()).list(current_user.id,sid,request.headers.get("user-agent"),offset,limit)
    if data is None:
        raise HTTPException(401,"Invalid token")
    return data


@router.delete("/sessions/{session_id}",status_code=204)
async def revoke_session(session_id: UUID,request: Request,response: Response,
                         credentials=Depends(bearer_scheme),current_user: User = Depends(get_current_user)):
    _, sid = decode_access_token(credentials.credentials)
    await TokenService().revoke_session(current_user.id,sid,str(session_id),get_redis())
    if str(session_id) == sid:
        _clear_refresh_cookie(request,response)


@router.post("/sessions/revoke-others",status_code=204)
async def revoke_other_sessions(credentials=Depends(bearer_scheme),current_user: User = Depends(get_current_user),
                                db: AsyncSession = Depends(get_db)):
    _, sid, factor_epoch = decode_access_token_with_epoch(credentials.credentials)
    await AuthService(db).revoke_others(current_user.id,sid,get_redis(),factor_epoch)


@router.post("/ws/ticket", response_model=WsTicketResponse)
async def get_ws_ticket(
    credentials=Depends(bearer_scheme),
    current_user: User = Depends(get_current_user),
):
    """Выдаёт одноразовый короткоживущий токен для WS-подключения."""
    redis = get_redis()
    await rate_limit(redis, f"ws:ticket-requests:{current_user.id}", 60)
    _, sid, factor_epoch = decode_access_token_with_epoch(credentials.credentials)
    ticket = await TokenService().create_ws_ticket(current_user.id, sid, redis, factor_epoch)
    return {"ticket": ticket}
