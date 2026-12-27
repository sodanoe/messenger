"""Generate the frontend's release notes from the canonical root CHANGELOG.md."""
from __future__ import annotations

import argparse
from datetime import date
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "CHANGELOG.md"
RELEASE = ROOT / "frontend/src/release.json"
OUTPUT = ROOT / "frontend/src/changelog.generated.json"
PUBLIC_SOURCE = ROOT / "frontend/public/CHANGELOG.txt"
SUMMARY_HEADINGS = {"Summary (RU)": "ru", "Summary (EN)": "en"}
HEADER = re.compile(r"^## \[(\d+\.\d+\.\d+)\] — (\d{4}-\d{2}-\d{2})$")
SECTION = re.compile(r"^### (.+)$")
ITEM = re.compile(r"^[-*] (.+)$")


def parse_changelog(text: str) -> list[dict]:
    releases = []
    current = None
    section = None
    in_releases = False
    unpublished = False
    for line in text.splitlines():
        if line.startswith("## "):
            in_releases = True
            unpublished = line == "## [Unreleased]"
            current = None
            section = None
            if unpublished:
                continue
            match = HEADER.fullmatch(line)
            if not match:
                raise ValueError(f"Invalid release heading: {line}")
            version, day = match.groups()
            date.fromisoformat(day)
            current = {"version": version, "date": day, "sections": []}
            releases.append(current)
            continue
        if not in_releases or unpublished or current is None or not line.strip():
            continue
        if match := SECTION.fullmatch(line):
            heading = match.group(1)
            section = {"heading": heading, "items": []}
            if heading in SUMMARY_HEADINGS:
                language = SUMMARY_HEADINGS[heading]
                summaries = current.setdefault("summary", {})
                if language in summaries:
                    raise ValueError(f"Duplicate {heading} in {current['version']}")
                summaries[language] = section["items"]
            elif heading.startswith("Summary"):
                raise ValueError(f"Invalid summary heading: {heading}")
            else:
                current["sections"].append(section)
            continue
        item = ITEM.fullmatch(line)
        if item:
            if section is None:
                section = {"heading": "Notes", "items": []}
                current["sections"].append(section)
            section["items"].append(item.group(1))
        elif line.startswith(("  ", "\t")) and section and section["items"]:
            section["items"][-1] += " " + line.strip()
        elif section and section["heading"] in SUMMARY_HEADINGS:
            raise ValueError(f"Summary must use bullets in {current['version']}")
        else:
            # The first historical release has prose rather than headings.
            if section is None or section["heading"] != "Notes":
                section = {"heading": "Notes", "items": []}
                current["sections"].append(section)
            section["items"].append(line.strip())
    versions = [tuple(map(int, release["version"].split("."))) for release in releases]
    if not versions or any(left <= right for left, right in zip(versions, versions[1:])):
        raise ValueError("Changelog releases must be unique and newest first")
    if any(not entry["sections"] or any(not part["items"] for part in entry["sections"]) for entry in releases):
        raise ValueError("Every release section must contain release notes")
    for release in releases:
        if "summary" not in release:
            continue
        summary = release["summary"]
        if set(summary) != {"ru", "en"} or not 1 <= len(summary["ru"]) == len(summary["en"]) <= 3:
            raise ValueError(f"Release {release['version']} needs paired RU/EN summary bullets (1–3 each)")
        if any(not item.strip() or len(item) > 300 for items in summary.values() for item in items):
            raise ValueError(f"Release {release['version']} summary items must be 1–300 characters")
    return releases


def generate(text: str, current_version: str, *, require_latest_summary: bool = False) -> dict:
    normalized = text.replace("\r\n", "\n")
    releases = parse_changelog(normalized)
    if releases[0]["version"] != current_version:
        raise ValueError(f"Latest changelog {releases[0]['version']} differs from release.json {current_version}")
    if require_latest_summary and "summary" not in releases[0]:
        raise ValueError(f"Latest changelog {current_version} needs paired RU/EN summaries")
    return {
        "source_sha256": hashlib.sha256(normalized.encode("utf-8")).hexdigest(),
        "releases": releases,
    }


def current_notes() -> dict:
    return generate(SOURCE.read_text(encoding="utf-8"), json.loads(RELEASE.read_text(encoding="utf-8"))["version"],
                    require_latest_summary=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Fail if the checked-in JSON is stale")
    args = parser.parse_args()
    source = SOURCE.read_text(encoding="utf-8").replace("\r\n", "\n")
    expected = generate(source, json.loads(RELEASE.read_text(encoding="utf-8"))["version"], require_latest_summary=True)
    if args.check:
        if (not OUTPUT.is_file() or json.loads(OUTPUT.read_text(encoding="utf-8")) != expected
                or not PUBLIC_SOURCE.is_file() or PUBLIC_SOURCE.read_bytes() != source.encode("utf-8")):
            parser.exit(1, "Release notes or raw changelog are out of date; run python3 frontend/scripts/sync_changelog.py\n")
        print(f"Release notes and raw changelog OK: {len(expected['releases'])} versions")
    else:
        OUTPUT.write_text(json.dumps(expected, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        PUBLIC_SOURCE.write_bytes(source.encode("utf-8"))


if __name__ == "__main__":
    main()
