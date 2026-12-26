"""Outbound SSRF, TLS pinning, response limits and retry policy without networking."""
import hashlib
import hmac
import socket
import ssl
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

from app.core.outgoing_transport import BlockedTarget, Target, _post_pinned, parse_allowed_hosts, parse_target, send_signed, sign_payload, validated_ips
from app.services.outgoing_webhook_service import first_token
from app.services.outgoing_webhook_worker import Claim, Payload, classify_status, deliver


class OutgoingTransportTests(IsolatedAsyncioTestCase):
    def test_strict_allowlist_and_url_parser(self):
        allowed=parse_allowed_hosts(" Hooks.Example.COM,alerts.example.org ")
        self.assertEqual(parse_target("https://hooks.example.com:443/hook",allowed),Target("hooks.example.com","/hook"))
        for raw in ("*.example.com","localhost","127.0.0.1","127.000.0.1","hooks.example.com:443","https://hooks.example.com"):
            with self.subTest(raw=raw),self.assertRaises(BlockedTarget):
                parse_allowed_hosts(raw)
        for url in (
            "http://hooks.example.com/hook","https://hooks.example.com:8443/hook",
            "https://hooks.example.com.evil.example/hook","https://hooks.example.com@evil.example/hook",
            "https://user@hooks.example.com/hook","https://hooks.example.com/hook?secret=x",
            "https://hooks.example.com/hook#fragment","https://hooks.example.com//evil.example",
            "https://hooks.example.com/%0d%0a","https://hooks.example.com/a b",
            "https://hooks.example.com\\evil.example","https://hooks.example.com./hook",
            "https://127.0.0.1/hook","https://[::1]/hook",
        ):
            with self.subTest(url=url),self.assertRaises(BlockedTarget):
                parse_target(url,allowed)

    def test_public_dns_answers_only_and_mixed_fail_closed(self):
        self.assertEqual(validated_ips(["93.184.216.34","93.184.216.34","2606:4700:4700::1111"]),
                         ["93.184.216.34","2606:4700:4700::1111"])
        for bad in ("127.0.0.1","10.0.0.1","172.16.0.1","192.168.1.1","169.254.169.254",
                    "100.64.0.1","224.0.0.1","0.0.0.0","168.63.129.16","::1","fc00::1","fe80::1",
                    "::ffff:8.8.8.8","2002:7f00:1::","64:ff9b::a00:1","2001::1","ff02::1"):
            with self.subTest(bad=bad),self.assertRaises(BlockedTarget):
                validated_ips(["93.184.216.34",bad])
        with self.assertRaises(BlockedTarget):
            validated_ips([])

    async def test_pins_numeric_ip_verifies_original_tls_and_reads_only_status(self):
        reader=SimpleNamespace(readline=AsyncMock(return_value=b"HTTP/1.1 302 Found\r\n"),read=AsyncMock())
        writer=SimpleNamespace(write=Mock(),drain=AsyncMock(),close=Mock(),wait_closed=AsyncMock(),transport=SimpleNamespace(abort=Mock()))
        connection=AsyncMock(return_value=(reader,writer))
        with patch("app.core.outgoing_transport.asyncio.open_connection",connection):
            status=await _post_pinned(Target("hooks.example.com","/notify"),"93.184.216.34",b"{}",{"X-Messenger-Delivery":"1"})
        self.assertEqual(status,302)
        args,kwargs=connection.await_args
        self.assertEqual(args,("93.184.216.34",443))
        self.assertEqual(kwargs["server_hostname"],"hooks.example.com")
        self.assertEqual(kwargs["flags"],socket.AI_NUMERICHOST)
        self.assertTrue(kwargs["ssl"].check_hostname)
        self.assertEqual(kwargs["ssl"].verify_mode,ssl.CERT_REQUIRED)
        sent=writer.write.call_args.args[0]
        self.assertIn(b"POST /notify HTTP/1.1\r\nHost: hooks.example.com\r\n",sent)
        self.assertTrue(sent.endswith(b"\r\n\r\n{}"))
        reader.read.assert_not_awaited()
        writer.close.assert_called_once()

    async def test_no_follow_redirect_and_signs_exact_body(self):
        hosts=frozenset({"hooks.example.com"})
        body=b'{"text":"event"}'
        with patch("app.core.outgoing_transport.resolve_ips",AsyncMock(return_value=["93.184.216.34"])) as resolve, \
             patch("app.core.outgoing_transport._post_pinned",AsyncMock(return_value=307)) as post:
            self.assertEqual(await send_signed("https://hooks.example.com/hook",hosts,"secret",42,123,body),307)
            resolve.assert_awaited_once_with("hooks.example.com")
            post.assert_awaited_once()
            args=post.await_args.args
            self.assertEqual(args[2],body)
            self.assertEqual(args[3]["X-Messenger-Delivery"],"42")
            expected="sha256="+hmac.new(b"secret",b"123."+body,hashlib.sha256).hexdigest()
            self.assertEqual(args[3]["X-Messenger-Signature"],expected)
            self.assertEqual(sign_payload("secret",123,body),expected)
            with self.assertRaises(BlockedTarget):
                await send_signed("https://notallowed.example.org",hosts,"secret",42,123,body)
            self.assertEqual(post.await_count,1)

    async def test_worker_rechecks_and_never_acts_on_response(self):
        claim=Claim(42,1,1)
        payload=Payload("https://hooks.example.com","secret",b"{}")
        with patch("app.services.outgoing_webhook_worker.load_payload",AsyncMock(return_value=payload)), \
             patch("app.services.outgoing_webhook_worker.get_redis"), \
             patch("app.services.outgoing_webhook_worker.rate_limit",AsyncMock()), \
             patch("app.services.outgoing_webhook_worker.send_signed",AsyncMock(return_value=503)) as send, \
             patch("app.services.outgoing_webhook_worker.finish",AsyncMock()) as finish:
            await deliver(claim)
            finish.assert_awaited_once_with(claim,"http_error",retry=True,http_status=503)
            self.assertEqual(send.await_args.args[3],claim.id)
        with patch("app.services.outgoing_webhook_worker.load_payload",AsyncMock(return_value=None)), \
             patch("app.services.outgoing_webhook_worker.send_signed",AsyncMock()) as send, \
             patch("app.services.outgoing_webhook_worker.finish",AsyncMock()) as finish:
            await deliver(claim)
            send.assert_not_awaited()
            finish.assert_awaited_once_with(claim,"cancelled")
        self.assertEqual(classify_status(204),("delivered",False))
        self.assertEqual(classify_status(302),("http_error",False))
        self.assertEqual(classify_status(429),("http_error",True))
        self.assertEqual(first_token("  !qa  message"),"!qa")


def test_temporary_payload_failure_retries_but_invalid_payload_does_not():
    import asyncio
    from sqlalchemy.exc import OperationalError

    async def run():
        claim = Claim(1, 2, 1)
        for error, retry in [(OperationalError("SELECT", {}, Exception()), True), (ValueError("invalid"), False)]:
            with patch("app.services.outgoing_webhook_worker.load_payload", AsyncMock(side_effect=error)), \
                 patch("app.services.outgoing_webhook_worker.finish", AsyncMock()) as finish, \
                 patch("app.services.outgoing_webhook_worker.send_signed", AsyncMock()) as send:
                await deliver(claim)
                finish.assert_awaited_once_with(claim, "payload_error", **({"retry": True} if retry else {}))
                send.assert_not_awaited()
    asyncio.run(run())
