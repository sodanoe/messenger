"""Bound real rich history/threads/changes memory under maximum-size documents."""
import json
import os
from pathlib import Path
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import httpx

from app.schemas.rich import RichDocument, canonical_rich_bytes
from tests.local.guard import require_local_qa
from tests.support.realtime import open_device, until_event


def make_large_doc(username):
    runs = [
        {"text": "x", "marks": [{"type": "link", "href": "https://example.invalid/" + "a" * 1900 + str(i)}]}
        for i in range(94)
    ]
    runs.append({"text": " " + ("@" + username + " ") * 256, "marks": []})
    document = RichDocument.model_validate({"blocks": [{"type": "paragraph", "runs": runs}]})
    size = len(canonical_rich_bytes(document))
    assert 180 * 1024 < size <= 192 * 1024, size
    return document.model_dump(mode="json", exclude_none=True), size


def test_large_rich_pages_and_resources(local_client, local_users):
    require_local_qa(os.environ)
    owner, peer = local_users["owner"], local_users["member"]
    a, b = owner["headers"], peer["headers"]
    doc, doc_bytes = make_large_doc(peer["username"])
    pids = [int(value) for value in os.environ["MESSENGER_QA_API_PIDS"].split(",")]
    samples = []
    stopping = threading.Event()

    def sample():
        while not stopping.is_set():
            values = []
            for pid in pids:
                text = Path(f"/proc/{pid}/status").read_text()
                values.append(int(next(line.split()[1] for line in text.splitlines() if line.startswith("VmRSS:"))))
            samples.append(values)
            stopping.wait(.03)

    sampler = threading.Thread(target=sample, daemon=True)
    sampler.start()
    group = local_client.post("/chats/group", headers=a, json={
        "name": "rich max page synthetic", "member_ids": [peer["id"]],
    }).raise_for_status().json()
    path = f"/chats/{group['id']}"
    other = httpx.Client(base_url=os.environ["SECOND_BASE_URL"], timeout=20, trust_env=False)
    roots, messages = [], set()
    sizes = []

    def send(api=local_client, **extra):
        item = api.post(path + "/messages/rich", headers=a, json={
            "content_format": "rich-v1", "rich_content": doc, "client_id": str(uuid4()), **extra,
        }).raise_for_status().json()
        assert item["rich_content"] == doc and len(item["rich_mentions"]) == 256
        messages.add(item["id"])
        return item["id"]

    def fetch(api, suffix, **params):
        response = api.get(path + suffix, headers=b, params=params).raise_for_status()
        sizes.append(len(response.content))
        return response.json()

    try:
        # Seed 100 roots with maximal rich replies via the real writer,
        # alternating workers; include version/ID order inversions.
        for index in range(100):
            api = other if index % 2 else local_client
            root = send(api)
            roots.append(root)
            send(api, thread_root_id=root)
        for _ in range(9):
            send(thread_root_id=roots[0])
        deleted = send()
        local_client.delete(path + f"/messages/{deleted}", headers=a).raise_for_status()
        messages.remove(deleted)
        # A later edit/reaction moves an old ID's delivery version to the tail.
        local_client.post(path + f"/messages/{roots[1]}/reactions", headers=b, json={"emoji": "👍"}).raise_for_status()

        # Concurrent first pages on two actual workers. Never decode >8 docs
        # on one page, and the rich response byte volume stays bounded.
        queries = [
            (local_client, "/threads/", {"limit": 100}),
            (other, "/messages", {"limit": 100, "mark_read": False}),
            (local_client, "/changes", {"after": 0, "limit": 100}),
            (other, f"/threads/{roots[0]}/messages", {"limit": 100}),
            (other, "/threads/", {"limit": 100}),
            (local_client, "/messages", {"limit": 100, "mark_read": False}),
        ]
        before_read = samples[-1].copy()
        started = time.monotonic()
        with ThreadPoolExecutor(6) as pool:
            jobs = [pool.submit(fetch, api, suffix, **params) for api, suffix, params in queries]
            pages = [job.result() for job in jobs]
        concurrent_seconds = time.monotonic() - started
        assert len(pages[0]["threads"]) == 4 and pages[0]["next_cursor"]
        assert len(pages[1]["messages"]) == 8 and pages[1]["next_cursor"]
        assert len(pages[2]["messages"]) <= 8 and pages[2]["has_more"]
        assert len(pages[3]["messages"]) == 7 and pages[3]["next_cursor"]

        # Every cursor advances in its own ordering. A short page is not EOF.
        seen_roots, cursor = [], None
        while True:
            page = fetch(local_client, "/threads/", limit=100, **({"cursor": cursor} if cursor else {}))
            assert 0 < len(page["threads"]) <= 4
            seen_roots.extend(item["root_id"] for item in page["threads"])
            next_cursor = page["next_cursor"]
            if next_cursor is None:
                break
            assert next_cursor == seen_roots[-1] and (cursor is None or next_cursor < cursor)
            cursor = next_cursor
        assert seen_roots == sorted(roots, reverse=True)

        seen, cursor = [], None
        while True:
            page = fetch(other, "/messages", limit=100, mark_read=False, **({"cursor": cursor} if cursor else {}))
            assert 0 < len(page["messages"]) <= 8
            seen.extend(item["id"] for item in page["messages"])
            next_cursor = page["next_cursor"]
            if next_cursor is None:
                break
            assert next_cursor == seen[-1] and (cursor is None or next_cursor < cursor)
            cursor = next_cursor
        assert seen == sorted(messages, reverse=True)

        changed, deleted_ids, after, through = [], [], 0, None
        while True:
            page = fetch(local_client, "/changes", limit=100, after=after, **({"through": through} if through else {}))
            through = page["through"]
            assert len(page["messages"]) <= 8 and page["sync_cursor"] > after
            assert page["sync_cursor"] <= through
            changed.extend(item["id"] for item in page["messages"])
            deleted_ids.extend(page["deleted_ids"])
            after = page["sync_cursor"]
            if not page["has_more"]:
                break
        assert set(changed) == messages and len(changed) == len(messages) and deleted_ids == [deleted]
        assert after == through
        assert changed != sorted(changed), "delivery ordering fixture did not invert message IDs"

        thread_seen, cursor = [], None
        while True:
            page = fetch(other, f"/threads/{roots[0]}/messages", limit=100, **({"cursor": cursor} if cursor else {}))
            assert page["root"]["id"] == roots[0] and len(page["messages"]) <= 7
            thread_seen.extend(item["id"] for item in page["messages"])
            cursor = page["next_cursor"]
            if cursor is None:
                break
        assert len(thread_seen) == len(set(thread_seen)) == 10

        # Actual legacy-only control must not have a new short page cap.
        old = local_client.post("/chats/group", headers=a, json={
            "name": "legacy page control", "member_ids": [peer["id"]],
        }).raise_for_status().json()["id"]
        old_path = f"/chats/{old}"
        try:
            for index in range(20):
                mid = local_client.post(old_path + "/messages", headers=a, json={"content": f"legacy {index}"}).raise_for_status().json()["id"]
                local_client.post(old_path + "/messages", headers=a, json={"content":"reply", "thread_root_id":mid}).raise_for_status()
            old_threads = local_client.get(old_path + "/threads/", headers=b, params={"limit":100}).raise_for_status().json()
            old_history = local_client.get(old_path + "/messages", headers=b, params={"limit":100,"mark_read":False}).raise_for_status().json()
            assert len(old_threads["threads"]) == 20 and old_threads["next_cursor"] is None
            assert len(old_history["messages"]) == 40 and old_history["next_cursor"] is None
            assert all("content_format" not in item for item in old_history["messages"])
        finally:
            local_client.delete(old_path, headers=a).raise_for_status()
        peaks = [max(sample[index] for sample in samples) for index in range(len(pids))]
        peak_total = max(sum(sample) for sample in samples)
        assert max(sizes) < 3 * 1024 * 1024 and peak_total < 768 * 1024
        print("RICH_RESOURCE_GATE " + json.dumps({
            "canonical_bytes": doc_bytes, "seeded_rich_documents": len(messages) + 1,
            "concurrent_requests": 6, "concurrent_seconds": round(concurrent_seconds, 3),
            "before_read_rss_kib": before_read, "peak_worker_rss_kib": peaks,
            "peak_total_worker_rss_kib": peak_total, "response_max_bytes": max(sizes),
            "legacy_control_threads": 20, "legacy_control_messages": 40,
        }, sort_keys=True))
    finally:
        stopping.set()
        sampler.join(2)
        other.close()
        local_client.delete(path, headers=a).raise_for_status()


def test_rich_offline_replay_multiple_chunks_and_reconnect(local_client, local_users):
    require_local_qa(os.environ)
    owner, peer = local_users["owner"], local_users["outsider"]
    a, b = owner["headers"], peer["headers"]
    cid = local_client.post("/chats/group", headers=a, json={"name": "rich replay chunks", "member_ids": [peer["id"]]}).raise_for_status().json()["id"]
    path = f"/chats/{cid}"
    try:
        doc = {"blocks": [{"type": "paragraph", "runs": [{"text": "x"*256, "marks": [{"type": "bold"}]}]}]}
        ids = []
        for _ in range(17):
            sent = local_client.post(path + "/messages/rich", headers=a, json={
                "content_format": "rich-v1", "rich_content": doc, "client_id": str(uuid4()),
            }).raise_for_status().json()
            ids.append(sent["id"])
        with open_device(local_client, b) as device:
            observed = [until_event(device, "new_message")["id"] for _ in ids]
        assert observed == ids
        # Presence cleanup is asynchronous; wait for its exact disposable key
        # rather than racing the next offline sends after socket close.
        from redis import Redis
        with Redis.from_url(os.environ["REDIS_URL"], decode_responses=True) as redis:
            deadline = time.monotonic() + 5
            while redis.exists(f"ws:online:{peer['id']}") and time.monotonic() < deadline:
                time.sleep(.025)
            assert not redis.exists(f"ws:online:{peer['id']}")
        more = []
        for _ in range(12):
            sent = local_client.post(path + "/messages/rich", headers=a, json={
                "content_format": "rich-v1", "rich_content": doc, "client_id": str(uuid4()),
            }).raise_for_status().json()
            more.append(sent["id"])
        with open_device(local_client, b) as device:
            until_event(device, "new_message")
        # A reconnect/durable pull recovers all IDs even if the socket closed
        # while the popped replay tail was in flight.
        changed, after, through = set(), 0, None
        while True:
            params = {"after":after,"limit":100, **({"through":through} if through else {})}
            page = local_client.get(path + "/changes",headers=b,params=params).raise_for_status().json()
            through = page["through"]
            changed.update(item["id"] for item in page["messages"])
            after = page["sync_cursor"]
            if not page["has_more"]:
                break
        assert changed == set(ids + more)
    finally:
        local_client.delete(path,headers=a).raise_for_status()
