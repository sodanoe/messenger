"""A failed audit insert must not reach Redis, or commit a partial mutation."""
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock, patch

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User
from app.services.admin_user_service import AdminUserService
from app.services.media_policy import apply_overrides


class AuditFailureTests(IsolatedAsyncioTestCase):
    async def test_revoke_sessions_checks_audit_before_invalidating(self):
        db = MagicMock(spec=AsyncSession)
        db.scalar.return_value = User(id=2, username='member', is_admin=False, is_bot=False, auth_epoch=0, factor_session_epoch=0)
        db.flush.side_effect = RuntimeError('audit unavailable')
        with patch('app.services.admin_user_service.get_redis') as redis:
            with self.assertRaisesRegex(RuntimeError, 'audit unavailable'):
                await AdminUserService(db).revoke_sessions(2, User(id=1))
            redis.assert_not_called()
        db.commit.assert_not_awaited()
        event = db.add.call_args.args[0]
        self.assertEqual((event.actor_id, event.target_id, event.action), (1, 2, 'user.revoke_sessions'))

    async def test_media_noop_and_rollback(self):
        db = MagicMock(spec=AsyncSession)
        redis = MagicMock(mget=AsyncMock(), mset=AsyncMock())
        lock = redis.lock.return_value.__aenter__.return_value
        lock.owned = AsyncMock(return_value=True)
        pipe = MagicMock(execute=AsyncMock())
        redis.pipeline.return_value.__aenter__.return_value = pipe
        changes = {'admin:media:quality': 80, 'admin:media:colors': 64}
        redis.mget.return_value = ['80', '64']
        await apply_overrides(db, redis, 1, changes)
        db.add.assert_not_called()
        redis.mset.assert_not_awaited()
        redis.mget.return_value = ['55', None]
        db.flush.side_effect = RuntimeError('insert failed')
        with self.assertRaisesRegex(RuntimeError, 'insert failed'):
            await apply_overrides(db, redis, 1, changes)
        redis.mset.assert_not_awaited()
        db.flush.side_effect = None
        db.commit.side_effect = RuntimeError('commit failed')
        with self.assertRaisesRegex(RuntimeError, 'commit failed'):
            await apply_overrides(db, redis, 1, changes)
        redis.mset.assert_awaited_once_with(changes)
        pipe.set.assert_called_once_with('admin:media:quality', '55')
        pipe.delete.assert_called_once_with('admin:media:colors')
        pipe.execute.assert_awaited_once()
