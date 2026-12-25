"""Deterministic tiny images and media upload helpers for tests."""
import io
from PIL import Image


def make_jpeg_bytes(width: int = 10, height: int = 10) -> bytes:
    """Генерирует минимальный валидный JPEG в памяти."""
    buf = io.BytesIO()
    img = Image.new("RGB", (width, height), color=(255, 0, 0))
    img.save(buf, format="JPEG")
    return buf.getvalue()


def upload_image(client, headers):
    stream = io.BytesIO()
    Image.new("RGB", (4, 4), "blue").save(stream, format="PNG")
    response = client.post(
        "/media/upload",
        headers=headers,
        files={"file": ("sample.png", stream.getvalue(), "image/png")},
    )
    assert response.status_code == 200
    return response.json()
