"""Offline account setting and bounded GIF regression tests."""
import io
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import unittest
from fastapi import Response
from PIL import Image, ImageSequence
from pydantic import ValidationError

from app.routers.users import AppearancePreference, get_appearance_preference, update_appearance_preference
from app.services.image_processing import GIF_LIMIT_DETAIL, AnimationLimitError, process_image_sync


class AppearanceTest(unittest.IsolatedAsyncioTestCase):
    async def test_font_size_is_private_and_durable(self):
        alice, bob = SimpleNamespace(id=1, font_size="default"), SimpleNamespace(id=2, font_size="default")
        db = SimpleNamespace(commit=AsyncMock())
        response = Response()
        with patch("app.routers.users.get_redis"), patch("app.routers.users.rate_limit", new_callable=AsyncMock), patch(
            "app.routers.users.publish_to_many", new_callable=AsyncMock
        ) as publish:
            assert await update_appearance_preference(AppearancePreference(font_size="smallest"), response, alice, db) == {"font_size":"smallest"}
            db.commit.assert_awaited_once()
            publish.assert_awaited_once_with([alice.id], {"type":"appearance_preferences_updated","user_id":alice.id})
        assert response.headers["cache-control"] == "private, no-store"
        assert await get_appearance_preference(Response(), alice) == {"font_size":"smallest"}
        assert await get_appearance_preference(Response(), bob) == {"font_size":"default"}
        for invalid in ("huge", None, 12):
            with self.assertRaises(ValidationError):
                AppearancePreference(font_size=invalid)
        with self.assertRaises(ValidationError):
            AppearancePreference(font_size="default", user_id=bob.id)


def gif(frames):
    data = io.BytesIO()
    images = [Image.new("RGB",(2,2),(i%256,(i//256)*128,50)) for i in range(frames)]
    images[0].save(data,format="GIF",save_all=True,append_images=images[1:],duration=20,optimize=False)
    return data.getvalue()


class GifTest(unittest.TestCase):
    def test_gif_frame_limit_preserves_exact_boundary(self):
        content, ext = process_image_sync(gif(500),"image/gif",100,80)
        assert ext == ".gif"
        with Image.open(io.BytesIO(content)) as decoded:
            assert decoded.n_frames == 500
        with self.assertRaisesRegex(AnimationLimitError, "500 frames") as err:
            process_image_sync(gif(501),"image/gif",100,80)
        assert str(err.exception) == GIF_LIMIT_DETAIL


    def test_gif_total_pixels_remain_bounded(self):
        # Fake only the iterator/dimensions; keep a real tiny decoded image for
        # copies. The second frame would exceed 50M decoded pixels.
        tiny = Image.new("RGB",(1,1))
        img = SimpleNamespace(width=6000,height=5000,info={})
        class Fake:
            def __enter__(self): return img
            def __exit__(self,*args): pass
        with patch("app.services.image_processing.Image.open",return_value=Fake()), patch.object(
            ImageSequence,"Iterator",return_value=iter([tiny,tiny])
        ):
            with self.assertRaisesRegex(AnimationLimitError, "50 million"):
                process_image_sync(b"GIF89a","image/gif",100,80)
