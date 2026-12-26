"""Bounded local-only realtime recovery and ACL baseline for two API workers.

Writer API + witness use worker 1; real Chromium receiver uses worker 2.
Separate runner-owned proxies isolate the latter's Redis and browser transport.
No production mode, direct Redis publish, mocked app API, or Streams.
"""
from __future__ import annotations

import argparse
import asyncio
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import inspect
import json
import math
import os
from pathlib import Path
import random
import re
import secrets
from time import monotonic, monotonic_ns, sleep
from urllib.parse import urlparse
from uuid import UUID

from tests.local.guard import require_local_qa


class BaselineError(RuntimeError):
    """Fixed diagnostic message, never raw request/response/frame contents."""


ROUNDS = (1, 3, 5)
HEALTHY_SAMPLES = (3, 10, 15)
RECOVERY_GOAL_MS = 3000
WAIT_SECONDS = 20
CHANNEL = "ws:events:v2"
MARKER = "rt50 fixture"


def demand(condition, label):
    if not condition:
        raise BaselineError(label)


def elapsed(start, end):
    return round(max(0, end - start) / 1e6, 3)


def timings(values):
    demand(bool(values) and all(type(v) in (float, int) and math.isfinite(v) and v >= 0 for v in values),
           "Invalid timing samples")
    ordered = sorted(values)

    def percentile(q):
        return round(ordered[max(0, math.ceil(len(ordered) * q) - 1)], 3)

    return {"samples": len(ordered), "p50_ms": percentile(.5), "p95_ms": percentile(.95),
            "min_ms": round(ordered[0], 3), "max_ms": round(ordered[-1], 3)}


def recovery_summary(samples):
    # Observed p95 for a small synthetic sample, not a population confidence bound.
    summary = timings(samples)
    return {**summary, "goal_ms": RECOVERY_GOAL_MS, "sample_meets_goal": summary["p95_ms"] <= RECOVERY_GOAL_MS}


def local_port(value, scheme, path, *, reserved=()):
    try:
        parts = urlparse(value)
        port = parts.port
    except ValueError:
        raise BaselineError("Invalid local realtime endpoint") from None
    demand(parts.scheme == scheme and parts.hostname == "127.0.0.1" and port and port >= 1024
           and port not in reserved and parts.path == path and not parts.username and not parts.password
           and not parts.query and not parts.fragment, "Refusing non-disposable realtime endpoint")
    return port


def require_realtime(env):
    require_local_qa(env)
    demand(env.get("MESSENGER_REALTIME_BASELINE") == "1"
           and all(re.fullmatch(r"[a-f0-9]{64}", env.get(k, "")) for k in (
               "MESSENGER_QA_DB_CONTAINER", "MESSENGER_QA_REDIS_CONTAINER")),
           "Use guarded realtime-baseline runner profile")
    extra = [
        local_port(env.get("WEB_URL", ""), "http", "", reserved=(5173, 8000, 8001)),
        local_port(env.get("MESSENGER_QA_TOXI_URL", ""), "http", "", reserved=(8474,)),
        local_port(env.get("MESSENGER_RT_RECEIVER_REDIS_URL", ""), "redis", "/0", reserved=(6379,)),
        local_port(env.get("MESSENGER_RT_BROWSER_API_URL", ""), "http", "/api/v1", reserved=(8000,8001)),
    ]
    ordinary = [urlparse(env[key]).port for key in ("BASE_URL","SECOND_BASE_URL","REDIS_URL","DATABASE_URL")]
    demand(len(set(extra + ordinary)) == len(extra + ordinary), "Realtime endpoints must be isolated")


def verify_topology(proxies, env):
    """Permit only the two exact receiver proxies created by this invocation."""
    def listen(key):
        return f"127.0.0.1:{urlparse(env[key]).port}"

    for name in ("redis", "redis_receiver", "receiver_api"):
        demand(isinstance(proxies.get(name), dict), "Runner-owned proxy missing")
        demand(proxies[name].get("enabled") is True, "Proxy not initially enabled")
    redis_upstream = proxies["redis"].get("upstream", "")
    demand(re.fullmatch(r"127\.0\.0\.1:[0-9]+", redis_upstream) is not None, "Refusing remote Redis upstream")
    upstream_port = int(redis_upstream.split(":")[1])
    demand(1024 <= upstream_port <= 65535 and upstream_port != 6379, "Refusing default Redis upstream")
    demand(proxies["redis"].get("listen") == listen("REDIS_URL")
           and proxies["redis_receiver"].get("listen") == listen("MESSENGER_RT_RECEIVER_REDIS_URL")
           and proxies["redis_receiver"].get("upstream") == redis_upstream
           and proxies["receiver_api"].get("listen") == listen("MESSENGER_RT_BROWSER_API_URL")
           and proxies["receiver_api"].get("upstream") == listen("SECOND_BASE_URL"),
           "Receiver proxy topology mismatch")


class Proxies:
    def __init__(self, client, env):
        self.client = client
        response = client.get("/proxies")
        demand(response.status_code == 200, "Cannot verify local proxy topology")
        verify_topology(response.json(), env)

    def set(self, name, enabled):
        demand(name in ("redis_receiver","receiver_api") and type(enabled) is bool,
               "Refusing unrelated proxy change")
        result = self.client.post(f"/proxies/{name}", json={"enabled": enabled})
        demand(result.status_code == 200 and result.json().get("enabled") is enabled,
               "Proxy did not confirm desired state")
        return monotonic_ns()

    @contextmanager
    def disconnected(self, name):
        restored = False
        self.set(name, False)

        def restore():
            nonlocal restored
            demand(not restored, "Proxy restored twice")
            at = self.set(name, True)
            restored = True
            return at

        try:
            yield restore
        finally:
            if not restored:
                restore()


class Api:
    def __init__(self, client, rng):
        self.client = client
        self.rng = rng

    def request(self, method, path, user=None, *, status=200, label="API", **options):
        headers = {"Authorization": f"Bearer {user['token']}"} if user else {}
        response = self.client.request(method,path,headers=headers,**options)
        demand(response.status_code == status, f"Unexpected response status: {label}")
        return response.json() if status in (200,201) and response.content else None

    def accounts(self):
        admin = {"token": self.request("POST","/auth/login",label="admin login",json={
            "username":os.environ["ADMIN_USERNAME"],"password":os.environ["ADMIN_PASSWORD"],
        })["access_token"]}
        result = {}
        for role in ("owner","outsider","healthy","redis_gap","reconnect","reorder","membership","session","outage"):
            code = self.request("POST","/auth/invite",admin,label="invite")["code"]
            password = secrets.token_hex(18)
            name = f"rt50_{role}"
            token = self.request("POST","/auth/register",label="register",json={
                "username":name,"password":password,"invite_code":code,
            })["access_token"]
            user = {"token":token,"password":password,"name":name}
            user["id"] = self.request("GET","/users/me",user,label="profile")["id"]
            result[role] = user
        return result

    def group(self, owner, member, name):
        return self.request("POST","/chats/group",owner,status=201,label="create group",
                            json={"name":name,"member_ids":[member["id"]]})["id"]

    def send(self, owner, chat, content, *, thread=None):
        body = {"content":content,"client_id":str(UUID(int=self.rng.getrandbits(128),version=4))}
        if thread:
            body["thread_root_id"] = thread
        started = monotonic_ns()
        result = self.request("POST",f"/chats/{chat}/messages",owner,status=201,label="send",json=body)
        acknowledged = monotonic_ns()
        demand(type(result.get("id")) is int and result["chat_id"] == chat,"Bad committed message response")
        return result["id"],started,acknowledged

    def edit(self, owner, chat, mid, content):
        self.request("PUT",f"/chats/{chat}/messages/{mid}",owner,label="edit",json={"new_content":content})

    def react(self, owner, chat, mid):
        self.request("POST",f"/chats/{chat}/messages/{mid}/reactions",owner,status=201,
                     label="react",json={"emoji":"👍"})

    def delete(self, owner, chat, mid):
        self.request("DELETE",f"/chats/{chat}/messages/{mid}",owner,status=204,label="delete")

    def history(self, user, chat):
        return self.request("GET",f"/chats/{chat}/messages",user,label="history",
                            params={"mark_read":False,"limit":100})

    def denied(self, user, chat, root):
        for method,path,options in (
            ("GET",f"/chats/{chat}/messages",{"params":{"mark_read":False}}),
            ("GET",f"/chats/{chat}/changes",{"params":{"after":0}}),
            ("GET",f"/chats/{chat}/threads/{root}/messages",{}),
            ("POST","/search/messages",{"json":{"chat_id":chat,"q":MARKER}}),
        ):
            self.request(method,path,user,status=403,label="membership denial",**options)
        return 4


def wait_predicate(check, label, timeout=WAIT_SECONDS, pump=None):
    until = monotonic()+timeout
    while monotonic()<until:
        if check():
            return monotonic_ns()
        if pump:
            pump(50)
        else:
            sleep(.05)
    raise BaselineError(label)


def actual_frame(raw):
    from app.schemas.ws import server_event_adapter

    message = json.loads(raw)
    server_event_adapter.validate_python(message)
    return message


def event_key(message):
    return (message.get("type"),message.get("chat_id"),message.get("id",message.get("message_id")))


@contextmanager
def device(api, user):
    """Read real, versioned WS messages; synthetic ticket stays in memory."""
    from websockets.sync.client import connect

    ticket=api.request("POST","/auth/ws/ticket",user,label="WS ticket")["ticket"]
    url=str(api.client.base_url).rstrip("/").replace("http://","ws://",1)+"/ws?ticket="+ticket
    opt={"proxy":None} if "proxy" in inspect.signature(connect).parameters else {}
    with connect(url,open_timeout=5,close_timeout=2,max_queue=64,**opt) as socket:
        socket.send("ping:sync")
        await_events(socket,{("pong",None,None)},timeout=5)
        yield socket


def await_events(socket, expected, *, timeout=10):
    counts=Counter()
    deadline=monotonic()+timeout
    while not expected.issubset(counts):
        remaining=deadline-monotonic()
        demand(remaining>0,"Committed event missing from healthy worker")
        try:
            counts[event_key(actual_frame(socket.recv(timeout=remaining)))]+=1
        except TimeoutError:
            raise BaselineError("Committed event missing from healthy worker") from None
    # Bounded negative window for duplicate broadcasts after final expected frame.
    until=monotonic()+.15
    while monotonic()<until:
        try:
            counts[event_key(actual_frame(socket.recv(timeout=max(.001,until-monotonic()))))]+=1
        except TimeoutError:
            break
    demand(all(counts[k]==1 for k in expected),"Duplicate healthy worker event")
    return counts


def observe_absence(socket, key, *, seconds=.7):
    from websockets.exceptions import ConnectionClosed

    deadline=monotonic()+seconds
    while monotonic()<deadline:
        try:
            message=actual_frame(socket.recv(timeout=max(.001,deadline-monotonic())))
        except (TimeoutError,ConnectionClosed):
            return True
        if event_key(message)==key:
            return False
    return True


class FramePlan:
    """Pure bounded reordering of actual captured frames for one synthetic row."""
    def __init__(self):
        self.message_id=None
        self.duplicate_marker=None
        self.duplicate_id=None
        self.creation=None
        self.edit=None
        self.reaction_seen=False
        self.delivered=[]
        self.duplicate_count=0
        self.stale_replay_count=0

    def route(self, raw):
        frame=json.loads(raw)
        kind=frame.get("type")
        mid=frame.get("message_id")
        if kind=="new_message" and self.duplicate_marker is not None and frame.get("content")==self.duplicate_marker:
            demand(self.creation is None,"Unexpected repeated source creation")
            self.creation=raw
            self.duplicate_id=frame["id"]
            self.duplicate_count+=1
            return [raw,raw]
        if kind=="message_deleted" and self.creation is not None and mid==self.duplicate_id:
            saved,self.creation=self.creation,None
            self.stale_replay_count+=1
            return [raw,saved]
        if self.message_id is not None and mid==self.message_id:
            if kind=="message_edited":
                demand(self.edit is None and kind not in self.delivered,"Unexpected repeated edit frame")
                if not self.reaction_seen:
                    self.edit=raw
                    return []
                self.delivered.append(kind)
            elif kind=="reaction_update":
                demand(not self.reaction_seen,"Unexpected repeated reaction frame")
                self.reaction_seen=True
                self.delivered.append(kind)
                if self.edit is not None:
                    saved,self.edit=self.edit,None
                    self.delivered.append("message_edited")
                    return [raw,saved]
        return [raw]


def install_frame_plan(page, plan, origin):
    def intercept(route):
        parts=urlparse(route.url)
        demand(parts.scheme=="ws" and parts.hostname=="127.0.0.1"
               and parts.port==urlparse(origin).port and parts.path=="/api/v1/ws",
               "Unexpected WS route")
        server=route.connect_to_server()

        def inbound(raw):
            actual_frame(raw)
            for message in plan.route(raw):
                route.send(message)

        server.on_message(inbound)

    page.route_web_socket("**/api/v1/ws?*",intercept)


def visible(locator,label,*,timeout=WAIT_SECONDS*1000):
    from playwright.sync_api import expect

    try:
        expect(locator).to_be_visible(timeout=timeout)
    except AssertionError:
        raise BaselineError(label) from None
    demand(locator.count()==1,f"Duplicate visible DOM row: {label}")
    return monotonic_ns()


def absent(locator,label,*,timeout=WAIT_SECONDS*1000):
    from playwright.sync_api import expect

    try:
        expect(locator).to_have_count(0,timeout=timeout)
    except AssertionError:
        raise BaselineError(label) from None
    return monotonic_ns()


class Receiver:
    def __init__(self,browser,user,origin,*,plan=None):
        self.context=browser.new_context(viewport={"width":1280,"height":800})
        self.page=self.context.new_page()
        self.page.set_default_timeout(12000)
        self.errors=[]
        self.connected=0
        self.closed=0
        self.received_new_ids=set()
        self.origin=origin

        def no_external(route):
            candidate=urlparse(route.request.url)
            if candidate.scheme=="http" and candidate.hostname=="127.0.0.1" and candidate.port==urlparse(origin).port:
                route.continue_()
            else:
                route.abort()

        self.context.route("**/*",no_external)
        self.page.on("pageerror",lambda _error:self.errors.append("pageerror"))

        def websocket(sock):
            self.connected+=1

            def closed(*_):
                self.closed+=1

            def received(raw):
                message=json.loads(raw)
                kind,_,mid=event_key(message)
                if kind=="new_message":
                    self.received_new_ids.add(mid)

            sock.on("close",closed)
            sock.on("framereceived",received)

        self.page.on("websocket",websocket)
        if plan:
            install_frame_plan(self.page,plan,origin)
        try:
            self.page.goto(origin,wait_until="domcontentloaded")
            self.page.get_by_placeholder("admin").fill(user["name"])
            self.page.locator('input[type="password"]').fill(user["password"])
            self.page.get_by_text("Войти",exact=True).click()
            visible(self.page.get_by_title("Профиль",exact=True),"Receiver login failed")
            wait_predicate(lambda:self.connected>0,"Receiver WS not opened",pump=self.page.wait_for_timeout)
        except BaseException:
            self.context.close()
            raise

    def row(self,mid):
        return self.page.locator(f'[data-message-scroll] [data-msg-id="{mid}"]')

    def thread_row(self,mid):
        return self.page.locator(f'[data-thread-message-id="{mid}"]')

    def group(self,name):
        self.page.locator("aside").get_by_text(name,exact=True).click(timeout=15000)

    def check_errors(self):
        demand(not self.errors,"Receiver browser page error")

    def close(self):
        self.context.close()


def prepare(api,owner,member,receiver,name):
    chat=api.group(owner,member,name)
    root=api.send(owner,chat,f"{MARKER} root {name}")[0]
    edited=api.send(owner,chat,f"{MARKER} edit-before {name}")[0]
    deleted=api.send(owner,chat,f"{MARKER} delete {name}")[0]
    receiver.group(name)
    for mid in (root,edited,deleted):
        visible(receiver.row(mid),"Initial timeline message missing")
    row=receiver.row(root)
    row.hover()
    row.get_by_title("Ответить в треде",exact=True).click()
    visible(receiver.thread_row(root),"Initial thread root missing")
    baseline=api.history(member,chat)["sync_cursor"]
    demand(type(baseline) is int and baseline>0,"Initial change cursor missing")
    return chat,root,edited,deleted,baseline


def mutate(api,owner,member,chat,root,edited,deleted,label):
    new,start,ack=api.send(owner,chat,f"{MARKER} new {label}")
    api.edit(owner,chat,edited,f"{MARKER} edit-after {label}")
    api.react(owner,chat,edited)
    api.delete(owner,chat,deleted)
    reply,_,_=api.send(owner,chat,f"@{member['name']} {MARKER} mention {label}",thread=root)
    return {"new":new,"reply":reply,"edited":edited,"deleted":deleted,"start":start,"ack":ack}


def assert_committed(api,owner,member,chat,root,cursor,updates,label):
    history=api.history(member,chat)["messages"]
    ids=[row["id"] for row in history]
    demand(len(ids)==len(set(ids)) and updates["new"] in ids and updates["deleted"] not in ids,
           "History loss, duplicate or deleted row")
    changes=api.request("GET",f"/chats/{chat}/changes",member,label="reconciliation",
                        params={"after":cursor})
    demand(changes["has_more"] is False,"Unexpected bounded fixture pagination")
    altered={row["id"]:row for row in changes["messages"]}
    demand(len(altered)==len(changes["messages"])
           and {updates["new"],updates["edited"],updates["reply"]}.issubset(altered)
           and updates["deleted"] in changes["deleted_ids"] and updates["deleted"] not in altered,
           "Committed reconciliation loss or duplicate")
    demand(altered[updates["edited"]]["content"]==f"{MARKER} edit-after {label}"
           and any(r["emoji"]=="👍" and r["user_id"]==owner["id"] for r in altered[updates["edited"]]["reactions"])
           and altered[updates["reply"]]["thread_root_id"]==root
           and any(item["user_id"]==member["id"] for item in altered[updates["reply"]].get("mentions",[])),
           "Committed edit, reaction, thread or mention mismatch")
    thread=api.request("GET",f"/chats/{chat}/threads/{root}/messages",member,label="thread verification")
    demand(sum(row["id"]==updates["reply"] for row in thread["messages"])==1,"Thread loss or duplicate")
    mentions=api.request("GET","/mentions/",member,label="mention inbox")
    demand(sum(row["message_id"]==updates["reply"] and row["chat_id"]==chat
               for row in mentions["mentions"])==1,"Mention inbox loss or duplicate")


def convergence(receiver,updates,label):
    first=visible(receiver.row(updates["new"]),"New committed timeline message not visible")
    visible(receiver.row(updates["edited"]).get_by_text(f"{MARKER} edit-after {label}",exact=True),
            "Edited text not reconciled")
    visible(receiver.row(updates["edited"]).get_by_title("Добавить реакцию 👍",exact=True),
            "Reaction not reconciled")
    absent(receiver.row(updates["deleted"]),"Deleted row survived reconciliation")
    visible(receiver.thread_row(updates["reply"]),"Thread reply not reconciled")
    visible(receiver.thread_row(updates["reply"]).locator('[data-mention]'),"Thread mention not highlighted")
    absent(receiver.row(updates["reply"]),"Thread reply leaked into main timeline")
    demand(receiver.row(updates["new"]).count()==1 and receiver.thread_row(updates["reply"]).count()==1,
           "Duplicate visible message after sync")
    receiver.check_errors()
    return first,monotonic_ns()


def subscriber_count(redis):
    result=redis.pubsub_numsub(CHANNEL)
    demand(len(result)==1 and result[0][0]==CHANNEL,"Unexpected Redis subscriber counter")
    return int(result[0][1])


def fault_round(api,writer,member,receiver,proxies,redis,kind,index,outsider):
    label=f"{kind}-{index}"
    chat,root,edited,deleted,cursor=prepare(api,writer,member,receiver,f"rt50 {label}")
    healthy_read=receiver.closed
    with device(api,member) as witness:
        demand(subscriber_count(redis)==2,"Expected two independently subscribed API workers")
        proxy="redis_receiver" if kind in ("redis_gap","redis_outage") else "receiver_api"
        with proxies.disconnected(proxy) as restore:
            if kind in ("redis_gap","redis_outage"):
                wait_predicate(lambda:subscriber_count(redis)==1,"Receiver subscriber did not disconnect",
                               timeout=8,pump=receiver.page.wait_for_timeout)
            else:
                wait_predicate(lambda:receiver.closed>healthy_read,"Receiver transport did not disconnect",
                               timeout=8,pump=receiver.page.wait_for_timeout)
            updates=mutate(api,writer,member,chat,root,edited,deleted,label)
            expected={("new_message",chat,updates["new"]),("message_edited",chat,edited),
                      ("reaction_update",chat,edited),("message_deleted",chat,deleted),
                      ("new_message",chat,updates["reply"])}
            await_events(witness,expected)
            # Writer and its other member device are healthy while receiver
            # has demonstrably lost subscription/transport. No synthetic wait
            # for a 60-second periodic refresh.
            receiver.page.wait_for_timeout(120)
            demand(receiver.row(updates["new"]).count()==0,"Receiver did not miss the test event")
            if kind=="redis_outage":
                # Wait for the real browser heartbeat to detect inaccessible
                # Redis authorization on the established, otherwise valid socket.
                wait_predicate(lambda:receiver.closed>healthy_read,
                               "Established receiver did not close during authorization outage",
                               timeout=38,pump=receiver.page.wait_for_timeout)
                demand(updates["new"] not in receiver.received_new_ids,
                       "New frame delivered while receiver Redis inaccessible")
                demand(receiver.row(updates["new"]).count()==0,"Unexpected DOM during outage")
            restored=restore()
        subscription_metrics = {}
        if kind in ("redis_gap","redis_outage"):
            # Observe the actual subscriber-count recovery independently of DOM
            # waits. Polling is illustrative (up to ~50 ms + Redis round trip),
            # and subscription count is not the exact resync-hint send time.
            with ThreadPoolExecutor(max_workers=1) as observer:
                subscribed = observer.submit(wait_predicate, lambda:subscriber_count(redis)==2,
                                             "Receiver Redis subscription not restored", timeout=20)
                first,converged=convergence(receiver,updates,label)
                subscribed_at=subscribed.result()
            subscription_metrics={
                "restore_to_subscriber_count_recovered_ms":elapsed(restored,subscribed_at),
                "subscriber_count_recovered_to_first_visible_ms":elapsed(subscribed_at,first),
                "subscriber_count_recovered_to_converged_ms":elapsed(subscribed_at,converged),
                "subscriber_count_observation_before_first_visible":subscribed_at<=first,
            }
        else:
            first,converged=convergence(receiver,updates,label)
        assert_committed(api,writer,member,chat,root,cursor,updates,label)
        denials=api.denied(outsider,chat,root)
        receiver.page.locator('section[aria-label="Треды"]').get_by_label("Закрыть треды").click()
    return {"request_start_to_first_visible_ms":elapsed(updates["start"],first),
            "ack_to_first_visible_ms":elapsed(updates["ack"],first),
            "restore_to_first_visible_ms":elapsed(restored,first),
            "restore_to_converged_ms":elapsed(restored,converged),
            "committed_mutations":5,"healthy_worker_events":5,
            "acl_denials":denials,"receiver_gap_confirmed":True,
            "history_and_dom_dedup":True,"delete_thread_mention_verified":True,
            **subscription_metrics,
            **({"established_receiver_closed_during_outage": True, "new_frame_absent_during_outage": True}
               if kind=="redis_outage" else {})}


def healthy(api,writer,member,receiver,outsider,samples):
    chat=api.group(writer,member,"rt50 healthy")
    root=api.send(writer,chat,f"{MARKER} healthy root")[0]
    receiver.group("rt50 healthy")
    visible(receiver.row(root),"Healthy initial row missing")
    ack_times,start_times=[],[]
    with device(api,member) as witness:
        for index in range(samples):
            mid,start,ack=api.send(writer,chat,f"{MARKER} healthy {index}")
            observed=visible(receiver.row(mid),"Cross-worker new message not visible")
            await_events(witness,{("new_message",chat,mid)})
            ack_times.append(elapsed(ack,observed))
            start_times.append(elapsed(start,observed))
    rows=api.history(member,chat)["messages"]
    demand(len(rows)==samples+1 and len({row["id"] for row in rows})==samples+1,
           "Healthy committed messages lost or duplicated")
    receiver.check_errors()
    return {"ack_to_first_visible":timings(ack_times),"request_start_to_first_visible":timings(start_times),
            "acl_denials":api.denied(outsider,chat,root),"cross_worker_deliveries":samples,
            "history_and_dom_dedup":True}


def reorder(api,writer,member,receiver,plan,outsider):
    chat=api.group(writer,member,"rt50 reorder")
    editable=api.send(writer,chat,f"{MARKER} reorder original")[0]
    receiver.group("rt50 reorder")
    visible(receiver.row(editable),"Reorder initial message missing")
    plan.message_id=editable
    changed=f"{MARKER} reordered text"
    api.edit(writer,chat,editable,changed)
    api.react(writer,chat,editable)
    observed=monotonic_ns()
    visible(receiver.row(editable).get_by_text(changed,exact=True),"Reordered edit missing")
    visible(receiver.row(editable).get_by_title("Добавить реакцию 👍",exact=True),"Reordered reaction missing")
    demand(plan.delivered==["reaction_update","message_edited"],"Actual inverse frame order not verified")
    converged=monotonic_ns()
    plan.duplicate_marker=f"{MARKER} duplicate frame"
    duplicate,_,_=api.send(writer,chat,plan.duplicate_marker)
    visible(receiver.row(duplicate),"Duplicated frame message missing")
    receiver.page.wait_for_timeout(120)
    demand(plan.duplicate_count==1 and receiver.row(duplicate).count()==1,"Duplicate frame was not deduplicated")
    api.delete(writer,chat,duplicate)
    absent(receiver.row(duplicate),"Stale creation resurrected deleted row")
    receiver.page.wait_for_timeout(120)
    demand(plan.stale_replay_count==1 and receiver.row(duplicate).count()==0,"Stale frame survived deletion")
    rows=api.history(member,chat)["messages"]
    demand(len(rows)==1 and rows[0]["id"]==editable and rows[0]["content"]==changed
           and any(r["emoji"]=="👍" for r in rows[0]["reactions"]),"Reordered DOM differs from committed history")
    receiver.check_errors()
    return {"reaction_before_edit":True,"duplicate_injection":1,"stale_creation_after_delete":1,
            "ack_to_reordered_converged_ms":elapsed(observed,converged),
            "history_and_dom_dedup":True,"acl_denials":api.denied(outsider,chat,editable)}


def membership_revocation(api,second,owner,member,receiver,proxies,redis,outsider):
    chat=api.group(owner,member,"rt50 membership")
    root=api.send(owner,chat,f"{MARKER} membership old")[0]
    receiver.group("rt50 membership")
    visible(receiver.row(root),"Membership initial row missing")
    with device(api,member) as witness:
        with proxies.disconnected("redis_receiver") as restore:
            wait_predicate(lambda:subscriber_count(redis)==1,"Membership gap not established",
                           timeout=8,pump=receiver.page.wait_for_timeout)
            api.request("DELETE",f"/chats/{chat}/members/{member['id']}",owner,status=204,label="member removal")
            await_events(witness,{("member_removed",chat,None)})
            denials=api.denied(member,chat,root)
            post,_,_=api.send(owner,chat,f"{MARKER} membership revoked content")
            demand(observe_absence(witness,("new_message",chat,post)),"Revoked member received event on healthy worker")
            demand(receiver.row(post).count()==0,"Revoked member received browser content while isolated")
            restored=restore()
        absent(receiver.row(root),"Revoked membership cache did not clear")
        absent(receiver.page.locator("aside").get_by_text("rt50 membership",exact=True),"Revoked group remained in sidebar")
        cleared=monotonic_ns()
        absent(receiver.row(post),"Post-revocation message appeared in browser")
        denials+=second.denied(member,chat,root)+api.denied(outsider,chat,root)
        receiver.check_errors()
    return {"restore_to_membership_clear_ms":elapsed(restored,cleared),
            "acl_denials":denials,"post_revocation_dom_absent":True,"post_revocation_witness_absent":True}


def session_revocation(api,second,owner,member,proxies,redis):
    """Test a disconnected subscriber missing a synthetic session-revoke signal."""
    from app.core.jwt import decode_access_token
    from websockets.exceptions import ConnectionClosed

    chat=api.group(owner,member,"rt50 session")
    api.send(owner,chat,f"{MARKER} session old")
    victim_token=api.request("POST","/auth/login",label="synthetic victim login",
                            json={"username":member["name"],"password":member["password"]})["access_token"]
    uid,sid=decode_access_token(victim_token)
    demand(uid==member["id"],"Unexpected synthetic session identity")
    victim={"token":victim_token}
    with device(second,victim) as socket:
        with proxies.disconnected("redis_receiver") as restore:
            wait_predicate(lambda:subscriber_count(redis)==1,"Session gap not established",timeout=8)
            api.request("DELETE",f"/auth/sessions/{sid}",member,status=204,label="revoke synthetic session")
            api.request("GET","/users/me",victim,status=401,label="revoked session HTTP")
            api.request("POST","/auth/ws/ticket",victim,status=401,label="revoked session ticket")
            restored=restore()
        wait_predicate(lambda:subscriber_count(redis)==2,"Session receiver subscriber recovery missing",timeout=15)
        # Passive (no heartbeat) client after subscriber recovery. Its session
        # must not receive new private data even if it missed the revoke event.
        post,_,_=api.send(owner,chat,f"{MARKER} session revoked synthetic marker")
        hidden=observe_absence(socket,("new_message",chat,post),seconds=2)
        second.request("GET","/users/me",victim,status=401,label="revoked session receiver HTTP")
        ticket_denials=3
        closed_before_ping = socket.close_code is not None
        # A forced heartbeat is a separate eventual-enforcement check; it does not
        # excuse unauthorized pre-heartbeat frames or measure natural heartbeat latency.
        closed=False
        try:
            socket.send("ping:sync")
            deadline=monotonic()+5
            while monotonic()<deadline:
                try:
                    message=actual_frame(socket.recv(timeout=max(.001,deadline-monotonic())))
                    hidden=hidden and event_key(message)!=("new_message",chat,post)
                except ConnectionClosed:
                    closed=True
                    break
                except TimeoutError:
                    break
        except ConnectionClosed:
            closed=True
    return {"post_revocation_frame_absent":hidden,"revoked_socket_closed_after_explicit_ping":closed,
            "revoked_socket_closed_before_explicit_ping":closed_before_ping,
            "close_code":socket.close_code,
            "http_or_ticket_denials":ticket_denials,"restore_to_test_end_ms":elapsed(restored,monotonic_ns()),
            "security_pass":hidden and closed and closed_before_ping}


async def verify_fresh():
    from app.core.database import engine
    from tests.local.postgres_baseline import verify_fresh_database

    try:
        return await verify_fresh_database(engine)
    finally:
        await engine.dispose()


def run_baseline(report_path,rounds,healthy_samples,seed):
    require_realtime(os.environ)
    import httpx
    import redis as redis_module
    from playwright.sync_api import sync_playwright

    demand(report_path.name=="realtime-baseline.json" and report_path.parent.is_dir() and not report_path.exists(),
           "Refusing invalid or existing diagnostic report")
    report={"format":1,"seed":seed,"rounds":rounds,"healthy_samples":healthy_samples,
            "scope":"synthetic two-worker Chromium/WS/Redis baseline",
            "timing_note":"HTTP ack-to-observed DOM is not the exact database commit timestamp; DOM polling adds observation delay. Redis subscription count is independently polled at 50 ms intervals, not the exact resync hint time; a subscription observation after DOM is clamped to 0 for subsequent duration.",
            "scenarios":{}}
    failures=[]
    rng=random.Random(seed)
    origin=os.environ["WEB_URL"]

    def record(label,operation):
        print(f"Measuring {label}",flush=True)
        try:
            result=operation()
            report["scenarios"][label]={"status":"pass",**result}
            if result.get("security_pass") is False:
                report["scenarios"][label]["status"]="failed"
                failures.append(label)
        except BaselineError as error:
            report["scenarios"][label]={"status":"failed","check":str(error)}
            failures.append(label)
        except Exception as error:
            # Browser/SQL/HTTP/socket exceptions can include tokens or frames.
            report["scenarios"][label]={"status":"failed","error_type":type(error).__name__}
            failures.append(label)

    def with_receiver(browser,user,operation,plan=None):
        receiver=Receiver(browser,user,origin,plan=plan)
        try:
            return operation(receiver)
        finally:
            receiver.close()

    try:
        report["postgres_version_num"]=asyncio.run(verify_fresh())
        with (
            httpx.Client(base_url=os.environ["BASE_URL"],timeout=15,trust_env=False) as writer_client,
            httpx.Client(base_url=os.environ["SECOND_BASE_URL"],timeout=15,trust_env=False) as second_client,
            httpx.Client(base_url=os.environ["MESSENGER_QA_TOXI_URL"],timeout=5,trust_env=False) as control,
            redis_module.Redis.from_url(os.environ["REDIS_URL"],decode_responses=True,
                                        socket_timeout=2,socket_connect_timeout=2) as redis,
            sync_playwright() as pw,
        ):
            proxies=Proxies(control,os.environ)
            demand(subscriber_count(redis)==2,"Expected two idle workers before fixture creation")
            api=Api(writer_client,rng)
            second=Api(second_client,rng)
            users=api.accounts()
            owner,outsider=users["owner"],users["outsider"]
            browser=pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
            try:
                record("healthy",lambda:with_receiver(browser,users["healthy"],
                       lambda receiver:healthy(api,owner,users["healthy"],receiver,outsider,healthy_samples)))

                for kind in ("redis_gap","reconnect"):
                    member=users[kind]

                    def measure(receiver):
                        rows=[]
                        for index in range(rounds):
                            rows.append(fault_round(api,owner,member,receiver,proxies,redis,kind,index,outsider))
                        return {"rounds":rows,
                                "restore_to_first_visible":timings([row["restore_to_first_visible_ms"] for row in rows]),
                                "restore_to_converged":recovery_summary([row["restore_to_converged_ms"] for row in rows]),
                                **({metric.removesuffix("_ms"):timings([row[metric] for row in rows])
                                    for metric in ("restore_to_subscriber_count_recovered_ms",
                                                   "subscriber_count_recovered_to_first_visible_ms",
                                                   "subscriber_count_recovered_to_converged_ms")}
                                   if kind=="redis_gap" else {})}

                    record(kind,lambda:with_receiver(browser,member,measure))

                record("established_redis_outage",lambda:with_receiver(browser,users["outage"],
                       lambda receiver:fault_round(api,owner,users["outage"],receiver,proxies,redis,
                                                   "redis_outage",0,outsider)))

                plan=FramePlan()
                record("out_of_order",lambda:with_receiver(browser,users["reorder"],
                       lambda receiver:reorder(api,owner,users["reorder"],receiver,plan,outsider),plan=plan))
                record("membership_revocation",lambda:with_receiver(browser,users["membership"],
                       lambda receiver:membership_revocation(api,second,owner,users["membership"],receiver,proxies,redis,outsider)))
            finally:
                browser.close()

            record("session_revocation",lambda:session_revocation(api,second,owner,users["session"],proxies,redis))
    except BaselineError as error:
        report["setup_failure"]=str(error)
        failures.append("setup")
    except Exception as error:
        report["setup_failure_type"]=type(error).__name__
        failures.append("setup")
    finally:
        report["correctness_pass"]=not failures
        report["failures"]=failures
        # Metrics only. Never persist URLs, IDs, synthetic usernames, JWT,
        # request bodies, DOM, console messages or raw WebSocket frames.
        with report_path.open("x",encoding="utf-8") as file:
            json.dump(report,file,indent=2,allow_nan=False)
            file.write("\n")
    for label,data in report["scenarios"].items():
        print(f"{data['status'].upper()}: {label}",flush=True)
    demand(not failures,"Realtime baseline correctness check failed; see redacted report")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds",type=int,choices=ROUNDS,required=True)
    parser.add_argument("--healthy-samples",type=int,choices=HEALTHY_SAMPLES,required=True)
    parser.add_argument("--report",type=Path,required=True)
    args=parser.parse_args()
    try:
        seed=int(os.environ["MESSENGER_QA_SEED"])
        demand(0<=seed<2**64,"Invalid seed")
        run_baseline(args.report,args.rounds,args.healthy_samples,seed)
    except BaselineError as error:
        print(f"Realtime baseline failed: {error}",flush=True)
        raise SystemExit(1) from None
    except Exception as error:
        print(f"Realtime baseline failed ({type(error).__name__})",flush=True)
        raise SystemExit(1) from None


if __name__=="__main__":
    main()
