"""Stream media and allowlisted persistent Redis data for a self-host backup.

This never copies authentication/session keys or extracts links/special files.
The restore caller must target a fresh isolated stack.
"""

import argparse
import asyncio
import json
import os
import re
import shutil
import sys
import tarfile
from pathlib import Path, PurePosixPath

PROFILE_KEY = re.compile(r"profile:status:[1-9][0-9]*\Z")
READ_KEY = re.compile(r"chat:reads:[1-9][0-9]*\Z")
SETTINGS_KEYS = {"admin:media:quality", "admin:media:max_size", "admin:media:colors", "admin:media:max_upload_mb"}
FIELDS = re.compile(r"(?:start|[1-9][0-9]*)\Z")
DIGITS = re.compile(r"[0-9]+\Z")


def validate_state(state):
    if not isinstance(state, dict):
        raise ValueError("Invalid Redis backup")
    for key, value in state.items():
        if PROFILE_KEY.fullmatch(key):
            if not isinstance(value, str) or len(value) > 160:
                raise ValueError("Invalid profile status")
        elif key in SETTINGS_KEYS:
            if not isinstance(value, str) or not DIGITS.fullmatch(value):
                raise ValueError("Invalid media setting")
            if key == "admin:media:max_upload_mb" and (len(value) > 9 or int(value) < 1):
                raise ValueError("Invalid upload limit")
        elif READ_KEY.fullmatch(key):
            if not isinstance(value, dict) or not value or any(
                not FIELDS.fullmatch(field) or not isinstance(position, str)
                or not DIGITS.fullmatch(position)
                for field, position in value.items()
            ):
                raise ValueError("Invalid group read state")
        else:
            raise ValueError("Unexpected Redis key; sessions may not be restored")
    return state


async def redis_state(restore: bool):
    from app.core.redis_client import close_redis, get_redis

    redis = get_redis()
    try:
        if restore:
            state = validate_state(json.load(sys.stdin))
            if await redis.dbsize():
                raise RuntimeError("Restore requires empty Redis")
            pipe = redis.pipeline(transaction=True)
            for key, value in state.items():
                if isinstance(value, dict):
                    pipe.hset(key, mapping=value)
                else:
                    pipe.set(key, value)
            await pipe.execute()
        else:
            state = {}
            for pattern in ("profile:status:*", "chat:reads:*", "admin:media:*"):
                async for key in redis.scan_iter(match=pattern):
                    if READ_KEY.fullmatch(key):
                        value = await redis.hgetall(key)
                        if value:
                            state[key] = value
                    elif PROFILE_KEY.fullmatch(key) or key in SETTINGS_KEYS:
                        value = await redis.get(key)
                        if value is not None:
                            state[key] = value
            json.dump(validate_state(state), sys.stdout, ensure_ascii=False)
            sys.stdout.write("\n")
    finally:
        await close_redis()


def safe_member(member: tarfile.TarInfo) -> tarfile.TarInfo:
    path = PurePosixPath(member.name)
    if path.is_absolute() or ".." in path.parts or not (member.isdir() or member.isfile()):
        raise ValueError("Invalid media archive entry (link, special file or unsafe path)")
    return member


def media_state(root: Path, restore: bool, stream):
    if restore:
        if not root.is_dir() or any(root.iterdir()):
            raise RuntimeError("Restore requires an empty media directory")
        with tarfile.open(fileobj=stream, mode="r|gz") as archive:
            root = root.resolve()
            for info in archive:
                member = safe_member(info)
                target = root.joinpath(*PurePosixPath(member.name).parts)
                if not target.resolve().is_relative_to(root):
                    raise ValueError("Invalid media archive path")
                if member.isdir():
                    target.mkdir(parents=True, exist_ok=True, mode=0o700)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                # Explicit streaming extraction is compatible with older QA
                # Python versions and never applies archive ownership/modes.
                with archive.extractfile(member) as source, os.fdopen(
                    os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb"
                ) as destination:
                    shutil.copyfileobj(source, destination)
    else:
        if not root.is_dir():
            raise RuntimeError("Media directory is missing")
        with tarfile.open(fileobj=stream, mode="w|gz") as archive:
            archive.add(root, arcname=".", filter=safe_member)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("export-media", "restore-media", "export-redis", "restore-redis"))
    mode = parser.parse_args().mode
    if mode.endswith("redis"):
        asyncio.run(redis_state(mode.startswith("restore")))
    else:
        from app.core.config import settings

        restore = mode.startswith("restore")
        media_state(Path(settings.MEDIA_DIR), restore, sys.stdin.buffer if restore else sys.stdout.buffer)


if __name__ == "__main__":
    main()
