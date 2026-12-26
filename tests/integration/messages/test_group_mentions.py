"""Send-time audience, personal delivery, and shared abuse limits."""

import os
import time
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import httpx
import pytest

from tests.support.api import auth, create_channel, send_message
from tests.support.realtime import open_device, until_event


def inbox(client, reader):
    return [item['message_id'] for item in client.get('/mentions/', headers=auth(reader)).raise_for_status().json()['mentions']]


def group_path(client, owner, *members):
    chat = client.post('/chats/group', headers=auth(owner), json={
        'name': 'Group pings', 'member_ids': [member['id'] for member in members],
    }).raise_for_status().json()
    return f'/chats/{chat["id"]}'


@pytest.fixture
def second_api():
    if not os.getenv('SECOND_BASE_URL'):
        pytest.skip('Set SECOND_BASE_URL to another worker using the same DB and Redis')
    with httpx.Client(base_url=os.environ['SECOND_BASE_URL'], timeout=10) as other:
        yield other


def test_channel_acl_snapshot_blocks_and_edits(client, make_user):
    owner, peer, blocker, blocked, newcomer = [make_user() for _ in range(5)]
    admin = auth(owner)
    cid = create_channel(client, admin, 'gm-' + uuid4().hex[:12])['id']
    path = f'/chats/{cid}'
    url = path + '/messages'
    try:
        for member in (peer, blocker, blocked):
            client.post(f'/channels/{cid}/join', headers=auth(member)).raise_for_status()
        client.post(f'/users/{owner["id"]}/block', headers=auth(blocker)).raise_for_status()
        client.post(f'/users/{blocked["id"]}/block', headers=admin).raise_for_status()
        suggestions = path + '/mentionable?include_groups=true'
        assert client.get(suggestions, headers=auth(newcomer)).status_code == 403
        assert not any(item.get('group') for item in client.get(suggestions, headers=auth(peer)).raise_for_status().json())
        assert {item['token'] for item in client.get(suggestions, headers=admin).raise_for_status().json()} == {
            '@channel', '@here', '@' + peer['username'],
        }
        for denied in (peer, newcomer):
            assert client.post(url, headers=auth(denied), json={'content': '@channel'}).status_code == 403
        assert client.post(url, headers=admin, json={'content': '@channel @here'}).status_code == 400
        text = f'@channel @channel @{newcomer["username"]} @{blocker["username"]}'
        sent = send_message(client, (url, admin), content=text)
        assert sent['group_mention'] == 'channel' and not sent.get('mentions') and 'group_mentioned' not in sent
        mid = sent['id']
        assert inbox(client, peer) == [mid]
        assert all(not inbox(client, reader) for reader in (owner, blocker, blocked, newcomer))
        client.post(f'/channels/{cid}/join', headers=auth(newcomer)).raise_for_status()
        client.delete(f'/users/{owner["id"]}/block', headers=auth(blocker)).raise_for_status()
        client.delete(f'/users/{blocked["id"]}/block', headers=admin).raise_for_status()
        edit = url + f'/{mid}'
        client.put(edit, headers=admin, json={'new_content': text + ' edit'}).raise_for_status()
        assert all(not inbox(client, reader) for reader in (blocker, blocked, newcomer))
        client.delete(f'/channels/{cid}/membership', headers=auth(peer)).raise_for_status()
        client.post(f'/channels/{cid}/join', headers=auth(peer)).raise_for_status()
        assert not inbox(client, peer)
        client.put(edit, headers=admin, json={'new_content': 'removed'}).raise_for_status()
        assert client.put(edit, headers=admin, json={'new_content': '@channel'}).status_code == 400
        client.patch(path + '/archive', headers=admin, json={'archived': True}).raise_for_status()
        assert client.post(url, headers=admin, json={'content': '@here'}).status_code == 409
    finally:
        client.patch(path + '/archive', headers=admin, json={'archived': False}).raise_for_status()
        client.delete(path, headers=admin).raise_for_status()


def test_here_two_workers_private_delivery_and_retry(client, second_api, make_user, redis_client):
    owner, peer, offline, blocker = [make_user() for _ in range(4)]
    admin = auth(owner)
    path = group_path(client, owner, peer, offline, blocker)
    url = path + '/messages'
    stale = f'ws:online:{offline["id"]}'
    redis_client.zadd(stale, {'expired': int(time.time()) - 10})
    try:
        client.post(f'/users/{owner["id"]}/block', headers=auth(blocker)).raise_for_status()
        with (open_device(second_api, auth(peer)) as online, open_device(client, admin) as sender,
              open_device(second_api, auth(blocker)) as excluded):
            for device in (online, sender, excluded):
                device.send('ping:sync')
                until_event(device, 'pong')
            body = {'content': '@here', 'client_id': str(uuid4())}
            sent = send_message(client, (url, admin), **body)
            assert sent['group_mention'] == 'here' and 'group_mentioned' not in sent and not sent.get('mentions')
            mid = sent['id']
            for device in (online, sender, excluded):
                event = until_event(device, 'new_message')
                assert event['id'] == mid and event['group_mention'] == 'here' and not event.get('mentions')
                assert event.get('group_mentioned', False) is (device is online)
            assert inbox(client, peer) == [mid]
            assert all(not inbox(client, user) for user in (owner, offline, blocker))
            with open_device(second_api, auth(offline)) as late:
                late.send('ping:sync')
                until_event(late, 'pong')
                assert send_message(second_api, (url, admin), **body)['deduplicated']
                assert second_api.post(url, headers=admin, json={**body, 'content': '@channel'}).status_code == 409
                edit = url + f'/{mid}'
                client.put(edit, headers=admin, json={'new_content': '@here updated'}).raise_for_status()
                assert not until_event(online, 'message_edited').get('new_mention_user_ids')
                assert not inbox(client, offline)
                history = client.get(url + '?mark_read=false', headers=admin).raise_for_status().json()['messages']
                assert history[0]['group_mention'] == 'here' and 'group_mentioned' not in history[0]
                client.put(edit, headers=admin, json={'new_content': 'done'}).raise_for_status()
                assert until_event(online, 'message_edited')['group_mention'] is None
                assert not inbox(client, peer)
                marker = send_message(client, (url, admin), content='next')
                assert until_event(online, 'new_message')['id'] == marker['id']
    finally:
        redis_client.delete(stale)
        client.delete(path, headers=admin).raise_for_status()


def test_concurrent_admin_limits_shared_between_workers(client, second_api, make_user):
    owner, peer = make_user(), make_user()
    path = group_path(client, owner, peer)
    admin = auth(owner)
    try:
        client.patch(path + f'/members/{peer["id"]}/role', headers=admin, json={'role': 'admin'}).raise_for_status()
        with ThreadPoolExecutor(2) as pool:
            attempts = [pool.submit(api.post, path + '/messages', headers=auth(user), json={'content': token})
                        for api, user, token in ((client, owner, '@channel'), (second_api, peer, '@here'))]
            accepted, denied = sorted((attempt.result() for attempt in attempts), key=lambda response: response.status_code)
        assert accepted.status_code == 201 and denied.status_code == 429
        assert 1 <= int(denied.headers['Retry-After']) <= 60
        assert len(client.get(path + '/messages', headers=admin).raise_for_status().json()['messages']) == 1
        for index in range(3):
            other = group_path(client, owner, peer)
            try:
                result = second_api.post(other + '/messages', headers=admin, json={'content': '@channel'})
                assert result.status_code == (201 if index < 2 else 429)
            finally:
                client.delete(other, headers=admin).raise_for_status()
    finally:
        client.delete(path, headers=admin).raise_for_status()


def test_thread_opt_out_deduplication_and_direct(client, make_user):
    owner, peer, follower = [make_user() for _ in range(3)]
    admin = auth(owner)
    path = group_path(client, owner, peer, follower)
    url = path + '/messages'
    try:
        root = send_message(client, (url, admin), content='root')['id']
        thread = path + f'/threads/{root}'
        client.patch(thread + '/follow', headers=auth(peer), json={'following': False}).raise_for_status()
        sent = send_message(client, (url, admin), content=f'@channel @{peer["username"]}', thread_root_id=root)
        for reader in (peer, follower):
            assert inbox(client, reader) == [sent['id']]
            view = client.get(thread + '/messages', headers=auth(reader)).raise_for_status().json()
            assert view['following'] is (reader is follower)
        client.delete(url + f'/{sent["id"]}', headers=admin).raise_for_status()
        assert not inbox(client, peer) and not inbox(client, follower)
        client.post('/contacts', headers=admin, json={'username': peer['username']}).raise_for_status()
        direct = client.post('/chats/direct', headers=admin, json={'user_id': peer['id']}).raise_for_status().json()['id']
        dm = send_message(client, (f'/chats/{direct}/messages', admin), content='@channel @here')
        assert not dm.get('group_mention') and not inbox(client, peer)
    finally:
        client.delete(path, headers=admin).raise_for_status()


def test_here_presence_failure_never_broadcasts(client, make_user, redis_client):
    owner, peer = make_user(), make_user()
    path = group_path(client, owner, peer)
    key = f'ws:online:{peer["id"]}'
    try:
        redis_client.set(key, 'invalid-lease', ex=30)
        failed = client.post(path + '/messages', headers=auth(owner), json={'content': '@here'})
        assert failed.status_code == 503
        assert not inbox(client, peer)
        assert not client.get(path + '/messages', headers=auth(owner)).raise_for_status().json()['messages']
    finally:
        redis_client.delete(key)
        client.delete(path, headers=auth(owner)).raise_for_status()


def test_inactive_recipient_and_bot_sender(client, make_user, admin_token):
    admin = auth(admin_token)
    owner, peer = make_user(), make_user()
    base = str(client.base_url).rstrip('/')
    v1 = base if base.endswith('/api/v1') else base + '/api/v1'
    bot = client.post(v1 + '/admin/bots', headers=admin, json={'username': 'bot_' + uuid4().hex[:12]}).raise_for_status().json()
    bot_path = v1 + f'/admin/bots/{bot["id"]}'
    path = group_path(client, owner, bot, peer)
    activation = f'/admin/users/{peer["id"]}/active'
    try:
        token = client.post(bot_path + '/tokens', headers=admin, json={
            'name': 'Mention QA', 'scopes': ['messages:write'], 'ttl_days': 1,
        }).raise_for_status().json()['token']
        response = client.post(v1 + '/bot' + path + '/messages', headers=auth(token), json={
            'content': '@channel', 'client_id': str(uuid4()),
        })
        assert response.status_code == 403
        client.patch(activation, headers=admin, json={'active': False}).raise_for_status()
        send_message(client, (path + '/messages', auth(owner)), content='@channel')
        client.patch(activation, headers=admin, json={'active': True}).raise_for_status()
        peer['token'] = client.post('/auth/login', json={
            'username': peer['username'], 'password': peer['password'],
        }).raise_for_status().json()['access_token']
        assert not inbox(client, peer)
    finally:
        client.patch(activation, headers=admin, json={'active': True}).raise_for_status()
        client.delete(path, headers=auth(owner)).raise_for_status()
        client.patch(bot_path + '/active', headers=admin, json={'active': False}).raise_for_status()
