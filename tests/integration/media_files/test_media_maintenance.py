"""Role and request contracts; destructive behavior is tested only on fixtures."""
from tests.support.api import auth


def test_maintenance_primary_only_and_no_arbitrary_paths(client, admin_token, make_user, redis_client):
    regular, delegate = make_user(), make_user()
    member, delegated, admin = auth(regular), auth(delegate), auth(admin_token)
    role_path=f"/admin/users/{delegate['id']}/role"
    preview="/admin/storage/orphan-preview"
    execute="/admin/storage/orphan-execute"
    body={"action":"quarantine","ticket":"A"*43,"confirm":True,"password":"local-test-password"}
    assert client.post(preview,json={"action":"quarantine"}).status_code==401
    assert client.post(preview,headers=member,json={"action":"quarantine"}).status_code==403
    client.patch(role_path,headers=admin,json={"role":"admin"}).raise_for_status()
    try:
        assert client.post(preview,headers=delegated,json={"action":"quarantine"}).status_code==403
        assert client.post(execute,headers=delegated,json=body).status_code==403
        assert client.post(preview,headers=admin,json={"action":"quarantine","path":"/etc/passwd"}).status_code==422
        invalid = client.post(execute,headers=admin,json={**body,"confirm":False})
        assert invalid.status_code==422 and "local-test-password" not in invalid.text
        assert client.post(execute,headers=admin,json=body).status_code==410
        response=client.post(preview,headers=admin,json={"action":"purge"}).raise_for_status()
        assert response.headers["cache-control"]=="private, no-store"
        assert set(response.json())=={"action","ticket","expires_in","count","bytes","partial"}
    finally:
        redis_client.delete("admin:storage:diagnostic:all")
        client.patch(role_path,headers=admin,json={"role":"member"}).raise_for_status()
