import io

import pytest
from PIL import Image

from app.services.video_poster_service import MAX_POSTER_BYTES, normalize_poster


def jpeg(width=128, height=72):
    image = io.BytesIO()
    Image.new("RGB", (width, height), "teal").save(image, format="JPEG")
    return image.getvalue()


def test_bounded_jpeg_is_reencoded():
    data = normalize_poster(jpeg())
    assert 0 < len(data) <= MAX_POSTER_BYTES
    with Image.open(io.BytesIO(data)) as image:
        assert image.size == (128, 72) and image.format == "JPEG"
        assert not image.getexif()


@pytest.mark.parametrize("data", [b"<svg/>", b"\xff\xd8\xffnot-jpeg", jpeg(321, 1), jpeg() + bytes(MAX_POSTER_BYTES)])
def test_bad_posters_rejected(data):
    with pytest.raises((ValueError, OSError)):
        normalize_poster(data)
