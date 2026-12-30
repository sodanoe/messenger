"""Shared bounded raster decoding and transformation; no DB or storage logic."""
import io
from concurrent.futures import ThreadPoolExecutor

from fastapi import HTTPException, UploadFile, status
from PIL import Image, ImageOps, ImageSequence
from pillow_heif import register_heif_opener

from app.core.config import settings
from app.core.media_types import IMAGE_MIMES

# Normal images, avatars and stickers all share these two CPU workers.
IMAGE_EXECUTOR = ThreadPoolExecutor(max_workers=2)
register_heif_opener()


class AnimationLimitError(ValueError):
    """The GIF is valid enough to decode, but exceeds animation protection."""


GIF_LIMIT_DETAIL = "GIF animation is too large: maximum 500 frames and 50 million total decoded pixels. Reduce dimensions or frames."


async def read_image(file: UploadFile, max_mb: int | None = None) -> tuple[bytes, str]:
    max_mb = settings.MEDIA_MAX_UPLOAD_MB if max_mb is None else max_mb
    limit = max_mb * 1024**2
    content = await file.read(limit + 1)

    if len(content) > limit:
        raise HTTPException(
            status_code=413,
            detail=f"File too large. Max {max_mb}MB",
        )

    mime_type = guess_mime(content[:1024])

    if mime_type not in IMAGE_MIMES:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Only images (JPEG, PNG, GIF, WebP, HEIC) are allowed",
        )

    return content, mime_type


def process_image_sync(
    content: bytes,
    mime_type: str,
    max_size: int,
    quality: int,
) -> tuple[bytes, str]:
    with Image.open(io.BytesIO(content), formats=("JPEG", "PNG", "WEBP", "GIF", "HEIF")) as img:
        if img.width * img.height > 50_000_000:
            if img.format == "GIF":
                raise AnimationLimitError(GIF_LIMIT_DETAIL)
            raise ValueError("Image too large")

        # 1. ОБРАБОТКА GIF (отдельная логика для сохранения анимации)
        if mime_type == "image/gif":
            frames = []
            # Сохраняем длительность кадров из оригинала
            duration = img.info.get("duration", 100)
            durations = []

            for frame in ImageSequence.Iterator(img):
                # Копируем кадр, так как Iterator меняет состояние объекта img
                if (
                    len(frames) >= 500
                    or (len(frames) + 1) * img.width * img.height > 50_000_000
                ):
                    raise AnimationLimitError(GIF_LIMIT_DETAIL)
                curr = frame.copy()

                # Ресайз кадра, если он превышает лимит
                if max_size and max(curr.size) > max_size:
                    ratio = max_size / max(curr.size)
                    new_size = (
                        max(1, int(curr.size[0] * ratio)),
                        max(1, int(curr.size[1] * ratio)),
                    )
                    curr = curr.resize(new_size, Image.Resampling.LANCZOS)

                frames.append(curr)
                durations.append(frame.info.get("duration", duration))

            if not frames:
                raise ValueError("Empty GIF")

            output = io.BytesIO()
            # Сохраняем как анимированный GIF
            frames[0].save(
                output,
                format="GIF",
                save_all=True,
                append_images=frames[1:],
                optimize=True,
                loop=0,  # Бесконечный цикл
                duration=durations,
            )
            return output.getvalue(), ".gif"

        # 2. ОБРАБОТКА СТАТИЧНЫХ ИЗОБРАЖЕНИЙ (JPEG, PNG, WEBP, HEIC)
        # Применяем поворот на основе EXIF (для iPhone) только здесь
        img = ImageOps.exif_transpose(img)

        # Нормализация цвета (удаление прозрачности для JPEG)
        if img.mode in ("RGBA", "LA", "P"):
            background = Image.new("RGB", img.size, (255, 255, 255))
            if img.mode in ("P", "LA"):
                img = img.convert("RGBA")

            # Используем альфа-канал как маску, если он есть
            mask = img.split()[-1] if img.mode == "RGBA" else None
            background.paste(img, mask=mask)
            img = background
        elif img.mode != "RGB":
            img = img.convert("RGB")

        # Ресайз статики
        if max_size and max(img.size) > max_size:
            ratio = max_size / max(img.size)
            new_size = (
                max(1, int(img.size[0] * ratio)),
                max(1, int(img.size[1] * ratio)),
            )
            img = img.resize(new_size, Image.Resampling.LANCZOS)

        output = io.BytesIO()
        img.save(
            output,
            format="JPEG",
            quality=quality,
            optimize=True,
            progressive=True,
            subsampling="4:2:0",
        )

        return output.getvalue(), ".jpg"

def guess_mime(header: bytes) -> str:
    if header.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if header.startswith(b"GIF87a") or header.startswith(b"GIF89a"):
        return "image/gif"
    if header.startswith(b"RIFF") and b"WEBP" in header[:12]:
        return "image/webp"
    if header[4:8] == b"ftyp" and header[8:12] in (
        b"heic",
        b"heif",
        b"heix",
        b"mif1",
    ):
        return "image/heic"
    return "application/octet-stream"


def validate_sticker(data: bytes, mime: str) -> None:
    with Image.open(io.BytesIO(data), formats=("PNG", "GIF", "WEBP", "JPEG")) as img:
        if Image.MIME.get(img.format) != mime or max(img.size) > 2048:
            raise ValueError("Unexpected image format or dimensions")
        pixels = img.width * img.height
        for index, frame in enumerate(ImageSequence.Iterator(img)):
            if index >= 250 or (index + 1) * pixels > 20_000_000:
                raise ValueError("Sticker animation too large")
            frame.load()
