import asyncio
import io
import re
import os
import uuid
from pathlib import Path

from fastapi import HTTPException, UploadFile, status
from PIL import Image, ImageSequence
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.repositories.emoji_repo import EmojiRepo
from app.services.file_cleanup import commit_upload, remove_files, reserve_upload
from app.services.media_service import _IMAGE_EXECUTOR

EMOJI_DIR = os.path.join(settings.MEDIA_DIR, "emojis")
MAX_SIZE = 512 * 1024  # 512 KB

# Расширение ВСЕГДА берётся отсюда по провалидированному content_type,
# НИКОГДА из file.filename (контролируется клиентом). Иначе StaticFiles
# отдаёт файл с Content-Type по расширению (.svg -> image/svg+xml,
# .html -> text/html), и встроенный <script> исполняется в origin'е
# приложения при прямой навигации на /media/emojis/....
ALLOWED_MIME_EXT = {
    "image/png": "png",
    "image/gif": "gif",
    "image/webp": "webp",
    "image/jpeg": "jpg",
}


class EmojiService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.repo = EmojiRepo(db)

    async def list_emojis(self, user_id: int, is_admin: bool) -> list[dict]:
        emojis = await self.repo.get_all()
        return [
            {
                "id": e.id,
                "shortcode": e.shortcode,
                "url": f"/media/emojis/{os.path.basename(e.file_location)}",
                "can_delete": is_admin or e.uploader_id == user_id,
            }
            for e in emojis
        ]

    async def upload(self, shortcode: str, file: UploadFile, user_id: int) -> dict:
        shortcode = shortcode.strip().strip(":")
        if (
            not re.fullmatch(r"[a-zA-Z0-9_]{1,30}", shortcode)
            or not shortcode.replace("_", "")
        ):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Shortcode может содержать только буквы, цифры и _",
            )

        if file.content_type not in ALLOWED_MIME_EXT:
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail="Разрешены: png, gif, webp, jpeg",
            )

        data = await file.read(MAX_SIZE + 1)
        if len(data) > MAX_SIZE:
            raise HTTPException(
                status_code=413,
                detail="Файл слишком большой (макс 512KB)",
            )

        try:
            await asyncio.get_running_loop().run_in_executor(
                _IMAGE_EXECUTOR, self._validate, data, file.content_type
            )
        except Exception:
            raise HTTPException(400, "Файл повреждён или слишком сложный") from None

        os.makedirs(EMOJI_DIR, exist_ok=True)
        ext = ALLOWED_MIME_EXT[file.content_type]
        filename = f"{shortcode}_{uuid.uuid4().hex[:8]}.{ext}"
        filepath = os.path.join(EMOJI_DIR, filename)
        await reserve_upload(self.db, Path(EMOJI_DIR), len(data))
        # The shared advisory lock serializes quota and uniqueness checks.
        if await self.repo.get_by_shortcode(shortcode):
            raise HTTPException(409, f"Эмодзи :{shortcode}: уже существует")
        if await self.repo.count() >= settings.EMOJI_MAX_COUNT:
            raise HTTPException(507, "Sticker storage limit reached")
        if settings.EMOJI_USER_MAX_COUNT and await self.repo.count(user_id) >= settings.EMOJI_USER_MAX_COUNT:
            raise HTTPException(413, "Sticker quota exceeded")
        emoji = await self.repo.create(shortcode=shortcode, file_location=filepath, uploader_id=user_id)
        await commit_upload(self.db, Path(filepath), data)

        return {
            "id": emoji.id,
            "shortcode": emoji.shortcode,
            "url": f"/media/emojis/{filename}",
            "can_delete": True,
        }

    @staticmethod
    def _validate(data: bytes, mime: str) -> None:
        with Image.open(io.BytesIO(data), formats=("PNG", "GIF", "WEBP", "JPEG")) as img:
            if Image.MIME.get(img.format) != mime or max(img.size) > 2048:
                raise ValueError("Unexpected image format or dimensions")
            pixels = img.width * img.height
            for index, frame in enumerate(ImageSequence.Iterator(img)):
                if index >= 250 or (index + 1) * pixels > 20_000_000:
                    raise ValueError("Sticker animation too large")
                frame.load()

    async def delete(self, emoji_id: int, user_id: int, is_admin: bool) -> None:
        emoji = await self.repo.get_by_id(emoji_id, lock=True)
        if not emoji:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Эмодзи не найден"
            )

        if not is_admin and emoji.uploader_id != user_id:
            raise HTTPException(403, "Only the uploader or an administrator can delete a sticker")
        path = Path(emoji.file_location)

        await self.repo.delete(emoji_id)
        await self.db.commit()
        await remove_files([path])

    async def get_by_shortcode(self, shortcode: str):
        return await self.repo.get_by_shortcode(shortcode)
