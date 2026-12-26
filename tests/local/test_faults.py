"""TCP fault injection against proxies that the disposable runner owns."""
import os
import time
from urllib.parse import urlparse
import uuid

import httpx
import pytest


@pytest.fixture
def toxiproxy():
    control=os.environ.get("MESSENGER_QA_TOXI_URL")
    if not control:
        pytest.skip("Use the explicit faults profile")
    parsed=urlparse(control)
    if parsed.scheme!="http" or parsed.hostname!="127.0.0.1" or not parsed.port or parsed.port<1024:
        raise RuntimeError("Refusing non-local Toxiproxy controller")
    with httpx.Client(base_url=control,timeout=5,trust_env=False) as client:
        yield client
        # Always restore only the named proxies provisioned by this runner.
        for name in ("redis","postgres","client_api"):
            client.post(f"/proxies/{name}",json={"enabled":True}).raise_for_status()
            for item in client.get(f"/proxies/{name}/toxics").raise_for_status().json():
                client.delete(f"/proxies/{name}/toxics/{item['name']}").raise_for_status()


def test_dependency_disconnect_fails_closed_and_recovers(local_client,local_users,toxiproxy):
    headers=local_users["member"]["headers"]
    assert local_client.get('/users/me',headers=headers).status_code==200
    ready=str(local_client.base_url).rstrip("/").removesuffix('/api/v1')+'/health/ready'
    for name in ('redis','postgres'):
        toxiproxy.post(f'/proxies/{name}',json={'enabled':False}).raise_for_status()
        try:
            status=httpx.get(ready,timeout=10,trust_env=False).status_code
            assert status==503,(name,status)
            result=local_client.get('/users/me',headers=headers)
            # Temporary dependency failure must not authenticate or return
            # private data. A generic 500 is recorded as a bug by contract QA.
            assert result.status_code in (401,503),(name,result.status_code,result.text)
            assert 'username' not in result.json()
        finally:
            toxiproxy.post(f'/proxies/{name}',json={'enabled':True}).raise_for_status()
        deadline=time.monotonic()+15
        while time.monotonic()<deadline:
            result=local_client.get('/users/me',headers=headers)
            if result.status_code==200:
                break
            time.sleep(.2)
        assert result.status_code==200,(name,result.status_code)


def test_lost_http_response_replay_is_idempotent(local_client,local_users,toxiproxy):
    owner,member=local_users["owner"],local_users["member"]
    cid=local_client.post('/chats/group',headers=owner["headers"],json={
        'name':'Fault QA','member_ids':[member["id"]],
    }).raise_for_status().json()["id"]
    path=f'/chats/{cid}/messages'
    proxy=os.environ["MESSENGER_QA_PROXY_API_URL"]
    parsed=urlparse(proxy)
    if parsed.scheme!="http" or parsed.hostname!="127.0.0.1" or not parsed.port:
        raise RuntimeError("Refusing remote client proxy")
    text="lost-response-"+uuid.uuid4().hex
    payload={"content":text,"client_id":str(uuid.uuid4())}
    toxic={"name":"drop_response","type":"timeout","stream":"downstream","toxicity":1,"attributes":{"timeout":0}}
    toxiproxy.post('/proxies/client_api/toxics',json=toxic).raise_for_status()
    try:
        with httpx.Client(base_url=proxy,timeout=.8,trust_env=False) as disconnected:
            with pytest.raises(httpx.TimeoutException):
                disconnected.post(path,headers=owner["headers"],json=payload)
        deadline=time.monotonic()+8
        seen=[]
        while time.monotonic()<deadline:
            rows=local_client.get(path,headers=member["headers"],params={'mark_read':False}).raise_for_status().json()['messages']
            seen=[row for row in rows if row['content']==text]
            if seen:
                break
            time.sleep(.2)
        assert len(seen)==1,"The original request must commit before retry"
    finally:
        toxiproxy.delete('/proxies/client_api/toxics/drop_response').raise_for_status()
    with httpx.Client(base_url=os.environ["SECOND_BASE_URL"],timeout=10,trust_env=False) as second:
        replay=second.post(path,headers=owner["headers"],json=payload).raise_for_status().json()
        assert replay["deduplicated"] is True and replay["id"]==seen[0]["id"]
        rows=second.get(path,headers=member["headers"],params={'mark_read':False}).raise_for_status().json()['messages']
        assert len([row for row in rows if row['content']==text])==1
        assert second.get(path,headers=local_users["outsider"]["headers"]).status_code==403
