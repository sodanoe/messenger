"""Offline checks for the frontend release-note generator (stdlib only)."""
import json
import unittest

from frontend.scripts.sync_changelog import OUTPUT, current_notes, generate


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
