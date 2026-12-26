"""Audit managed uploads, quarantine orphans and optionally purge old batches."""

import argparse
import asyncio
import os
import re
import stat
import time
from pathlib import Path

from sqlalchemy import func, select

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.models import ChatAvatar, CustomEmoji, MediaBlob, MediaFile, UserAvatar

DAY = 86400
TRASH = ".orphaned"
MANAGED = re.compile(
    r"(?:(?:(?:blobs/)?[0-9]{4}/[0-9]{2}/[0-9]{2}|avatars/(?:users|chats))/[a-f0-9]{32}\.(?:jpg|jpeg|webp|gif|png|heic|heif|bin)"
    r"|emojis/\w{1,30}_[0-9a-f]{8}\.(?:jpg|webp|gif|png))"
)


async def references(db):
    result = set()
    # Protect historical avatars and unattached uploads as well as messages.
    for model in (MediaFile, MediaBlob, UserAvatar, ChatAvatar, CustomEmoji):
        column = model.file_location if model is CustomEmoji else model.path
        async for path in await db.stream_scalars(select(column)):
            # An old deployment can have different absolute media paths.
            # Ignore a candidate if even its filename is present in any table.
            result.add(Path(path).name)
    return result


def files(root):
    def fail(error):
        raise error

    for folder, dirs, names in os.walk(root, followlinks=False, onerror=fail):
        directory = Path(folder)
        dirs[:] = [n for n in dirs if not (directory / n).is_symlink()]
        for name in names:
            p = directory / name
            info = p.lstat()
            if stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
                yield p, info


def audit(root: Path, known: set[str], action: str = "report", now: int | None = None):
    if action not in {"report", "quarantine", "purge", "restore"}:
        raise ValueError("Unknown action")
    if (
        not root.is_dir()
        or root.is_symlink()
        or root.resolve() == Path(root.resolve().anchor)
    ):
        raise ValueError("Invalid MEDIA_DIR")
    root = root.resolve()
    now = int(time.time()) if now is None else now
    entries = []
    for path, info in files(root):
        relative = path.relative_to(root)
        batch = None
        if relative.parts[0] == TRASH:
            if len(relative.parts) < 3 or not re.fullmatch(
                r"[0-9]{10}", relative.parts[1]
            ):
                continue
            batch = int(relative.parts[1])
            relative = Path(*relative.parts[2:])
        if not MANAGED.fullmatch(relative.as_posix()):
            continue
        if batch is None:
            if path.name in known or now - info.st_mtime < DAY:
                continue
            operation = "quarantine"
        elif action == "restore" or path.name in known:
            operation = "restore"
        elif now - batch >= 7 * DAY:
            operation = "purge"
        else:
            continue
        if action not in ("report", operation):
            continue
        if action != "report":
            current = path.lstat()
            if (
                path.resolve() != path
                or not os.path.samestat(info, current)
                or info.st_mtime_ns != current.st_mtime_ns
                or current.st_nlink != 1
            ):
                raise RuntimeError(f"File changed while scanning: {relative}")
            if action == "purge":
                path.unlink()
            else:
                target = (
                    root / relative
                    if action == "restore"
                    else root / TRASH / str(now) / relative
                )
                if target.resolve() != target:
                    raise RuntimeError("Unexpected symbolic link")
                target.parent.mkdir(parents=True, exist_ok=True)
                # Atomic no-overwrite operation, even if a concurrent restore wins.
                os.link(path, target, follow_symlinks=False)
                path.unlink()
        entries.append((operation, path.relative_to(root).as_posix(), info.st_size))
    return entries


async def run(action: str):
    async with AsyncSessionLocal.begin() as db:
        # Same lock as scheduled TTL/quota cleanup. No disk changes on a DB error.
        locked = await db.scalar(select(func.pg_try_advisory_xact_lock(0x4D534743)))
        if not locked:
            raise RuntimeError("Уже идёт очистка медиа")
        known = await references(db)
        entries = await asyncio.to_thread(
            audit, Path(settings.MEDIA_DIR), known, action
        )
    for operation, name, size in entries:
        print(operation, size, name, sep="\t")
    print(action, "files", len(entries), "bytes", sum(e[2] for e in entries))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group()
    for flag in ("quarantine", "purge", "restore"):
        options.add_argument(
            "--" + flag, dest="action", action="store_const", const=flag
        )
    asyncio.run(run(parser.parse_args().action or "report"))
