"""Bounded healthy cross-worker fanout, only under an isolated local runner."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import json
import os
import random
import secrets
from time import monotonic, monotonic_ns

import httpx

from tests.local.realtime_baseline import Api, actual_frame, device, elapsed, event_key, timings


def test_egress_twelve_receivers_five_events(local_client, local_admin, local_users):
    owner = local_users["owner"]
    api = Api(local_client, random.Random(53))
    members = []
    admin = {"token": local_admin}
    for _ in range(12):
        code = api.request("POST", "/auth/invite", admin, label="synthetic invite")["code"]
        token = api.request("POST", "/auth/register", label="synthetic register", json={
            "username": "qa_fanout_" + secrets.token_hex(5),
            "password": secrets.token_hex(18), "invite_code": code,
        })["access_token"]
        user = {"token": token}
        user["id"] = api.request("GET", "/users/me", user, label="synthetic profile")["id"]
        members.append(user)
    cid = api.request("POST", "/chats/group", owner, status=201, label="fanout group", json={
        "name": "Synthetic fanout", "member_ids": [user["id"] for user in members],
    })["id"]
    with httpx.Client(base_url=os.environ["SECOND_BASE_URL"], timeout=10, trust_env=False) as client, ExitStack() as stack:
        second = Api(client, random.Random(53))
        sockets = [stack.enter_context(device(api if i % 2 else second, u)) for i, u in enumerate(members)]

        def receive(socket):
            records = {}
            deadline = monotonic() + 10
            while len(records) < 5:
                assert monotonic() < deadline, "Cross-worker fanout timeout"
                message = actual_frame(socket.recv(timeout=max(.001, deadline-monotonic())))
                kind, chat, mid = event_key(message)
                if kind == "new_message" and chat == cid:
                    assert mid not in records, "Duplicate cross-worker frame"
                    records[mid] = monotonic_ns()
            try:
                # No additional committed frame should be delivered in the bounded window.
                until = monotonic() + .15
                while monotonic() < until:
                    message = actual_frame(socket.recv(timeout=max(.001, until-monotonic())))
                    kind, chat, mid = event_key(message)
                    assert not (kind == "new_message" and chat == cid), "Unexpected duplicate frame"
            except TimeoutError:
                pass
            return records

        with ThreadPoolExecutor(max_workers=12) as pool:
            futures = [pool.submit(receive, socket) for socket in sockets]
            sent = {}
            for i in range(5):
                mid, start, ack = api.send(owner, cid, f"Synthetic burst {i}")
                sent[mid] = (start, ack)
            observed = [f.result(timeout=15) for f in futures]
        start_latency = []
        ack_latency = []
        for rows in observed:
            assert set(rows) == set(sent), "Cross-worker fanout missing committed event"
            for mid, when in rows.items():
                start, ack = sent[mid]
                start_latency.append(elapsed(start, when))
                ack_latency.append(max(0, round((when - ack) / 1e6, 3)))
        print(json.dumps({"clients": len(sockets), "committed": len(sent), "observed": len(start_latency),
                          "request_start_to_ws": timings(start_latency), "ack_to_ws_nonnegative": timings(ack_latency)}))
