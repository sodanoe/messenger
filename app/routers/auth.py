from uuid import UUID

from fastapi import APIRouter, Cookie, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.deps import bearer_scheme, get_admin_user, get_current_user
from app.core.jwt import decode_access_token
from app.core.redis_client import get_redis
from app.core.rate_limit import rate_limit
from app.models.user import User
from app.repositories.user_repo import UserRepository
from app.schemas.common import InviteResponse, TokenResponse, WsTicketResponse
from app.schemas.identity import normalize_username
from app.schemas.sessions import SessionListResponse
from app.services.session_store import SessionStore
from app.services.auth_service import AuthService
from app.schemas.password_recovery import (
    PasswordRecoveryRequest, PersonalRecoveryPassword, PersonalRecoveryStatus, PersonalRecoveryIssue,
)
from app.services.password_recovery_service import PasswordRecoveryService
from app.services.token_service import TokenService

router = APIRouter(prefix="/auth", tags=["auth"])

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
    password: str = Field(min_length=6, max_length=128)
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


@router.post("/login", response_model=TokenResponse)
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
    access, refresh = await service.login(body.username, body.password, redis, request.headers.get("user-agent"))
    _set_refresh_cookie(request, response, refresh)
    return {"access_token": access, "token_type": "bearer"}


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
    user_id, _ = decode_access_token(access)
    user = await UserRepository(db).get_by_id(user_id)
    if user is None or not user.is_active or user.is_bot:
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
    new_password: str = Field(min_length=6, max_length=72)


@router.post("/change-password", status_code=204)
async def change_password(
    body: PasswordChange,
    request: Request,
    response: Response,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await AuthService(db).change_password(
        current_user.id, body.old_password, body.new_password, get_redis()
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
    body: PersonalRecoveryPassword, response: Response,
    current_user: User = Depends(get_current_user), credentials=Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
):
    response.headers["Cache-Control"] = "private, no-store"
    _, sid = decode_access_token(credentials.credentials)
    return await PasswordRecoveryService(db, get_redis()).manage_personal(
        current_user.id, sid, body.password, generate=True,
    )


@router.delete("/recovery-codes", response_model=PersonalRecoveryStatus)
async def revoke_personal_recovery(
    body: PersonalRecoveryPassword, response: Response,
    current_user: User = Depends(get_current_user), credentials=Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
):
    response.headers["Cache-Control"] = "private, no-store"
    _, sid = decode_access_token(credentials.credentials)
    return await PasswordRecoveryService(db, get_redis()).manage_personal(
        current_user.id, sid, body.password, generate=False,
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
async def revoke_other_sessions(credentials=Depends(bearer_scheme),current_user: User = Depends(get_current_user)):
    _, sid = decode_access_token(credentials.credentials)
    await TokenService().revoke_others(current_user.id,sid,get_redis())


@router.post("/ws/ticket", response_model=WsTicketResponse)
async def get_ws_ticket(
    credentials=Depends(bearer_scheme),
    current_user: User = Depends(get_current_user),
):
    """Выдаёт одноразовый короткоживущий токен для WS-подключения."""
    redis = get_redis()
    await rate_limit(redis, f"ws:ticket-requests:{current_user.id}", 60)
    _, sid = decode_access_token(credentials.credentials)
    ticket = await TokenService().create_ws_ticket(current_user.id, sid, redis)
    return {"ticket": ticket}
