"""Role/action/chat matrix plus an explicit inventory of OpenAPI policy decisions."""
import json
from pathlib import Path
import uuid

import pytest


@pytest.fixture(scope="session")
def matrix(local_client, local_admin, local_users):
    a=local_users["owner"]
    b=local_users["member"]
    delegate=local_users["delegate"]
    primary={"Authorization":f"Bearer {local_admin}"}
    local_client.patch(f'/admin/users/{delegate["id"]}/role',headers=primary,json={"role":"admin"}).raise_for_status()
    direct=local_client.post('/chats/direct/messages',headers=a["headers"],json={
        'user_id':b["id"],'content':'matrix direct','client_id':str(uuid.uuid4()),
    }).raise_for_status().json()["chat_id"]
    group=local_client.post('/chats/group',headers=a["headers"],json={
        'name':'matrix group','member_ids':[b["id"]],
    }).raise_for_status().json()["id"]
    channels={}
    for visibility in ("public","private"):
        channel=local_client.post('/channels/',headers=a["headers"],json={
            "name":f"matrix {visibility}","slug":f"matrix-{visibility}-{uuid.uuid4().hex[:8]}","visibility":visibility,
        }).raise_for_status().json()["id"]
        if visibility=="public":
            local_client.post(f'/channels/{channel}/join',headers=b["headers"]).raise_for_status()
        else:
            local_client.post(f'/chats/{channel}/members',headers=a["headers"],json={"user_id":b["id"]}).raise_for_status()
        channels[visibility]=channel
    bot=local_client.post('/admin/bots',headers=primary,json={
        'username':'matrix_bot_'+uuid.uuid4().hex[:8],
    }).raise_for_status().json()
    local_client.post(f'/chats/{group}/members',headers=a["headers"],json={"user_id":bot["id"]}).raise_for_status()
    token=local_client.post(f'/admin/bots/{bot["id"]}/tokens',headers=primary,json={
        'name':'matrix read','scopes':['chats:read','messages:read'],
    }).raise_for_status().json()["token"]
    roles={role:user["headers"] for role,user in local_users.items()} | {
        "anonymous":{},"primary":primary,"bot":{"Authorization":f"Bearer {token}"},
    }
    return {"roles":roles,"chats":{"direct":direct,"group":group,**channels}}


def test_openapi_route_policy_inventory(local_client):
    schema=local_client.get('/openapi.json').raise_for_status().json()
    by_policy=json.loads(Path(__file__).with_name('route_inventory.json').read_text())
    inventory={}
    for policy,operations in by_policy.items():
        for key in operations:
            assert key not in inventory, f"Duplicate route policy {key}"
            inventory[key]=policy
    actual={f'{method.upper()} {path}':operation for path,methods in schema['paths'].items()
            for method,operation in methods.items() if method in {"get","post","patch","put","delete"}}
    assert set(actual)==set(inventory), {
        "unclassified":sorted(set(actual)-set(inventory)),
        "obsolete":sorted(set(inventory)-set(actual)),
    }
    for key,operation in actual.items():
        assert bool(operation.get("security"))==(inventory[key] not in {"public","credential_exchange"}), key


@pytest.mark.parametrize("role", ("anonymous","owner","member","outsider","delegate","primary","bot"))
@pytest.mark.parametrize("chat", ("direct","group","public","private"))
@pytest.mark.parametrize("action", ("messages","members","media","write"))
def test_human_chat_role_action_type_matrix(local_client,matrix,role,chat,action):
    cid=matrix["chats"][chat]
    headers=matrix["roles"][role]
    authorized=role in {"owner","member"}
    expected=(201 if action=="write" else 200) if authorized else (401 if role in {"anonymous","bot"} else 403)
    if action=="write":
        response=local_client.post(f"/chats/{cid}/messages",headers=headers,json={
            "content":f"matrix {role} {chat}","client_id":str(uuid.uuid4()),
        })
    else:
        response=local_client.get(f"/chats/{cid}/{action}",headers=headers)
    assert response.status_code==expected,(role,chat,action,response.status_code,response.text)


@pytest.mark.parametrize("role", ("anonymous","owner","member","outsider","delegate","primary","bot"))
def test_admin_vs_primary_matrix(local_client,matrix,role):
    headers=matrix["roles"][role]
    admin=local_client.get('/admin/users',headers=headers)
    expected=200 if role in {"delegate","primary"} else (401 if role in {"anonymous","bot"} else 403)
    assert admin.status_code==expected
    policy=local_client.patch('/admin/storage-policy',headers=headers,json={"max_upload_mb":None})
    expected=200 if role=="primary" else (401 if role in {"anonymous","bot"} else 403)
    assert policy.status_code==expected
    audit=local_client.get('/admin/audit',headers=headers)
    assert audit.status_code==expected


@pytest.mark.parametrize("role", ("anonymous","owner","delegate","primary","bot"))
@pytest.mark.parametrize("chat", ("group","public","private","direct"))
def test_bot_scope_and_membership_matrix(local_client,matrix,role,chat):
    cid=matrix["chats"][chat]
    response=local_client.get(f'/bot/chats/{cid}/messages',headers=matrix["roles"][role])
    assert response.status_code==(200 if role=="bot" and chat=="group" else 403 if role=="bot" else 401)
