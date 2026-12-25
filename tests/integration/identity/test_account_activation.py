"""Disable and re-enable accounts without deleting history or orphaning groups."""
import json
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from websockets.sync.client import connect
from websockets.exceptions import ConnectionClosed, InvalidStatus

from tests.support.api import auth, get_chat
from tests.support.media import upload_image


def set_active(client,admin,user,active):
    return client.patch(f'/admin/users/{user["id"]}/active',headers=admin,json={'active':active})


def login(client,user):
    result=client.post('/auth/login',json={'username':user['username'],'password':user['password']})
    result.raise_for_status()
    user['token']=result.json()['access_token']
    return result


def ticket(client,headers):
    return client.post('/auth/ws/ticket',headers=headers).raise_for_status().json()['ticket']


def test_deactivation_revokes_sessions_preserves_history_and_reactivation(client,admin_token,make_user):
    alice,bob,other=make_user(),make_user(),make_user()
    admin,a,b,c=auth(admin_token),auth(alice),auth(bob),auth(other)
    original=alice['token']
    second=login(client,alice)
    refresh=second.cookies.get('refresh_token')
    second_headers=auth(alice)
    client.post('/contacts',headers=a,json={'username':bob['username']}).raise_for_status()
    cid=client.post('/chats/direct',headers=a,json={'user_id':bob['id']}).raise_for_status().json()['id']
    group=client.post('/chats/group',headers=b,json={'name':'Activation history','member_ids':[alice['id']]}).raise_for_status().json()['id']
    media=upload_image(client,a)
    message=client.post(f'/chats/{cid}/messages',headers=a,json={'content':'Keep this message','media_id':media['id']}).raise_for_status().json()
    base=str(client.base_url).rstrip('/').replace('http','ws',1)
    stale=ticket(client,a)
    try:
        assert client.get('/admin/users',headers=c).status_code==403
        assert set_active(client,c,alice,False).status_code==403
        assert client.patch(f'/admin/users/{alice["id"]}/active',headers=admin,json={'active':1}).status_code==422
        assert set_active(client,admin,{'id':client.get('/users/me',headers=admin).json()['id']},False).status_code==403
        with connect(base+'/ws?ticket='+ticket(client,a)) as ws:
            ws.send('ping:sync')
            while json.loads(ws.recv(timeout=5))['type']!='pong':
                pass
            changed=set_active(client,admin,alice,False).raise_for_status().json()
            assert changed['is_active'] is False and changed['deactivated_at']
            with pytest.raises(ConnectionClosed):
                while True:
                    ws.recv(timeout=5)
        with pytest.raises((ConnectionClosed,InvalidStatus)):
            with connect(base+'/ws?ticket='+stale,open_timeout=5) as ws:
                ws.recv(timeout=3)
        assert set_active(client,admin,alice,False).raise_for_status().json()==changed
        for headers in (auth(original),second_headers):
            assert client.get('/users/me',headers=headers).status_code==401
            assert client.post('/auth/ws/ticket',headers=headers).status_code==401
        assert client.post('/auth/refresh',headers={'Cookie':f'refresh_token={refresh}'}).status_code==401
        assert client.post('/auth/login',json={'username':alice['username'],'password':alice['password']}).status_code==401
        # All existing history and membership are intact; access for the peer remains.
        history=client.get(f'/chats/{cid}/messages',headers=b).raise_for_status().json()['messages']
        assert any(row['id']==message['id'] and row['content']=='Keep this message' for row in history)
        assert client.get(message['media_url'],headers=b).status_code==200
        assert get_chat(client,b,cid)['peer_active'] is False
        assert get_chat(client,b,cid)['is_online'] is False
        members=client.get(f'/chats/{group}/members',headers=b).raise_for_status().json()['members']
        assert next(row for row in members if row['id']==alice['id'])['is_active'] is False
        assert client.post(f'/chats/{cid}/messages',headers=b,json={'content':'Cannot send'}).status_code==403
        assert client.post('/chats/direct',headers=c,json={'user_id':alice['id']}).status_code==404
        assert client.post('/chats/group',headers=c,json={'name':'No inactive invite','member_ids':[alice['id']]}).status_code==404
        assert client.get('/users/directory',headers=b,params={'q':alice['username']}).raise_for_status().json()['users']==[]
        assert client.get('/users/search',headers=b,params={'q':alice['username']}).raise_for_status().json()==[]
        assert client.get(f'/chats/{group}/mentionable',headers=b,params={'q':alice['username']}).raise_for_status().json()==[]
        assert client.patch(f'/chats/{group}/members/{alice["id"]}/role',headers=b,json={'role':'admin'}).status_code==409
        listed=client.get('/admin/users',headers=admin,params={'q':alice['username'],'status':'inactive'}).raise_for_status().json()['users']
        assert [row['id'] for row in listed]==[alice['id']]
        assert set(listed[0])=={'id','username','is_admin','is_primary_admin','is_active','deactivated_at'}
        restored=set_active(client,admin,alice,True).raise_for_status().json()
        assert restored['is_active'] is True and restored['deactivated_at'] is None
        assert client.get('/users/me',headers=auth(original)).status_code==401
        login(client,alice)
        assert client.get('/users/me',headers=auth(alice)).status_code==200
        assert get_chat(client,b,cid)['peer_active'] is True
        assert client.post(f'/chats/{cid}/messages',headers=b,json={'content':'Back online'}).status_code==201
    finally:
        set_active(client,admin,alice,True)
        if client.get('/users/me',headers=auth(alice)).status_code!=200:
            login(client,alice)
        client.delete(f'/chats/{group}',headers=b)
        client.delete(f'/chats/{cid}',headers=b)


def test_cannot_orphan_group_or_channel_even_concurrently(client,admin_token,make_user):
    alice,bob=make_user(),make_user()
    admin,a,b=auth(admin_token),auth(alice),auth(bob)
    group=client.post('/chats/group',headers=a,json={'name':'Active admins','member_ids':[bob['id']]}).raise_for_status().json()['id']
    channel=client.post('/channels/',headers=a,json={'name':'Active owner','slug':'active-'+uuid4().hex[:8],'visibility':'private'}).raise_for_status().json()['id']
    try:
        assert set_active(client,admin,alice,False).status_code==409
        client.post(f'/chats/{channel}/members',headers=a,json={'user_id':bob['id']}).raise_for_status()
        client.patch(f'/channels/{channel}/ownership',headers=a,json={'user_id':bob['id']}).raise_for_status()
        # Alice is still the only active group admin; Bob now owns a channel.
        assert set_active(client,admin,alice,False).status_code==409
        assert set_active(client,admin,bob,False).status_code==409
        client.delete(f'/chats/{channel}',headers=b).raise_for_status()
        client.patch(f'/chats/{group}/members/{bob["id"]}/role',headers=a,json={'role':'admin'}).raise_for_status()
        with ThreadPoolExecutor(2) as pool:
            results=list(pool.map(lambda user:set_active(client,admin,user,False),(alice,bob)))
        assert sorted(result.status_code for result in results)==[200,409]
        disabled=alice if results[0].status_code==200 else bob
        survivor=bob if disabled is alice else alice
        # A disabled historical admin does not count as an active one.
        assert client.patch(f'/chats/{group}/members/{survivor["id"]}/role',headers=auth(survivor),json={'role':'member'}).status_code==409
        assert client.patch(f'/chats/{group}/members/{disabled["id"]}/role',headers=auth(survivor),json={'role':'member'}).status_code==204
        assert set_active(client,admin,disabled,True).status_code==200
        login(client,disabled)
        client.delete(f'/chats/{group}',headers=auth(survivor)).raise_for_status()
    finally:
        for user in (alice,bob):
            set_active(client,admin,user,True)
            if client.get('/users/me',headers=auth(user)).status_code!=200:
                login(client,user)
        client.delete(f'/chats/{channel}',headers=auth(bob))
        client.delete(f'/chats/{group}',headers=auth(alice))
        client.delete(f'/chats/{group}',headers=auth(bob))
