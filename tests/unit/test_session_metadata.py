"""Coarse device labels and metadata serialization do not contain raw agents."""
from unittest import TestCase
import json

from app.services.session_store import device_info, metadata, render_session, valid_sid


class SessionMetadata(TestCase):
    def test_device_labels_are_coarse(self):
        self.assertEqual(device_info('Mozilla/5.0 (Windows NT 10.0) Chrome/120.0 Safari/537.36'),{'browser':'Chrome','platform':'Windows'})
        self.assertEqual(device_info('Mozilla/5.0 (iPhone) CriOS/120.0 Safari/605.1'),{'browser':'Chrome','platform':'iOS'})
        self.assertEqual(device_info('unknown raw agent secret'),{'browser':None,'platform':None})
        info=json.loads(metadata('unknown raw agent secret',True))
        self.assertNotIn('secret',json.dumps(info))
        self.assertIsNotNone(info['created_at'])
        self.assertIsNone(json.loads(metadata(None,False))['created_at'])

    def test_only_canonical_session_ids_and_known_metadata(self):
        sid='12345678-1234-1234-1234-123456789abc'
        self.assertTrue(valid_sid(sid))
        self.assertFalse(valid_sid('not-a-session'))
        item=render_session(sid,1900000000000,'{"browser":"Firefox","platform":"Linux","secret":"do not return"}')
        self.assertNotIn('secret',item)
        self.assertIsNone(item['created_at'])
        self.assertIsNotNone(item['expires_at'])
