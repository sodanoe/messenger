"""Only the intended public raster sticker assets can be served statically."""
from pathlib import Path
import re

from starlette.exceptions import HTTPException
from starlette.staticfiles import StaticFiles
from app.core.media_types import STICKER_EXTENSIONS


class PublicStickers(StaticFiles):
    async def get_response(self, path, scope):
        file = Path(path)
        if file.name != path or file.suffix.lower() not in STICKER_EXTENSIONS:
            raise HTTPException(404)
        response = await super().get_response(path, scope)
        response.headers["X-Content-Type-Options"] = "nosniff"
        # Managed filenames include a random suffix. Legacy names are not
        # assumed immutable, so the browser always revalidates them.
        response.headers["Cache-Control"] = (
            "public, max-age=31536000, immutable" if re.search(r"_[a-f0-9]{8}\.[a-z]+$", file.name)
            else "public, max-age=60, must-revalidate"
        )
        return response
