"""Disposable ASGI app for exercising the real worker without any external egress.

Deliberately separate from application code. Only an explicitly enabled
loopback test stack with the reserved .invalid hostname is accepted.
"""
import json
import os
from pathlib import Path
from tempfile import gettempdir
from urllib.parse import urlparse

from app.core.outgoing_transport import parse_target, sign_payload


def require_disposable() -> Path:
    if os.environ.get("QA_OUTGOING_MOCK") != "1":
        raise RuntimeError("Explicit QA_OUTGOING_MOCK=1 required")
    if os.environ.get("OUTGOING_WEBHOOK_ALLOWED_HOSTS") != "hooks.example.invalid":
        raise RuntimeError("Only reserved .invalid QA destination is allowed")
    for key,default in (("DATABASE_URL",5432),("REDIS_URL",6379)):
        url=urlparse(os.environ.get(key,""))
        if url.hostname not in ("127.0.0.1","localhost") or url.port in (None,default):
            raise RuntimeError("Disposable non-default loopback DB/Redis required")
    path=Path(os.environ["QA_OUTGOING_CAPTURE"]).resolve()
    if not path.is_relative_to(Path(gettempdir()).resolve()):
        raise RuntimeError("QA capture must be in a temporary directory")
    return path


async def fake_send_signed(url,allowed_hosts,secret,delivery_id,timestamp,body):
    capture=require_disposable()
    target=parse_target(url,allowed_hosts)
    assert target.host=="hooks.example.invalid", "Never contact a real recipient"
    data=json.loads(body)
    prior=[json.loads(line) for line in capture.read_text().splitlines()] if capture.exists() else []
    status=503 if data["text"]=="!qa retry" and not any(item["delivery_id"]==delivery_id for item in prior) else 200
    record={"delivery_id":delivery_id,"timestamp":timestamp,"signature":sign_payload(secret,timestamp,body),
            "body":body.decode(),"status":status}
    fd=os.open(capture,os.O_APPEND|os.O_CREAT|os.O_WRONLY,0o600)
    try:
        os.write(fd,(json.dumps(record)+"\n").encode())
    finally:
        os.close(fd)
    return status


# Uvicorn imports this test-only app explicitly; default app.main has no
# test flag, mock endpoint, injected recorder or transport override.
require_disposable()
from app.services import outgoing_webhook_worker  # noqa: E402

outgoing_webhook_worker.send_signed=fake_send_signed
from app.main import app as app  # noqa: E402
