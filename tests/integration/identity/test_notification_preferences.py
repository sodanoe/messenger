"""Private notification choices, legacy conditional import and live synchronization."""
import json
import time
from concurrent.futures import ThreadPoolExecutor

from websockets.sync.client import connect

from tests.support.api import auth


def chat(client, headers, cid):
    return next(row for row in client.get('/chats/', headers=headers).raise_for_status().json()['chats'] if row['id'] == cid)


def test_notification_preferences_private_and_conditional(client, make_user):
    alice, bob, outsider = make_user(), make_user(), make_user()
    a, b, c = (auth(user['token']) for user in (alice,bob,outsider))
    cid = client.post('/chats/group', headers=a, json={'name':'Notification QA','member_ids':[bob['id']]}).raise_for_status().json()['id']
    account = '/users/me/notifications'
    conv = f'/chats/{cid}/notifications'
    try:
        assert client.get('/users/me', headers=a).raise_for_status().json()['notification_level'] is None
        assert client.get(account, headers=a).raise_for_status().json() == {'notification_level':None}
        assert client.get(account).status_code == 401
        assert client.patch(account, headers=a, json={'level':'everything'}).status_code == 422
        assert client.patch(account, headers=a, json={'level':'all','if_unset':1}).status_code == 422
        assert client.patch(account, headers=a, json={'level':'off','user_id':bob['id']}).status_code == 422
        assert client.patch(account, headers=a, json={'level':'off','if_unset':True}).raise_for_status().json() == {'notification_level':'off'}
        assert client.patch(account, headers=a, json={'level':'all','if_unset':True}).raise_for_status().json() == {'notification_level':'off'}
        assert client.patch(account, headers=a, json={'level':'mentions'}).raise_for_status().json() == {'notification_level':'mentions'}
        assert client.get('/users/me', headers=a).raise_for_status().json()['notification_level'] == 'mentions'
        assert client.get(account, headers=b).raise_for_status().json() == {'notification_level':None}
        assert chat(client,a,cid)['notifications_muted'] is None
        assert client.patch(conv, headers=c, json={'muted':True}).status_code == 404
        assert client.patch(conv, headers=a, json={'muted':1}).status_code == 422
        assert client.patch(conv, headers=a, json={'muted':True,'user_id':bob['id']}).status_code == 422
        assert client.patch(conv, headers=a, json={'muted':True,'if_unset':True}).raise_for_status().json() == {'notifications_muted':True}
        assert client.patch(conv, headers=a, json={'muted':False,'if_unset':True}).raise_for_status().json() == {'notifications_muted':True}
        assert chat(client,a,cid)['notifications_muted'] is True
        assert chat(client,b,cid)['notifications_muted'] is None
        # Preferences do not suppress history or unread indicators.
        client.post(f'/chats/{cid}/messages', headers=b, json={'content':'Muted but unread'}).raise_for_status()
        assert chat(client,a,cid)['timeline_has_unread'] is True
        assert client.patch(conv, headers=a, json={'muted':False}).raise_for_status().json() == {'notifications_muted':False}
        assert chat(client,a,cid)['notifications_muted'] is False
        assert client.patch(conv, headers=a, json={'muted':True,'if_unset':True}).raise_for_status().json() == {'notifications_muted':False}
        assert chat(client,b,cid)['notifications_muted'] is None
        profile = client.get(f"/users/search?q={alice['username']}",headers=b).raise_for_status().json()
        assert all('notification_level' not in row for row in profile)
    finally:
        client.delete(f'/chats/{cid}',headers=a).raise_for_status()


def test_concurrent_imports_keep_first_choice(client, make_user):
    person = make_user()
    headers = auth(person['token'])
    cid = client.post('/chats/group',headers=headers,json={'name':'Concurrent preferences','member_ids':[]}).raise_for_status().json()['id']
    try:
        def account(level):
            return client.patch('/users/me/notifications',headers=headers,json={'level':level,'if_unset':True}).raise_for_status().json()['notification_level']
        def mute(value):
            return client.patch(f'/chats/{cid}/notifications',headers=headers,json={'muted':value,'if_unset':True}).raise_for_status().json()['notifications_muted']
        with ThreadPoolExecutor(2) as pool:
            levels = list(pool.map(account,('off','all')))
            muted = list(pool.map(mute,(True,False)))
        assert levels[0] == levels[1] == client.get('/users/me/notifications',headers=headers).raise_for_status().json()['notification_level']
        assert muted[0] == muted[1] == chat(client,headers,cid)['notifications_muted']
    finally:
        client.delete(f'/chats/{cid}',headers=headers).raise_for_status()


def test_notification_events_actor_only_across_devices(client, make_user):
    alice,bob = make_user(),make_user()
    a,b = auth(alice['token']),auth(bob['token'])
    cid = client.post('/chats/group',headers=a,json={'name':'Private notification events','member_ids':[bob['id']]}).raise_for_status().json()['id']
    base = str(client.base_url).rstrip('/').replace('http','ws',1)
    def socket(headers):
        ticket = client.post('/auth/ws/ticket',headers=headers).raise_for_status().json()['ticket']
        return connect(base+'/ws?ticket='+ticket)
    def read_preferences(ws,duration):
        deadline = time.monotonic()+duration
        result=[]
        while time.monotonic()<deadline:
            try:
                event=json.loads(ws.recv(timeout=max(.01,deadline-time.monotonic())))
            except TimeoutError:
                break
            if event.get('type') in ('notification_preferences_updated','chat_notification_updated'):
                result.append(event)
        return result
    try:
        with socket(a) as first, socket(a) as second, socket(b) as peer:
            for ws in (first,second,peer):
                ws.send('ping:sync')
                while json.loads(ws.recv(timeout=5))['type']!='pong':
                    pass
            client.patch('/users/me/notifications',headers=a,json={'level':'off'}).raise_for_status()
            client.patch(f'/chats/{cid}/notifications',headers=a,json={'muted':True}).raise_for_status()
            expected=[{'type':'notification_preferences_updated','user_id':alice['id']},{'type':'chat_notification_updated','chat_id':cid}]
            assert read_preferences(first,1.5)==expected
            assert read_preferences(second,1.5)==expected
            assert read_preferences(peer,.7)==[]
    finally:
        client.delete(f'/chats/{cid}',headers=a).raise_for_status()
