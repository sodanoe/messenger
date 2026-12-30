"""Enrollment-only Web Push API; never calls an external provider."""
from uuid import UUID

from fastapi import APIRouter, Depends, Response
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.deps import bearer_scheme, get_current_user
from app.core.jwt import decode_access_token_with_epoch
from app.core.rate_limit import rate_limit
from app.core.redis_client import get_redis
from app.models.user import User
from app.schemas.push import PushEnrollment, PushEnrollmentRecord, PushEnrollmentStatus
from app.services.push_enrollment import PushEnrollmentService, enrollment_enabled

router = APIRouter(prefix="/push", tags=["push"])


@router.get("/subscriptions", response_model=PushEnrollmentStatus)
async def push_status(actor: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    available = enrollment_enabled()
    return PushEnrollmentStatus(
        enrollment_enabled=available,
        delivery_available=False,
        application_server_key=settings.WEB_PUSH_PUBLIC_KEY if available else None,
        subscriptions=await PushEnrollmentService(db).list(actor.id),
    )


@router.post("/subscriptions", response_model=PushEnrollmentRecord)
async def subscribe(data: PushEnrollment, actor: User = Depends(get_current_user),
                    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme), db: AsyncSession = Depends(get_db)):
    await rate_limit(get_redis(), f"push:enroll:{actor.id}", 10)
    _, sid, epoch = decode_access_token_with_epoch(credentials.credentials)
    return await PushEnrollmentService(db).register(actor.id, sid, data, epoch)


@router.delete("/subscriptions/{subscription_id}", status_code=204)
async def unsubscribe(subscription_id: UUID, actor: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    await rate_limit(get_redis(), f"push:revoke:{actor.id}", 30)
    await PushEnrollmentService(db).revoke(actor.id, subscription_id)
    return Response(status_code=204)
