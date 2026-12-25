"""Own session listing/revocation, legacy compatibility and current-device survival."""
import base64
import json
from datetime import datetime
from urllib.parse import urlparse

import pytest
from redis import Redis
from websockets.sync.client import connect
from websockets.exceptions import ConnectionClosed

from tests.support.api import BASE_URL, REDIS_URL, auth


def sid(token):
    body=token.split('.')[1]
    return json.loads(base64.urlsafe_b64decode(body+'='*(-len(body)%4)))['sid']


def login(client,user,agent=None):
    result=client.post('/auth/login',json={'username':user['username'],'password':user['password']},headers={'User-Agent':agent} if agent else None)
    result.raise_for_status()
    return result.json()['access_token'],result.cookies.get('refresh_token')


def ticket(client,token):
    return client.post('/auth/ws/ticket',headers=auth(token)).raise_for_status().json()['ticket']


def pong(ws):
    ws.send('ping:sync')
    while json.loads(ws.recv(timeout=5))['type']!='pong':
        pass


def test_own_session_list_revoke_one_and_others_preserve_current(client,admin_token,make_user):
    user,peer=make_user(),make_user()
    original=user['token']
    current,refresh=login(client,user,'Mozilla/5.0 (Windows NT 10.0) Chrome/120.0.0.0 Safari/537.36')
    second,refresh2=login(client,user,'Mozilla/5.0 (X11; Linux x86_64) Firefox/130.0')
    admin=auth(admin_token)
    headers=auth(current)
    path='/auth/sessions'
    base=str(client.base_url).rstrip('/').replace('http','ws',1)
    try:
        assert client.get(path).status_code==401
        assert client.get(path,headers=headers,params={'limit':101}).status_code==422
        result=client.get(path,headers=headers).raise_for_status().json()
        assert result['legacy_scan_pending'] is False  # newly registered accounts need no historical scan
        assert result['current_session']['id']==sid(current)
        assert result['current_session']['browser']=='Chrome' and result['current_session']['platform']=='Windows'
        assert result['current_session']['created_at'] and result['current_session']['last_used_at']
        other=next(item for item in result['sessions'] if item['id']==sid(second))
        assert other['browser']=='Firefox' and other['platform']=='Linux'
        assert {item['id'] for item in result['sessions']}=={sid(original),sid(second)}
        assert set(other)=={'id','browser','platform','created_at','last_used_at','expires_at'}
        rows=[]
        offset=0
        for _ in range(5):
            info=client.get(path,headers=headers,params={'limit':1,'offset':offset}).raise_for_status().json()
            rows.extend(item['id'] for item in info['sessions'])
            if info['next_offset'] is None:
                break
            offset=info['next_offset']
        assert set(rows)=={sid(original),sid(second)} and len(rows)==2
        # A foreign SID is idempotently scoped to the caller, never the owner.
        assert client.delete(f'{path}/{sid(second)}',headers=auth(peer)).status_code==204
        assert client.get('/users/me',headers=auth(second)).status_code==200
        with connect(base+'/ws?ticket='+ticket(client,current)) as keep, connect(base+'/ws?ticket='+ticket(client,second)) as ended:
            pong(keep)
            pong(ended)
            assert client.delete(f'{path}/{sid(second)}',headers=headers).status_code==204
            with pytest.raises(ConnectionClosed):
                while True:
                    ended.recv(timeout=5)
            assert client.get('/users/me',headers=auth(second)).status_code==401
            assert client.post('/auth/refresh',headers={'Cookie':f'refresh_token={refresh2}'}).status_code==401
            assert client.get('/users/me',headers=auth(original)).status_code==200
            third,refresh3=login(client,user,'Mozilla/5.0 (iPhone) Safari/605.1.15')
            with connect(base+'/ws?ticket='+ticket(client,third)) as other_socket:
                pong(other_socket)
                before=client.get(path,headers=headers).raise_for_status().json()['current_session']['expires_at']
                assert client.post(path+'/revoke-others',headers=headers).status_code==204
                with pytest.raises(ConnectionClosed):
                    while True:
                        other_socket.recv(timeout=5)
                pong(keep)
                assert client.get('/users/me',headers=auth(original)).status_code==401
                assert client.get('/users/me',headers=auth(third)).status_code==401
                assert client.post('/auth/refresh',headers={'Cookie':f'refresh_token={refresh3}'}).status_code==401
                refreshed=client.post('/auth/refresh',headers={'Cookie':f'refresh_token={refresh}'}).raise_for_status().json()['access_token']
                assert sid(refreshed)==sid(current)
                after=client.get(path,headers=auth(refreshed)).raise_for_status().json()
                assert after['sessions']==[] and after['current_session']['id']==sid(current)
                assert abs((datetime.fromisoformat(after['current_session']['expires_at'])-datetime.fromisoformat(before)).total_seconds())<1
        assert client.post(f"/admin/users/{user['id']}/revoke-sessions",headers=auth(peer)).status_code==403
        assert client.post(f"/admin/users/{user['id']}/revoke-sessions",headers=admin).status_code==204
        assert client.get('/users/me',headers=headers).status_code==401
    finally:
        user['token'],_=login(client,user)


def test_legacy_sessions_discovered_without_fabricated_dates(client,make_user):
    # This direct Redis fixture touches only our test user's exact keys in a
    # disposable loopback test stack; never operate on default Redis.
    redis_url=urlparse(REDIS_URL)
    api_url=urlparse(BASE_URL)
    if (redis_url.hostname not in ('127.0.0.1','localhost') or redis_url.port in (None,6379)
        or api_url.hostname not in ('127.0.0.1','localhost') or api_url.port in (None,80,443,8000)):
        pytest.skip('Legacy fixture requires explicit disposable loopback Redis and API ports')
    user=make_user()
    original=user['token']
    current,_=login(client,user)
    redis=Redis.from_url(REDIS_URL,decode_responses=True)
    uid=user['id']
    try:
        # Simulate this still-valid session from the version before the index.
        redis.delete(f'session:meta:{uid}:{sid(original)}',f'session:index:{uid}',f'session:scan:{uid}')
        info=client.get('/auth/sessions',headers=auth(current)).raise_for_status().json()
        for _ in range(8):
            if any(row['id']==sid(original) for row in info['sessions']):
                break
            info=client.get('/auth/sessions',headers=auth(current)).raise_for_status().json()
        legacy=next(row for row in info['sessions'] if row['id']==sid(original))
        assert legacy['created_at'] is None and legacy['last_used_at'] is None
        assert legacy['browser'] is None and legacy['platform'] is None
        assert legacy['expires_at']
        assert client.post('/auth/sessions/revoke-others',headers=auth(current)).status_code==204
        assert client.get('/users/me',headers=auth(original)).status_code==401
        assert client.get('/users/me',headers=auth(current)).status_code==200
    finally:
        redis.close()
        user['token']=current
