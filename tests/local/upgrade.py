"""Populate an actual previous release, then verify the same data after migration."""
import uuid
import httpx
from tests.local.guard import require_local_qa


def auth(token):
    return {"Authorization":f"Bearer {token}"}


def seed_previous(env):
    require_local_qa(env)
    with httpx.Client(base_url=env["BASE_URL"],timeout=10,trust_env=False) as client:
        primary=client.post('/auth/login',json={'username':env["ADMIN_USERNAME"],
                            'password':env["ADMIN_PASSWORD"]}).raise_for_status().json()["access_token"]
        def user():
            code=client.post('/auth/invite',headers=auth(primary)).raise_for_status().json()["code"]
            name='upgrade_'+uuid.uuid4().hex[:8]
            token=client.post('/auth/register',json={'username':name,'password':uuid.uuid4().hex,
                              'invite_code':code}).raise_for_status().json()["access_token"]
            profile=client.get('/users/me',headers=auth(token)).raise_for_status().json()
            return {"token":token,"id":profile["id"],"username":name}
        owner,member,outsider=user(),user(),user()
        a,b,c=(auth(u["token"]) for u in (owner,member,outsider))
        group=client.post('/chats/group',headers=a,json={'name':'Upgrade fixture',
                          'member_ids':[member["id"]]}).raise_for_status().json()["id"]
        path=f"/chats/{group}"
        data=b"previous-release private file"
        media=client.post('/media/files',headers=a,files={'file':('upgrade.txt',data,'text/plain')}).raise_for_status().json()
        first=client.post(path+'/messages',headers=a,json={'content':'History before upgrade','media_id':media["id"]}).raise_for_status().json()
        reply=client.post(path+'/messages',headers=b,json={'content':'Thread before upgrade',
                         'thread_root_id':first["id"]}).raise_for_status().json()
        client.post(path+'/read',headers=b,json={'message_id':first["id"]}).raise_for_status()
        assert client.get(media["url"],headers=b).raise_for_status().content==data
        assert client.get(media["url"],headers=c).status_code==404
        assert client.get(path+'/messages',headers=c).status_code==403
        state=next(x for x in client.get('/chats/',headers=b).raise_for_status().json()["chats"] if x["id"]==group)
        return {"owner":owner,"member":member,"outsider":outsider,"group":group,"message":first["id"],
                "thread":reply["id"],"url":media["url"],"data":data,"read":state["read_through"]}


def verify_upgraded(env, fixture):
    require_local_qa(env)
    # Verify from the second newly started API process as well.
    with httpx.Client(base_url=env["SECOND_BASE_URL"],timeout=10,trust_env=False) as client:
        a,b,c=(auth(fixture[key]["token"]) for key in ("owner","member","outsider"))
        path=f'/chats/{fixture["group"]}'
        history=client.get(path+'/messages?scope=timeline&mark_read=false',headers=b).raise_for_status().json()['messages']
        assert [(row["id"],row["content"]) for row in history]==[(fixture["message"],"History before upgrade")]
        thread=client.get(path+f'/threads/{fixture["message"]}/messages',headers=b).raise_for_status().json()['messages']
        assert [(row["id"],row["content"]) for row in thread]==[(fixture["thread"],"Thread before upgrade")]
        assert client.get(fixture["url"],headers=b).raise_for_status().content==fixture["data"]
        assert client.get(fixture["url"],headers=c).status_code==404
        assert client.get(path+'/messages',headers=c).status_code==403
        assert client.get(path+'/members',headers=c).status_code==403
        state=next(x for x in client.get('/chats/',headers=b).raise_for_status().json()["chats"] if x["id"]==fixture["group"])
        assert state["read_through"]==fixture["read"]
        members=client.get(path+'/members',headers=a).raise_for_status().json()["members"]
        roles={row["id"]:row["role"] for row in members}
        assert roles=={fixture["owner"]["id"]:"admin",fixture["member"]["id"]:"member"}
