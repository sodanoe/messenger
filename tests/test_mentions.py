"""Mention identity, privacy, read state and realtime payloads."""

import json
import uuid
import unittest

from websockets.sync.client import connect

from app.repositories.chat.mention_repo import mention_names
from tests.test_review_regressions import auth


class MentionParsing(unittest.TestCase):
    def test_tokens_code_urls_and_email(self):
        content = 'Hi @alice, @bob. @{John Doe} @Сергей! email alice@bob.example https://site/@skip `@code` ```\n@fenced\n``` @alice again'
        self.assertEqual(mention_names(content), {'alice', 'bob', 'John Doe', 'Сергей'})
        self.assertEqual(mention_names('link https://site.example/@alice and `@bob\n@yes'), {'yes'})
        self.assertEqual(mention_names('@a-b @john.doe @under_score'), {'a-b','john.doe','under_score'})


def test_mention_permissions_inbox_edit_and_rename(client, make_user):
    owner, peer, outsider = make_user(), make_user(), make_user()
    spaces = make_user('qa Name ' + uuid.uuid4().hex[:6])
    a, b, c, d = (auth(item) for item in (owner, peer, outsider, spaces))
    channel = client.post('/channels/',headers=a,json={'name':'Mention ACL','slug':'mentions-'+uuid.uuid4().hex[:10],'visibility':'private'}).raise_for_status().json()['id']
    path = f'/chats/{channel}'
    replacement = None
    try:
        for member in (peer, spaces):
            client.post(path+'/members',headers=a,json={'user_id':member['id']}).raise_for_status()
        original = peer['username']
        body = f'Hello @{original}, @{{{spaces["username"]}}}, @{outsider["username"]}, @{owner["username"]}, test@{original} `@{outsider["username"]}`'
        key = str(uuid.uuid4())
        message = client.post(path+'/messages',headers=a,json={'content':body,'client_id':key}).raise_for_status().json()
        mid = message['id']
        assert {item['user_id'] for item in message['mentions']} == {peer['id'],spaces['id']}
        retry = client.post(path+'/messages',headers=a,json={'content':body,'client_id':key}).raise_for_status().json()
        assert retry['deduplicated'] and retry['mentions']==message['mentions']
        for headers in (b,d):
            inbox = client.get('/mentions/',headers=headers).raise_for_status().json()['mentions']
            assert inbox[0]['message_id']==mid and not inbox[0]['read']
        for headers in (a,c):
            assert client.get('/mentions/',headers=headers).raise_for_status().json()['mentions']==[]
        assert client.get(path+'/messages',headers=c).status_code==403
        thread = client.post(path+'/messages',headers=a,json={'content':f'Follow up @{original}','thread_root_id':mid}).raise_for_status().json()
        first = client.get('/mentions/?limit=1',headers=b).raise_for_status().json()
        assert first['mentions'][0]['thread_root_id']==mid and first['mentions'][0]['message_id']==thread['id']
        second = client.get('/mentions/',headers=b,params={'cursor':first['next_cursor'],'limit':1}).raise_for_status().json()
        assert second['mentions'][0]['message_id']==mid
        client.post(path+'/read',headers=b,json={'message_id':thread['id']}).raise_for_status()
        assert all(item['read'] for item in client.get('/mentions/',headers=b).json()['mentions'])
        # Renaming cannot silently retarget a historical mention on unrelated edit.
        newname = 'renamed_'+uuid.uuid4().hex[:8]
        client.patch('/users/me',headers=b,json={'username':newname,'status':''}).raise_for_status()
        replacement = make_user(original)
        client.post(path+'/members',headers=a,json={'user_id':replacement['id']}).raise_for_status()
        client.put(path+f'/messages/{mid}',headers=a,json={'new_content':body+' edited'}).raise_for_status()
        assert not client.get('/mentions/',headers=auth(replacement)).json()['mentions']
        history = client.get(path+'/messages?scope=timeline&mark_read=false',headers=b).raise_for_status().json()['messages']
        assert {item['user_id'] for item in history[0]['mentions']} == {peer['id'],spaces['id']}
        client.put(path+f'/messages/{mid}',headers=a,json={'new_content':'No mentions now'}).raise_for_status()
        assert not client.get('/mentions/',headers=d).json()['mentions']
        assert len(client.get('/mentions/',headers=b).json()['mentions'])==1
        client.delete(f'/channels/{channel}/membership',headers=b).raise_for_status()
        assert not client.get('/mentions/',headers=b).raise_for_status().json()['mentions']
    finally:
        client.delete(path,headers=a).raise_for_status()


def test_mention_websocket_edit_add_and_remove(client, make_user):
    owner, peer = make_user(), make_user()
    a,b=auth(owner),auth(peer)
    cid=client.post('/chats/group',headers=a,json={'name':'Mention realtime','member_ids':[peer['id']]}).raise_for_status().json()['id']
    path=f'/chats/{cid}'
    try:
        ticket=client.post('/auth/ws/ticket',headers=b).raise_for_status().json()['ticket']
        wsurl=str(client.base_url).rstrip('/').replace('http','ws',1)+'/ws?ticket='+ticket
        with connect(wsurl,open_timeout=5) as ws:
            def until(kind):
                from app.schemas.ws import server_event_adapter
                for _ in range(10):
                    event=json.loads(ws.recv(timeout=5))
                    server_event_adapter.validate_python(event)
                    if event['type']==kind:
                        return event
                raise AssertionError(kind)
            ws.send('ping:sync')
            until('pong')
            mention=f'@{peer["username"]}'
            msg=client.post(path+'/messages',headers=a,json={'content':mention}).raise_for_status().json()
            event=until('new_message')
            assert event['id']==msg['id'] and event['mentions'][0]['user_id']==peer['id']
            client.put(path+f'/messages/{msg["id"]}',headers=a,json={'new_content':'removed'}).raise_for_status()
            assert until('message_edited')['mentions']==[]
            client.put(path+f'/messages/{msg["id"]}',headers=a,json={'new_content':mention+' again'}).raise_for_status()
            edited=until('message_edited')
            assert edited['new_mention_user_ids']==[peer['id']] and edited['mentions'][0]['user_id']==peer['id']
            client.delete(path+f'/messages/{msg["id"]}',headers=a).raise_for_status()
            assert not client.get('/mentions/',headers=b).json()['mentions']
    finally:
        client.delete(path,headers=a).raise_for_status()


def test_public_channel_mentions_require_membership(client, make_user):
    owner, peer = make_user(), make_user()
    a, b = auth(owner), auth(peer)
    channel = client.post('/channels/', headers=a, json={
        'name':'Public mention boundary', 'slug':'mention-public-'+uuid.uuid4().hex[:8],
        'visibility':'public',
    }).raise_for_status().json()['id']
    path = f'/chats/{channel}'
    try:
        token = '@'+peer['username']
        first = client.post(path+'/messages', headers=a, json={'content':token}).raise_for_status().json()
        assert not first.get('mentions')
        assert client.get('/mentions/',headers=b).raise_for_status().json()['mentions']==[]
        client.post(f'/channels/{channel}/join',headers=b).raise_for_status()
        assert client.get('/mentions/',headers=b).raise_for_status().json()['mentions']==[]
        suggestions = client.get(path+'/mentionable', headers=a, params={'q':peer['username']}).raise_for_status().json()
        assert peer['username'] in json.dumps(suggestions)
        second = client.post(path+'/messages', headers=a, json={'content':token}).raise_for_status().json()
        assert second['mentions'][0]['user_id']==peer['id']
        assert client.get('/mentions/',headers=b).raise_for_status().json()['mentions'][0]['message_id']==second['id']
    finally:
        client.delete(path,headers=a).raise_for_status()
