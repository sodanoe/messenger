"""The production pytest collection and endpoint guards must fail closed."""
from pathlib import Path
from unittest import TestCase
import tempfile

from tests.local.guard import require_local_qa


class LocalQAGuard(TestCase):
    def test_only_disposable_endpoints_and_marker(self):
        with tempfile.TemporaryDirectory(prefix="messenger-local-qa-") as directory:
            root=Path(directory)
            (root/"media").mkdir()
            (root/".qa-marker").write_text("a"*64)
            env={"MESSENGER_LOCAL_QA":"1","MESSENGER_LOCAL_QA_ROOT":directory,
                 "MESSENGER_LOCAL_QA_NONCE":"a"*64,"MEDIA_DIR":str(root/"media"),
                 "BASE_URL":"http://127.0.0.1:18080/api/v1",
                 "SECOND_BASE_URL":"http://127.0.0.1:18081/api/v1",
                 "REDIS_URL":"redis://127.0.0.1:16379/0",
                 "DATABASE_URL":"postgresql+asyncpg://messenger:test@127.0.0.1:15432/messenger"}
            require_local_qa(env)
            for key, value in (("BASE_URL","https://production.example/api/v1"),
                               ("BASE_URL","http://127.0.0.1:8000/api/v1"),
                               ("DATABASE_URL","postgresql+asyncpg://x:y@127.0.0.1:5432/prod"),
                               ("REDIS_URL","redis://127.0.0.1:6379/0"),
                               ("OUTGOING_WEBHOOK_ALLOWED_HOSTS","example.test"),
                               ("MESSENGER_LOCAL_QA_NONCE","invalid"),
                               ("MEDIA_DIR","/non-disposable/media")):
                with self.subTest(key=key):
                    with self.assertRaises(RuntimeError):
                        require_local_qa({**env,key:value})
