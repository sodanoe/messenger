"""Delegated server administrators cannot escalate or remove the primary role."""
import json
from datetime import datetime
import time

from websockets.sync.client import connect

from tests.support.api import auth


def change_role(client,headers,user_id,role):
    return client.patch(f'/admin/users/{user_id}/role',headers=headers,json={'role':role})


def test_primary_delegate_member_and_deactivation_policy(client,admin_token,make_user):
    alice,bob=make_user(),make_user()
    root,a,b=auth(admin_token),auth(alice),auth(bob)
    primary=client.get('/users/me',headers=root).raise_for_status().json()
    assert primary['is_admin'] is True and primary['can_manage_roles'] is True
    assert client.get('/admin/users',headers=a).status_code==403
    assert change_role(client,a,alice['id'],'admin').status_code==403
    assert change_role(client,root,primary['id'],'member').status_code==403
    assert change_role(client,root,alice['id'],'owner').status_code==422
    try:
        granted=change_role(client,root,alice['id'],'admin').raise_for_status().json()
        assert granted['is_admin'] is True and granted['is_primary_admin'] is False
        profile=client.get('/users/me',headers=a).raise_for_status().json()
        assert profile['is_admin'] is True and profile['can_manage_roles'] is False
        assert client.get('/admin/users',headers=a).status_code==200
        assert client.get('/admin/media-settings',headers=a).status_code==200
        invite=client.post('/admin/invites',headers=a,json={'ttl_hours':1}).raise_for_status().json()
        assert invite['created_by']==alice['id'] and datetime.fromisoformat(invite['expires_at'])>datetime.fromisoformat(invite['created_at'])
        client.patch(f"/admin/invites/{invite['id']}/revoke",headers=a).raise_for_status()
        assert change_role(client,a,bob['id'],'admin').status_code==403
        assert change_role(client,a,alice['id'],'member').status_code==403
        change_role(client,root,bob['id'],'admin').raise_for_status()
        assert client.patch(f"/admin/users/{primary['id']}/active",headers=a,json={'active':False}).status_code==403
        assert client.patch(f"/admin/users/{bob['id']}/active",headers=a,json={'active':False}).status_code==409
        assert client.patch(f"/admin/users/{bob['id']}/active",headers=root,json={'active':False}).status_code==409
        assert client.post(f"/admin/users/{bob['id']}/revoke-sessions",headers=a).status_code==403
        assert client.post(f"/admin/users/{primary['id']}/revoke-sessions",headers=a).status_code==403
        assert client.get('/users/me',headers=b).raise_for_status().json()['is_admin'] is True
        # Demotion is effective immediately even for an already issued token;
        # it does not destroy the member's ordinary account session.
        change_role(client,root,bob['id'],'member').raise_for_status()
        assert client.get('/admin/users',headers=b).status_code==403
        assert client.post('/auth/invite',headers=b).status_code==403
        assert client.get('/users/me',headers=b).raise_for_status().json()['is_admin'] is False
        client.patch(f"/admin/users/{bob['id']}/active",headers=a,json={'active':False}).raise_for_status()
        assert change_role(client,root,bob['id'],'admin').status_code==409
        client.patch(f"/admin/users/{bob['id']}/active",headers=root,json={'active':True}).raise_for_status()
        login=client.post('/auth/login',json={'username':bob['username'],'password':bob['password']}).raise_for_status()
        bob['token']=login.json()['access_token']
        change_role(client,root,alice['id'],'member').raise_for_status()
        assert client.get('/admin/invites',headers=a).status_code==403
        assert client.get('/users/me',headers=a).raise_for_status().json()['is_admin'] is False
    finally:
        change_role(client,root,alice['id'],'member')
        change_role(client,root,bob['id'],'member')
        client.patch(f"/admin/users/{bob['id']}/active",headers=root,json={'active':True})
        if client.get('/users/me',headers=auth(bob)).status_code!=200:
            bob['token']=client.post('/auth/login',json={'username':bob['username'],'password':bob['password']}).raise_for_status().json()['access_token']


def test_roles_refresh_only_own_devices(client,admin_token,make_user):
    alice,peer=make_user(),make_user()
    admin,a,b=auth(admin_token),auth(alice),auth(peer)
    base=str(client.base_url).rstrip('/').replace('http','ws',1)
    def device(headers):
        ticket=client.post('/auth/ws/ticket',headers=headers).raise_for_status().json()['ticket']
        return connect(base+'/ws?ticket='+ticket)
    def find(ws,seconds):
        deadline=time.monotonic()+seconds
        while time.monotonic()<deadline:
            try:
                event=json.loads(ws.recv(timeout=max(.01,deadline-time.monotonic())))
            except TimeoutError:
                return None
            if event.get('type')=='account_role_updated':
                return event
        return None
    try:
        with device(a) as first, device(a) as second, device(b) as stranger:
            for ws in (first,second,stranger):
                ws.send('ping:sync')
                while json.loads(ws.recv(timeout=5))['type']!='pong':
                    pass
            for role in ('admin','member'):
                change_role(client,admin,alice['id'],role).raise_for_status()
                expected={'type':'account_role_updated','user_id':alice['id']}
                assert find(first,4)==expected
                assert find(second,4)==expected
                assert find(stranger,.5) is None
            first.send('ping:sync')
            while json.loads(first.recv(timeout=5))['type']!='pong':
                pass
    finally:
        change_role(client,admin,alice['id'],'member')
