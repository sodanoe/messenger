"""Reproducible, narrowly scoped resilience for disposable Python QA."""
from collections import defaultdict
from dataclasses import dataclass
import hashlib
import random
from urllib.parse import urlparse

import httpx

# Only these tests have fresh, generated accounts and no shared product state.
# Do not apply a blanket retry to security, quota, race or performance tests.
RETRY_CASES = {
    "integration/media_files/test_attachments.py::test_private_file_upload_download_reply_thread_and_revoke",
    "integration/media_files/test_attachments.py::test_reused_attachment_survives_until_last_chat_or_message_deleted",
    "integration/identity/test_password_recovery.py::test_private_recovery_notification_and_cancellation",
}
TIMEOUTS = (httpx.ConnectTimeout, httpx.ReadTimeout)

# Restrict shuffling to audited, independent cases. Tests involving shared
# counters, migration chains, timing and global settings retain their order.
INDEPENDENT_UNIT_MODULES = {
    "test_attachments.py", "test_mentions.py", "test_media_policy.py",
    "test_search.py", "test_session_metadata.py", "test_seeded_data.py",
}
INDEPENDENT_INTEGRATION_MODULES = {
    "integration/conversations/test_chat_favorites.py",
    "integration/messages/test_saved_messages.py",
    "integration/media_files/test_attachments.py",
}


def disposable_stack(env) -> bool:
    """Never enable automatic repetitions against default or remote endpoints."""
    try:
        for key, scheme, reserved in (
            ("BASE_URL", "http", {80, 443, 8000, 8001}),
            ("REDIS_URL", "redis", {6379}),
        ):
            url = urlparse(env.get(key, ""))
            if (url.scheme != scheme or url.hostname not in {"127.0.0.1", "localhost"}
                    or url.port is None or url.port < 1024 or url.port in reserved):
                return False
        second = env.get("SECOND_BASE_URL")
        if second:
            url = urlparse(second)
            if (url.scheme != "http" or url.hostname not in {"127.0.0.1", "localhost"}
                    or url.port is None or url.port < 1024 or url.port in {8000, 8001}):
                return False
    except ValueError:
        return False
    return True


def case_rng(seed: int, nodeid: str) -> random.Random:
    digest = hashlib.sha256(f"{seed}:{nodeid}".encode()).digest()
    return random.Random(int.from_bytes(digest, "big"))


def shuffle_independent(items, relative_path, seed: int) -> None:
    """Shuffle audited unit slots and independent integration cases in-module."""
    groups = defaultdict(list)
    for index, item in enumerate(items):
        path = relative_path(item)
        if path.startswith("unit/") and path.rsplit("/", 1)[-1] in INDEPENDENT_UNIT_MODULES:
            groups["unit"].append(index)
        elif path in INDEPENDENT_INTEGRATION_MODULES:
            groups[path].append(index)
    for group, indexes in groups.items():
        subset = [items[index] for index in indexes]
        case_rng(seed, group).shuffle(subset)
        for index, item in zip(indexes, subset, strict=True):
            items[index] = item


@dataclass
class RetryAttempt:
    """Plugin condition: a transport timeout and successful teardown, nothing else."""
    transient: bool = False
    clean_teardown: bool = False

    def observe(self, phase: str, failed: bool, error: BaseException | None) -> None:
        if phase == "setup":
            self.transient = False
            self.clean_teardown = False
        if phase in {"setup", "call"} and failed:
            self.transient = isinstance(error, TIMEOUTS)
        if phase == "teardown":
            self.clean_teardown = not failed

    def __bool__(self) -> bool:
        return self.transient and self.clean_teardown
