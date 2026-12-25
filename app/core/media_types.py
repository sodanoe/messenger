"""Canonical file formats shared by persistence, upload and public serving."""
FILE_EXTENSION = ".bin"
IMAGE_EXTENSIONS = frozenset({".jpg", ".jpeg", ".png", ".gif", ".webp", ".heic", ".heif"})
IMAGE_MIMES = frozenset({"image/jpeg", "image/png", "image/gif", "image/webp", "image/heic", "image/heif"})
STICKER_MIME_EXT = {
    "image/png": "png", "image/gif": "gif", "image/webp": "webp", "image/jpeg": "jpg",
}
STICKER_EXTENSIONS = frozenset("." + ext for ext in STICKER_MIME_EXT.values()) | {".jpeg"}
