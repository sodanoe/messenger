"""Bounded, read-only filesystem discovery shared with media maintenance.

Names are server-generated and never returned to the administrative API.
This scan is a snapshot, not an authorization to remove any file.
"""
from dataclasses import dataclass
import os
from pathlib import Path
import re
import stat
import time


DAY = 86400
TRASH = ".orphaned"
MANAGED = re.compile(
    r"(?:(?:(?:blobs/)?[0-9]{4}/[0-9]{2}/[0-9]{2}|avatars/(?:users|chats))/[a-f0-9]{32}\.(?:jpg|jpeg|webp|gif|png|heic|heif|bin)"
    r"|emojis/\w{1,30}_[0-9a-f]{8}\.(?:jpg|webp|gif|png))"
)

MAX_ENTRIES = 10000
MAX_CANDIDATES = 1000
SCAN_SECONDS = 1.5


@dataclass(frozen=True)
class Candidate:
    relative: Path
    size: int
    batch: int | None


@dataclass(frozen=True)
class Discovery:
    examined: int
    partial: bool
    now: int
    candidates: list[Candidate]


def _managed_parts(relative: Path) -> tuple[Path, int | None] | None:
    parts = relative.parts
    if not parts:
        return None
    if parts[0] != TRASH:
        return relative, None
    if len(parts) < 3 or not re.fullmatch(r"[0-9]{10}", parts[1]):
        return None
    return Path(*parts[2:]), int(parts[1])


def _possible_directory(relative: Path) -> bool:
    parts = relative.parts
    if not parts:
        return True
    if parts[0] == TRASH:
        if len(parts) == 1:
            return True
        if not re.fullmatch(r"[0-9]{10}", parts[1]):
            return False
        parts = parts[2:]
        if not parts:
            return True
    if parts[0] == "avatars":
        return len(parts) == 1 or len(parts) == 2 and parts[1] in ("users", "chats")
    if parts[0] == "emojis":
        return len(parts) == 1
    if parts[0] == "blobs":
        parts = parts[1:]
        if not parts:
            return True
    return len(parts) <= 3 and all(
        re.fullmatch(r"[0-9]{4}" if i == 0 else r"[0-9]{2}", part)
        for i, part in enumerate(parts)
    )


def discover(
    root: Path, *, max_entries: int = MAX_ENTRIES,
    max_candidates: int = MAX_CANDIDATES, seconds: float = SCAN_SECONDS,
    now: int | None = None,
) -> Discovery:
    if not root.is_dir() or root.is_symlink() or root.resolve() == Path(root.resolve().anchor):
        raise ValueError("Invalid media directory")
    now = int(time.time()) if now is None else now
    deadline = time.monotonic() + seconds
    examined, partial = 0, False
    result: list[Candidate] = []
    stack = []

    def open_directory(path: str | Path, relative: Path, parent_fd=None):
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent_fd)
        try:
            iterator = os.scandir(fd)
        except BaseException:
            os.close(fd)
            raise
        stack.append((fd, iterator, relative))

    def close_directory():
        fd, iterator, _ = stack.pop()
        iterator.close()
        os.close(fd)

    open_directory(root.resolve(), Path())
    try:
        # Descriptor-relative traversal never follows a directory symlink.
        # scandir streams entries rather than allocating an entire large dir.
        while stack:
            if examined >= max_entries or len(result) >= max_candidates or time.monotonic() >= deadline:
                partial = True
                break
            fd, iterator, folder = stack[-1]
            try:
                entry = next(iterator)
            except StopIteration:
                close_directory()
                continue
            examined += 1
            relative = folder / entry.name
            try:
                if entry.is_dir(follow_symlinks=False):
                    if _possible_directory(relative):
                        open_directory(entry.name, relative, fd)
                    continue
                managed = _managed_parts(relative)
                if managed is None or not MANAGED.fullmatch(managed[0].as_posix()):
                    continue
                info = entry.stat(follow_symlinks=False)
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                    continue
                if managed[1] is None and now - info.st_mtime < DAY:
                    continue
                result.append(Candidate(relative, info.st_size, managed[1]))
            except FileNotFoundError:
                # A concurrent cleanup changed the snapshot; report partial.
                partial = True
    finally:
        while stack:
            close_directory()
    return Discovery(examined, partial, now, result)


def summarize(discovery: Discovery, known: set[str]) -> dict[str, int | bool]:
    buckets = {name: [0, 0] for name in ("orphan", "quarantine", "purge_eligible", "quarantine_referenced")}
    def add(bucket, size):
        buckets[bucket][0] += 1
        buckets[bucket][1] += size
    for candidate in discovery.candidates:
        referenced = candidate.relative.name in known
        if candidate.batch is None:
            if not referenced:
                add("orphan", candidate.size)
        else:
            add("quarantine", candidate.size)
            if referenced:
                add("quarantine_referenced", candidate.size)
            elif discovery.now - candidate.batch >= 7 * DAY:
                add("purge_eligible", candidate.size)
    result: dict[str, int | bool] = {"scanned_entries": discovery.examined, "partial": discovery.partial}
    for bucket, (count, size) in buckets.items():
        result[f"{bucket}_files"] = count
        result[f"{bucket}_bytes"] = size
    return result
