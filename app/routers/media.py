
from fastapi import APIRouter, Depends, File, Request, Response, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.redis_client import get_redis
from app.core.rate_limit import rate_limit
from app.models.user import User
from app.schemas.common import MediaResponse
from app.schemas.storage import MediaReuseRequest, MediaReuseResponse, UploadPolicyResponse
from app.services.media_policy import max_upload_mb
from app.core.media_types import IMAGE_MIMES
from app.services.media_access_service import MediaAccessService
from app.services.media_service import MediaService
from app.services.video_poster_service import VideoPosterService

router = APIRouter(prefix="/media", tags=["media"])


@router.post("/upload", response_model=MediaResponse)
async def upload_media(
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Загрузка медиафайла (изображение или GIF)"""
    await rate_limit(get_redis(), f"media:upload-attempts:{current_user.id}", 120)
    return await MediaService(db).upload(current_user.id, file)


@router.post("/files", response_model=MediaResponse)
async def upload_file(
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await rate_limit(get_redis(), f"media:upload-attempts:{current_user.id}", 120)
    return await MediaService(db).upload_file(current_user.id, file)


@router.post("/reuse", response_model=MediaReuseResponse)
async def reuse_media(
    data: MediaReuseRequest, response: Response,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Reuse only an accessible upload owned by the authenticated user."""
    await rate_limit(get_redis(), f"media:reuse-attempts:{current_user.id}", 120)
    response.headers["Cache-Control"] = "private, no-store"
    return {"media": await MediaService(db).preflight_reuse(current_user.id, data)}


@router.get("/policy", response_model=UploadPolicyResponse)
async def upload_policy(response: Response, _=Depends(get_current_user)):
    limit = await max_upload_mb(get_redis())
    response.headers["Cache-Control"] = "private, no-store"
    return {"max_upload_mb": limit, "max_upload_bytes": limit * 1024**2}


@router.get(
    "/poster/{path:path}",
    response_class=Response,
    responses={200: {"content": {"image/jpeg": {"schema": {"type": "string", "format": "binary"}}}}},
)
async def video_poster(path: str, current_user: User = Depends(get_current_user),
                       db: AsyncSession = Depends(get_db)):
    data = await VideoPosterService(db).get(path, current_user.id)
    return Response(data, media_type="image/jpeg", headers={
        "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
    })


@router.post("/poster/{path:path}", status_code=204, response_class=Response)
async def upload_video_poster(path: str, file: UploadFile = File(...),
                              current_user: User = Depends(get_current_user),
                              db: AsyncSession = Depends(get_db)):
    await rate_limit(get_redis(), f"media:poster-attempts:{current_user.id}", 120)
    await VideoPosterService(db).put(path, current_user.id, file)
    return Response(status_code=204)


@router.get(
    "/{path:path}",
    response_class=FileResponse,
    responses={200: {"content": {
        mime: {"schema": {"type": "string", "format": "binary"}}
        for mime in sorted(IMAGE_MIMES | {"application/octet-stream"})
    }}},
)
async def download_media(
    path: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    media = await MediaAccessService(db).authorize(path, current_user.id)
    timing = ", ".join((
        f"session;dur={getattr(request.state, 'auth_session_ms', 0):.2f}",
        f"user;dur={getattr(request.state, 'auth_user_ms', 0):.2f}",
        f"acl;dur={media.acl_ms:.2f}",
        f"file;dur={media.fs_ms:.2f}",
    ))
    return FileResponse(
        media.target,
        stat_result=media.file_stat,
        **({"filename": media.filename, "media_type": "application/octet-stream",
            "content_disposition_type": "attachment"} if media.filename else {}),
        headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
            "Server-Timing": timing,
        },
    )
