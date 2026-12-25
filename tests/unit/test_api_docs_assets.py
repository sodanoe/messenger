"""Offline unit checks for the pinned API docs package extractor."""

import base64
import hashlib
import io
import tarfile
import unittest
from unittest.mock import patch

from app.scripts.fetch_api_docs import fetch_package


def archive_bytes(*, symlink=False):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        info = tarfile.TarInfo("package/asset.js")
        if symlink:
            info.type = tarfile.SYMTYPE
            info.linkname = "../secret"
            archive.addfile(info)
        else:
            data = b"test JS"
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
        ignored = tarfile.TarInfo("../../unexpected")
        ignored.size = 3
        archive.addfile(ignored, io.BytesIO(b"bad"))
    return buffer.getvalue()


def digest(data):
    return base64.b64encode(hashlib.sha512(data).digest()).decode()


class ApiDocsAssets(unittest.TestCase):
    def test_extract_only_named_regular_assets(self):
        data = archive_bytes()
        with patch("app.scripts.fetch_api_docs.urlopen", return_value=io.BytesIO(data)):
            result = fetch_package("https://example.invalid/test.tgz", digest(data), {
                "package/asset.js": "asset.js",
            })
        self.assertEqual(result, {"asset.js": b"test JS"})

    def test_reject_modified_tarball_before_extracting(self):
        data = archive_bytes()
        with patch("app.scripts.fetch_api_docs.urlopen", return_value=io.BytesIO(data)):
            with self.assertRaisesRegex(ValueError, "integrity check failed"):
                fetch_package("https://example.invalid/test.tgz", digest(b"different"), {})

    def test_reject_symlink_even_with_valid_digest(self):
        data = archive_bytes(symlink=True)
        with patch("app.scripts.fetch_api_docs.urlopen", return_value=io.BytesIO(data)):
            with self.assertRaisesRegex(ValueError, "Invalid API docs asset"):
                fetch_package("https://example.invalid/test.tgz", digest(data), {
                    "package/asset.js": "asset.js",
                })
