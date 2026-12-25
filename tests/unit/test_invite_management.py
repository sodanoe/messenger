"""Clock checks after row locking, correct legacy status and redaction."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, Mock

from app.repositories.invite_repo import InviteRepository
from app.services.invite_service import InviteService, invite_status


class InviteStatusTests(TestCase):
    def test_expiry_and_legacy_status(self):
        now=datetime.now(timezone.utc)
        invite=SimpleNamespace(id=1,code='legacy',created_by=2,used_by=None,used_at=None,created_at=None,expires_at=None,revoked_at=None)
        self.assertEqual(invite_status(invite,now),'active')
        self.assertEqual(InviteService.serialize(invite,'admin',None,now)['code'],'legacy')
        invite.expires_at=now
        self.assertEqual(invite_status(invite,now),'expired')
        self.assertIsNone(InviteService.serialize(invite,'admin',None,now)['code'])
        invite.revoked_at=now-timedelta(seconds=1)
        self.assertEqual(invite_status(invite,now),'revoked')
        self.assertIsNone(InviteService.serialize(invite,'admin',None,now)['code'])
        invite.revoked_at=None
        invite.used_at=now-timedelta(seconds=2)
        self.assertEqual(invite_status(invite,now),'used')
        self.assertIsNone(InviteService.serialize(invite,'admin',None,now)['code'])


class InviteRepositoryTests(IsolatedAsyncioTestCase):
    async def test_expired_code_is_rejected_after_row_lock(self):
        session=Mock()
        session.execute=AsyncMock(return_value=Mock())
        invite=SimpleNamespace(expires_at=datetime.now(timezone.utc)-timedelta(seconds=1))
        session.execute.return_value.scalar_one_or_none.return_value=invite
        repo=InviteRepository(session)
        self.assertIsNone(await repo.get_unused('expired'))
        query=str(session.execute.await_args.args[0])
        self.assertIn('FOR UPDATE',query)
        self.assertIn('revoked_at IS NULL',query)
        invite.expires_at=None
        self.assertIs(await repo.get_unused('legacy'),invite)
        invite.expires_at=datetime.now(timezone.utc)+timedelta(hours=1)
        self.assertIs(await repo.get_unused('active'),invite)
