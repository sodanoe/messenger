"""Small direct tests for server role predicates, suited to mutation testing."""
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.core.config import settings
from app.core.server_roles import is_primary_admin, is_server_admin


@pytest.mark.parametrize("username,delegated,bot,primary,admin", [
    ("root",False,False,True,True),
    ("root",True,False,True,True),
    ("ROOT",False,False,False,False),
    ("peer",True,False,False,True),
    ("peer",False,False,False,False),
    ("root",False,True,False,False),
    ("peer",False,True,False,False),
])
def test_role_predicates(username,delegated,bot,primary,admin):
    user=SimpleNamespace(username=username,is_admin=delegated,is_bot=bot)
    with patch.object(settings,"ADMIN_USERNAME","root"):
        assert is_primary_admin(user) is primary
        assert is_server_admin(user) is admin


def test_legacy_user_without_bot_flag():
    user=SimpleNamespace(username="root",is_admin=False)
    with patch.object(settings,"ADMIN_USERNAME","root"):
        assert is_primary_admin(user)
        assert is_server_admin(user)
