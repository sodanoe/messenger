"""A brand is presentation only, with deterministic independent build metadata."""
import ast
import json
import shutil

import pytest

from frontend.scripts.sync_branding import ROOT, generated_files, load_brand


def test_generated_branding_current_and_pwa_identity_stable():
    brand = load_brand()
    for path, content in generated_files().items():
        assert path.read_text(encoding="utf-8") == content
    manifest = json.loads((ROOT / "frontend/public/manifest.json").read_text())
    assert manifest["name"] == brand["name"]
    assert manifest["short_name"] == brand["short_name"]
    assert manifest["start_url"] == "/"
    assert "id" not in manifest and "scope" not in manifest


def test_alternate_brand_metadata_and_local_icons(tmp_path):
    shutil.copytree(ROOT / "frontend/public", tmp_path / "frontend/public")
    config = tmp_path / "frontend/src/branding.json"
    config.parent.mkdir()
    brand = {**load_brand(), "name": 'Nova & "Lab" <QA>', "short_name": "Nova",
             "wordmark": "nova!", "description": "A test brand", "favicon": "/icons/icon-192.png"}
    config.write_text(json.dumps(brand))
    files = generated_files(tmp_path)
    manifest = json.loads(files[tmp_path / "frontend/public/manifest.json"])
    assert manifest["name"] == brand["name"] and manifest["start_url"] == "/"
    python = ast.parse(files[tmp_path / "app/core/branding.py"])
    assignment = python.body[-1]
    assert assignment.targets[0].id == "BRAND_NAME"
    assert ast.literal_eval(assignment.value) == brand["name"]
    for invalid in ("https://example.test/icon.png", "//example.test/icon.png", "/../x.png", "/absent.png"):
        config.write_text(json.dumps({**brand, "favicon":invalid}))
        with pytest.raises(ValueError):
            load_brand(tmp_path)
    config.write_text(json.dumps({**brand, "name":"oops\n"}))
    with pytest.raises(ValueError):
        load_brand(tmp_path)
