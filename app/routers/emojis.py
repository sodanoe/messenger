from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, UploadFile, status, HTTPException, Path as ApiPath
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.responses import FileResponse

from app.core.config import settings
from app.core.deps import get_current_user, get_db
from app.core.redis_client import get_redis
from app.core.rate_limit import rate_limit
from app.models.user import User
from app.schemas.ids import PathId
from app.schemas.common import EmojiListResponse, EmojiResponse
from app.core.media_types import STICKER_MIME_EXT
from app.services.emoji_service import EMOJI_DIR, EmojiService

router = APIRouter(prefix="/emojis", tags=["emojis"])


def get_service(db: AsyncSession = Depends(get_db)) -> EmojiService:
    return EmojiService(db)


@router.get("/", status_code=status.HTTP_200_OK, response_model=EmojiListResponse)
async def list_emojis(
    current_user: User = Depends(get_current_user),
    service: EmojiService = Depends(get_service),
):
    return {"emojis": await service.list_emojis(current_user.id, current_user.username == settings.ADMIN_USERNAME)}


@router.get(
    "/{shortcode}.png",
    response_class=FileResponse,
    responses={200: {"content": {mime: {"schema": {"type": "string", "format": "binary"}} for mime in STICKER_MIME_EXT}}},
)
async def get_emoji_image(shortcode: str = ApiPath(min_length=1, max_length=64), db: AsyncSession = Depends(get_db)):
    """Отдача файла эмодзи по shortcode"""
    service = EmojiService(db)
    emoji = await service.get_by_shortcode(shortcode)

    if not emoji:
        raise HTTPException(status_code=404, detail="Emoji not found")

    path = Path(emoji.file_location).resolve()
    mime = next((mime for mime, ext in STICKER_MIME_EXT.items() if path.suffix.lower() == "." + ext), None)
    if not mime or not path.is_relative_to(Path(EMOJI_DIR).resolve()) or not path.is_file():
        raise HTTPException(status_code=404, detail="File not found")

    return FileResponse(
        path, media_type=mime,
        headers={"Cache-Control": "no-cache", "X-Content-Type-Options": "nosniff"},
    )


@router.post("/", status_code=status.HTTP_201_CREATED, response_model=EmojiResponse)
async def upload_emoji(
    shortcode: str = Form(...),
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    service: EmojiService = Depends(get_service),
):
    await rate_limit(get_redis(), f"emoji:upload-attempts:{current_user.id}", 20)
    return await service.upload(shortcode, file, current_user.id)


@router.delete("/{emoji_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_emoji(
    emoji_id: PathId,
    current_user: User = Depends(get_current_user),
    service: EmojiService = Depends(get_service),
):
    await service.delete(emoji_id, current_user.id, current_user.username == settings.ADMIN_USERNAME)
