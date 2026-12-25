"""Admin-only invites remain one-use and revocation races with redemption safely."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from uuid import uuid4

from tests.support.api import auth


def register(client, code):
    return client.post('/auth/register',json={'username':'inviteqa_' + uuid4().hex[:12], 'password':'test-pass-123!', 'invite_code':code})


def test_admin_invite_list_ttl_paging_revoke_and_redaction(client, admin_token, make_user):
    admin = auth(admin_token)
    outsider = auth(make_user()['token'])
    path='/admin/invites'
    user_token = None
    assert client.get(path).status_code == 401
    assert client.get(path,headers=outsider).status_code == 403
    assert client.post(path,headers=outsider,json={'ttl_hours':24}).status_code == 403
    for value in (0,721,'24',True):
        assert client.post(path,headers=admin,json={'ttl_hours':value}).status_code == 422
    first=client.post(path,headers=admin,json={'ttl_hours':24}).raise_for_status().json()
    second=client.post(path,headers=admin,json={}).raise_for_status().json()
    try:
        assert first['status']=='active' and second['status']=='active'
        assert len(first['code'])==16 and first['code'].isalnum()
        assert 23.99 < (datetime.fromisoformat(first['expires_at'])-datetime.fromisoformat(first['created_at'])).total_seconds()/3600 <= 24.01
        assert 167.99 < (datetime.fromisoformat(second['expires_at'])-datetime.fromisoformat(second['created_at'])).total_seconds()/3600 <= 168.01
        assert client.patch(f"{path}/{first['id']}/revoke",headers=outsider).status_code == 403
        listed=client.get(path,headers=admin,params={'status':'active','limit':1}).raise_for_status().json()
        assert [row['id'] for row in listed['invites']]==[second['id']]
        assert listed['next_cursor']==second['id']
        page=client.get(path,headers=admin,params={'status':'active','limit':1,'cursor':listed['next_cursor']}).raise_for_status().json()
        assert [row['id'] for row in page['invites']]==[first['id']]
        revoked=client.patch(f"{path}/{first['id']}/revoke",headers=admin).raise_for_status().json()
        assert revoked['status']=='revoked' and revoked['revoked_at']
        assert client.patch(f"{path}/{first['id']}/revoke",headers=admin).raise_for_status().json()==revoked
        assert register(client,first['code']).status_code==400
        inactive=client.get(path,headers=admin,params={'status':'revoked'}).raise_for_status().json()['invites']
        assert next(row for row in inactive if row['id']==first['id'])['code'] is None
        result=register(client,second['code'])
        result.raise_for_status()
        user_token=result.json()['access_token']
        assert register(client,second['code']).status_code==400
        used=client.patch(f"{path}/{second['id']}/revoke",headers=admin).raise_for_status().json()
        assert used['status']=='used' and used['revoked_at'] is None
        used_rows=client.get(path,headers=admin,params={'status':'used'}).raise_for_status().json()['invites']
        used_row=next(row for row in used_rows if row['id']==second['id'])
        assert used_row['code'] is None and used_row['used_at'] and used_row['used_by_username']
        # Legacy endpoint still creates a usable code with the finite default.
        older=client.post('/auth/invite',headers=admin).raise_for_status().json()
        assert set(older)=={'code'} and len(older['code'])==16
        row=next(row for row in client.get(path,headers=admin).raise_for_status().json()['invites'] if row['code']==older['code'])
        assert row['expires_at']
        client.patch(f"{path}/{row['id']}/revoke",headers=admin).raise_for_status()
    finally:
        if user_token:
            client.delete('/users/me',headers=auth(user_token))
        client.patch(f"{path}/{first['id']}/revoke",headers=admin)
        client.patch(f"{path}/{second['id']}/revoke",headers=admin)


def test_revoke_and_registration_serialize(client,admin_token):
    admin=auth(admin_token)
    invite=client.post('/admin/invites',headers=admin,json={'ttl_hours':1}).raise_for_status().json()
    path=f"/admin/invites/{invite['id']}/revoke"
    with ThreadPoolExecutor(2) as pool:
        registration=pool.submit(register,client,invite['code'])
        revocation=pool.submit(client.patch,path,headers=admin)
        registered=registration.result()
        revoked=revocation.result().raise_for_status().json()
    try:
        assert (registered.status_code,revoked['status']) in ((200,'used'),(400,'revoked'))
        assert register(client,invite['code']).status_code==400
    finally:
        if registered.status_code==200:
            client.delete('/users/me',headers=auth(registered.json()['access_token']))
        client.patch(path,headers=admin)
