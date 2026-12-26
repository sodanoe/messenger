"""Runnable example clients use HTTPS/loopback and never redirect credentials."""
import json
from unittest import TestCase
from unittest.mock import Mock

from examples.http_api import ApiClient, NoRedirect, api_base


class ExampleClients(TestCase):
    def test_api_base_and_unsafe_urls(self):
        self.assertEqual(api_base("https://messenger.example.org/"),"https://messenger.example.org/api/v1")
        self.assertEqual(api_base("http://127.0.0.1:8080/api/v1/"),"http://127.0.0.1:8080/api/v1")
        for value in ("http://example.org","https://user:pass@example.org","https://example.org?token=bad",
                      "https://example.org#fragment","https://example.org/other","file:///tmp/x"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                api_base(value)

    def test_no_redirect_or_token_in_url(self):
        client = ApiClient("https://messenger.example.org","test-key")
        response = Mock(read=Mock(return_value=b'{"id":42}'))
        context = Mock()
        context.__enter__ = Mock(return_value=response)
        context.__exit__ = Mock(return_value=False)
        client.opener.open = Mock(return_value=context)
        self.assertEqual(client.request("/hooks/incoming","POST",{"text":"QA"}),{"id":42})
        req = client.opener.open.call_args.args[0]
        self.assertEqual(req.full_url,"https://messenger.example.org/api/v1/hooks/incoming")
        self.assertEqual(req.headers["Authorization"],"Bearer test-key")
        self.assertEqual(json.loads(req.data),{"text":"QA"})
        self.assertIsNone(NoRedirect().redirect_request(req,None,302,"",{},"https://other.example"))
