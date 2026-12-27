"""Offline checks for the frontend release-note generator (stdlib only)."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from frontend.scripts import sync_changelog
from frontend.scripts.sync_changelog import OUTPUT, PUBLIC_SOURCE, SOURCE, current_notes, generate


EXAMPLE = """# History

## [Unreleased]
- Not public yet.

## [0.9.18] — 2026-12-25
### Added
- New `feature`
  with a continuation.
### Fixed
- Fixed issue <script>example</script>.

## [0.9.0] — 2026-12-24
Legacy release paragraph.
- First change.
"""


class ChangelogTests(unittest.TestCase):
    def test_published_snapshot_matches_source(self):
        self.assertEqual(json.loads(OUTPUT.read_text(encoding="utf-8")), current_notes())

    def test_public_source_exact(self):
        raw = PUBLIC_SOURCE.read_bytes()
        self.assertEqual(raw, SOURCE.read_text(encoding="utf-8").encode("utf-8"))
        self.assertEqual(hashlib.sha256(raw).hexdigest(), current_notes()["source_sha256"])

    def test_summary_pair_separate_from_technical_history(self):
        paired = EXAMPLE.replace("### Added", "### Summary (RU)\n- Коротко\n### Summary (EN)\n- Brief\n### Added", 1)
        result = generate(paired, "0.9.18", require_latest_summary=True)
        self.assertEqual(result["releases"][0]["summary"], {"ru": ["Коротко"], "en": ["Brief"]})
        baseline = generate(EXAMPLE, "0.9.18")["releases"]
        self.assertEqual([{k:v for k,v in entry.items() if k != "summary"} for entry in result["releases"]], baseline)
        for malformed in (
            paired.replace("### Summary (EN)\n- Brief\n", ""),
            paired.replace("### Summary (EN)", "### Summary (FR)"),
            paired.replace("### Summary (EN)", "### Summary (RU)"),
            paired.replace("- Brief", "- Brief\n- Extra"),
            paired.replace("- Brief", ""),
            paired.replace("- Brief", "Brief"),
            paired.replace("- Brief", "- " + "x" * 301),
            EXAMPLE,
        ):
            with self.subTest(malformed=malformed), self.assertRaises(ValueError):
                generate(malformed, "0.9.18", require_latest_summary=True)

    def test_check_rejects_missing_or_corrupted_artifacts(self):
        with tempfile.TemporaryDirectory() as directory:
            raw = Path(directory) / "CHANGELOG.txt"
            generated = Path(directory) / "notes.json"
            expected = current_notes()
            generated.write_text(json.dumps(expected), encoding="utf-8")
            with patch.object(sync_changelog, "PUBLIC_SOURCE", raw), patch.object(sync_changelog, "OUTPUT", generated), patch("sys.argv", ["sync_changelog.py", "--check"]):
                with self.assertRaises(SystemExit) as missing:
                    sync_changelog.main()
                self.assertEqual(missing.exception.code, 1)
                raw.write_bytes(PUBLIC_SOURCE.read_bytes() + b"corrupted")
                with self.assertRaises(SystemExit) as corrupt:
                    sync_changelog.main()
                self.assertEqual(corrupt.exception.code, 1)
                raw.write_bytes(PUBLIC_SOURCE.read_bytes())
                missing_pair = current_notes()
                del missing_pair["releases"][0]["summary"]["en"]
                generated.write_text(json.dumps(missing_pair), encoding="utf-8")
                with self.assertRaises(SystemExit) as stale:
                    sync_changelog.main()
                self.assertEqual(stale.exception.code, 1)

    def test_legacy_and_structured_notes(self):
        result = generate(EXAMPLE, "0.9.18")
        releases = result["releases"]
        self.assertEqual([r["version"] for r in releases], ["0.9.18", "0.9.0"])
        self.assertEqual(releases[0]["sections"][0], {
            "heading": "Added", "items": ["New `feature` with a continuation."],
        })
        self.assertEqual(releases[0]["sections"][1]["items"], ["Fixed issue <script>example</script>."])
        self.assertEqual(releases[1]["sections"], [{
            "heading": "Notes", "items": ["Legacy release paragraph.", "First change."],
        }])
        self.assertEqual(result, generate(EXAMPLE.replace("\n", "\r\n"), "0.9.18"))

    def test_reject_stale_duplicate_or_invalid_release(self):
        for text, version in (
            (EXAMPLE, "0.9.19"),
            (EXAMPLE.replace("0.9.0]", "0.9.18]"), "0.9.18"),
            (EXAMPLE.replace("0.9.0]", "0.9.19]"), "0.9.18"),
            (EXAMPLE.replace("2026-12-24", "2026-13-24"), "0.9.18"),
        ):
            with self.subTest(version=version, text=text), self.assertRaises(ValueError):
                generate(text, version)


if __name__ == "__main__":
    unittest.main()
