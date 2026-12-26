import os
import pytest

from tests.local.guard import require_local_qa


@pytest.fixture(scope="session", autouse=True)
def require_disposable_runner():
    require_local_qa(os.environ)


@pytest.fixture(scope="session")
def local_client():
    import httpx

    require_local_qa(os.environ)
    with httpx.Client(base_url=os.environ["BASE_URL"], timeout=10, trust_env=False) as client:
        yield client


@pytest.fixture(scope="session")
def local_admin(local_client):
    response=local_client.post('/auth/login',json={
        'username':os.environ['ADMIN_USERNAME'],'password':os.environ['ADMIN_PASSWORD'],
    })
    response.raise_for_status()
    return response.json()['access_token']


@pytest.fixture(scope="session")
def local_users(local_client, local_admin):
    import secrets

    admin={'Authorization':f'Bearer {local_admin}'}
    def create():
        invite=local_client.post('/auth/invite',headers=admin).raise_for_status().json()['code']
        username='qa_local_'+secrets.token_hex(5)
        password=secrets.token_hex(16)
        token=local_client.post('/auth/register',json={
            'username':username,'password':password,'invite_code':invite,
        }).raise_for_status().json()['access_token']
        headers={'Authorization':f'Bearer {token}'}
        user=local_client.get('/users/me',headers=headers).raise_for_status().json()
        return {'id':user['id'],'username':username,'token':token,'headers':headers}
    # All data is destroyed with the disposable container, even after failures.
    return {role:create() for role in ('owner','member','outsider','delegate')}
