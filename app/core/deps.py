from time import perf_counter

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.jwt import JWTError, decode_access_token
from app.core.redis_client import get_redis
from app.core.server_roles import is_primary_admin, is_server_admin
from app.models.user import User
from app.repositories.user_repo import UserRepository
from app.services.token_service import session_active

bearer_scheme = HTTPBearer()


async def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
) -> User:
    token = credentials.credentials
    auth_started = perf_counter()
    try:
        user_id, sid = decode_access_token(token)
        if not await session_active(get_redis(), user_id, sid):
            raise JWTError("Session expired")
    except JWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token"
        )

    request.state.auth_session_ms = (perf_counter() - auth_started) * 1000
    user_started = perf_counter()
    user = await UserRepository(db).get_by_id(user_id)
    request.state.auth_user_ms = (perf_counter() - user_started) * 1000
    if user is None or not user.is_active or user.is_bot:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found"
        )
    return user


async def get_admin_user(
    current_user: User = Depends(get_current_user),
) -> User:
    if not is_server_admin(current_user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin only")
    return current_user


async def get_primary_admin(current_user: User = Depends(get_current_user)) -> User:
    if not is_primary_admin(current_user):
        raise HTTPException(403,"Primary administrator only")
    return current_user
