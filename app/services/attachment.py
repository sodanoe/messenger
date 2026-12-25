"""Validation and message serialization for opaque downloadable attachments."""

import unicodedata
from pathlib import Path

from fastapi import HTTPException

from app.core.media_types import FILE_EXTENSION
FILE_TYPES = {
    ".pdf", ".txt", ".md", ".csv", ".json", ".log",
    ".zip", ".docx", ".xlsx", ".pptx", ".odt", ".ods", ".odp",
    ".7z", ".gz", ".mp3", ".mp4", ".m4a", ".webm", ".ogg", ".wav",
}


def attachment_name(name: str) -> str:
    # Never use the original name as a path or trust multipart MIME.
    name = unicodedata.normalize("NFC", name.replace("\\", "/").rsplit("/", 1)[-1])
    name = "".join(c for c in name if not unicodedata.category(c).startswith("C")).strip(" .")
    suffix = Path(name).suffix.lower()
    if suffix not in FILE_TYPES:
        raise HTTPException(415, "Unsupported attachment type")
    return name[:256 - len(suffix)] + suffix if len(name) > 256 else name


def check_file_content(content: bytes, suffix: str) -> bool:
    if not content:
        return False
    if suffix in {".txt", ".md", ".csv", ".json", ".log"}:
        try:
            content.decode("utf-8-sig")
            return b"\x00" not in content
        except UnicodeDecodeError:
            return False
    if suffix == ".pdf":
        return content.startswith(b"%PDF-")
    if suffix in {".zip", ".docx", ".xlsx", ".pptx", ".odt", ".ods", ".odp"}:
        return content.startswith((b"PK\x03\x04", b"PK\x05\x06"))
    if suffix == ".7z":
        return content.startswith(b"7z\xbc\xaf\x27\x1c")
    if suffix == ".gz":
        return content.startswith(b"\x1f\x8b")
    if suffix == ".mp3":
        return content.startswith(b"ID3") or (len(content) > 2 and content[0] == 255 and content[1] & 224 == 224)
    if suffix in {".mp4", ".m4a"}:
        return content[4:8] == b"ftyp"
    if suffix == ".webm":
        return content.startswith(b"\x1a\x45\xdf\xa3")
    if suffix == ".ogg":
        return content.startswith(b"OggS")
    if suffix == ".wav":
        return content.startswith(b"RIFF") and content[8:12] == b"WAVE"
    return False


def attachment_fields(path: str | None, name: str | None = None, size: int | None = None) -> dict:
    if path and path.endswith(FILE_EXTENSION) and name is not None and size is not None:
        return {"attachment": {"url": path, "name": name, "size": size}}
    return {}
