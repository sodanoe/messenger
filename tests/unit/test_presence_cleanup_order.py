"""A normal disconnect persists activity before publishing offline presence."""
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from app.ws.session import WsSession


class PresenceCleanupOrder(IsolatedAsyncioTestCase):
    async def test_persist_before_remove_lease_and_offline_event(self):
        events=[]
        session=WsSession(1,SimpleNamespace(),SimpleNamespace())
        session.last_active_at=datetime.now(timezone.utc)
        async def persist(user_id,stamp):
            self.assertEqual(user_id,1)
            self.assertEqual(stamp,session.last_active_at)
            events.append('persist')
        async def leave(*,leave=False):
            self.assertTrue(leave)
            events.append('leave')
            return 0
        async def notify(*args):
            events.append('offline')
        session._presence=AsyncMock(side_effect=leave)
        session.notifier.user_offline=AsyncMock(side_effect=notify)
        with (
            patch('app.ws.session.manager.disconnect',new=AsyncMock()),
            patch('app.ws.session.record_last_activity',new=AsyncMock(side_effect=persist)),
            patch('app.ws.session.get_accepted_contact_ids',new=AsyncMock(return_value=[])),
        ):
            await session.cleanup()
        self.assertEqual(events,['persist','leave','offline'])
