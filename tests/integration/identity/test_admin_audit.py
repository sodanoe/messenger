"""Audit access, cursor stability, redaction and no-op retries through the public API."""
from datetime import datetime, timedelta
from uuid import uuid4

from tests.support.api import ADMIN_PASSWORD, auth


def page(client, headers, **params):
    response = client.get('/admin/audit', headers=headers, params=params).raise_for_status()
    assert response.headers['cache-control'] == 'private, no-store'
    return response.json()


def test_audit_owner_only_and_idempotent_transitions(client, admin_token, make_user):
    owner = auth(admin_token)
    delegate = make_user()
    actor = auth(delegate)
    role = f"/admin/users/{delegate['id']}/role"
    primary = client.get('/users/me', headers=owner).raise_for_status().json()['id']
    assert client.get('/admin/audit').status_code == 401
    assert client.get('/admin/audit', headers=actor).status_code == 403
    for method in ('POST', 'PATCH', 'PUT', 'DELETE'):
        assert client.request(method, '/admin/audit', headers=owner).status_code == 405
    for params in ({'limit': 0}, {'limit': 101}, {'cursor': 0}, {'cursor': 2**31}):
        assert client.get('/admin/audit', headers=owner, params=params).status_code == 422
    for _ in range(2):
        client.patch(role, headers=owner, json={'role': 'admin'}).raise_for_status()
    try:
        assert client.get('/admin/audit', headers=actor).status_code == 403
        invite = client.post('/admin/invites', headers=actor, json={'ttl_hours': 24}).raise_for_status().json()
        path = f"/admin/invites/{invite['id']}"
        assert client.delete(path, headers=owner).status_code == 409
        for _ in range(2):
            client.patch(path + '/revoke', headers=actor).raise_for_status()
        first = page(client, owner, limit=2)
        assert first['next_cursor'] == first['entries'][-1]['id']
        client.delete(path, headers=owner).raise_for_status()
        second = page(client, owner, limit=2, cursor=first['next_cursor'])
        events = first['entries'] + second['entries']
        assert [row['action'] for row in events] == ['invite.revoke', 'invite.create', 'user.promote', 'invite.create']
        assert [row['actor_id'] for row in events] == [delegate['id'], delegate['id'], primary, primary]
        assert [row['target_id'] for row in events[:3]] == [invite['id'], invite['id'], delegate['id']]
        assert events[1]['ttl_hours'] == 24
        assert all(datetime.fromisoformat(row['created_at']).utcoffset() == timedelta(0) for row in events)
        assert all(left['id'] > right['id'] for left, right in zip(events, events[1:]))
        assert invite['code'] not in str(events) and delegate['username'] not in str(events)
        assert page(client, owner, limit=1)['entries'][0]['action'] == 'invite.delete'
    finally:
        client.patch(role, headers=owner, json={'role': 'member'}).raise_for_status()


def test_audit_never_exposes_credentials(client, admin_token, make_user):
    owner = auth(admin_token)
    user = make_user()
    reset_path = f"/admin/users/{user['id']}/password-reset"
    assert client.post(reset_path, headers=owner, json={'admin_password': 'wrong-password'}).status_code == 400
    reset = client.post(reset_path, headers=owner, json={'admin_password': ADMIN_PASSWORD}).raise_for_status().json()
    bot_name = 'bot_' + uuid4().hex[:12]
    bot = client.post('/admin/bots', headers=owner, json={'username': bot_name}).raise_for_status().json()
    path = f"/admin/bots/{bot['id']}"
    try:
        token = client.post(path + '/tokens', headers=owner, json={
            'name': 'private-token-label', 'scopes': ['messages:write'], 'ttl_days': 7,
        }).raise_for_status().json()
        for _ in range(2):
            client.delete(f"{path}/tokens/{token['id']}", headers=owner).raise_for_status()
        entries = page(client, owner, limit=5)['entries']
        assert [entry['action'] for entry in entries] == [
            'token.revoke', 'token.issue', 'bot.create', 'user.issue_reset', 'invite.create',
        ]
        assert entries[1]['target_id'] == token['id'] and entries[1]['bot_id'] == bot['id']
        assert entries[3]['target_id'] == user['id']
        for entry in entries:
            assert set(entry) == {'id', 'actor_id', 'action', 'target_id', 'created_at',
                                  'bot_id', 'ttl_hours', 'deleted_count', 'max_upload_mb'}
            assert all(value is None or type(value) is int for key, value in entry.items()
                       if key not in ('action', 'created_at'))
        for secret in (user['username'], bot_name, token['name'], token['token'], token['prefix'], reset['code']):
            assert secret not in str(entries)
    finally:
        client.patch(path + '/active', headers=owner, json={'active': False}).raise_for_status()
