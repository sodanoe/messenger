"""Administrators see aggregates, with no file paths or data mutations."""
from tests.support.api import auth


def test_media_diagnostics_roles_and_private_report(client, admin_token, make_user, redis_client):
    delegate, user = make_user(), make_user()
    member, delegated, admin = auth(user), auth(delegate), auth(admin_token)
    role_path = f"/admin/users/{delegate['id']}/role"
    path = "/admin/storage/orphan-report"
    assert client.get(path).status_code == 401
    assert client.get(path,headers=member).status_code == 403
    client.patch(role_path,headers=admin,json={"role":"admin"}).raise_for_status()
    try:
        for headers in (delegated,admin):
            response = client.get(path,headers=headers).raise_for_status()
            assert response.headers["cache-control"] == "private, no-store"
            report = response.json()
            assert isinstance(report["partial"],bool) and report["scanned_entries"]>=0
            assert report["orphan_files"]>=0 and report["orphan_bytes"]>=0
            assert report["quarantine_files"]>=report["purge_eligible_files"]
            assert report["inactive_eligible_count"]>=0 and report["expired_live_count"]>=0
            assert not any(key in report for key in ("paths","users","files","candidates","candidate_paths"))
        redis_client.set(f"admin:storage:diagnostic:{delegate['id']}",4,ex=60)
        assert client.get(path,headers=delegated).status_code == 429
    finally:
        redis_client.delete("admin:storage:diagnostic:all",f"admin:storage:diagnostic:{delegate['id']}")
        client.patch(role_path,headers=admin,json={"role":"member"}).raise_for_status()
