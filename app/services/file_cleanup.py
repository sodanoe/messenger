"""Best-effort file deletion only after database commit."""

import asyncio
import logging
from collections.abc import Iterable
from pathlib import Path

from app.core.config import settings

logger = logging.getLogger(__name__)


def _unlink_files(root: Path, paths: list[Path]) -> None:
    root = root.resolve()
    for path in paths:
        try:
            # Resolve the parent, but never follow a symlink at the final name.
            if not path.parent.resolve().is_relative_to(root) or path.name in (
                "",
                ".",
                "..",
            ):
                logger.warning("Skipped invalid media path %r", str(path))
                continue
            path.unlink(missing_ok=True)
        except (OSError, RuntimeError, ValueError):
            logger.exception("Could not remove media file %r", str(path))


async def remove_files(paths: Iterable[str | Path]) -> None:
    """Strings are stored /media/ URLs. Path objects are local emoji paths."""
    root = Path(settings.MEDIA_DIR)
    files = []
    for path in paths:
        if isinstance(path, Path):
            files.append(path)
        elif path.startswith("/media/"):
            files.append(root / path.removeprefix("/media/"))
        else:
            logger.warning("Skipped invalid media URL %r", path)
    if files:
        await asyncio.to_thread(_unlink_files, root, files)
