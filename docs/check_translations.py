#!/usr/bin/env python3
"""Check reviewed RU/EN Markdown pairs without external dependencies."""
import argparse
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "docs" / "translations.json"
GITHUB_BLOB = "https://github.com/sodanoe/messenger/blob/master/"
LINK = re.compile(r"!?\[[^\]\n]+\]\(([^\s)]+)(?:\s+\"[^\"]*\")?\)")


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def links(path: Path) -> set[Path]:
    result = set()
    fence = None
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.lstrip()
        match = re.match(r"(`{3,}|~{3,})", stripped)
        if match:
            token = match.group(1)
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence):
                fence = None
            continue
        if fence:
            continue
        for match in LINK.finditer(line):
            target = urlsplit(match.group(1))
            if target.scheme or target.netloc or not target.path:
                continue
            result.add((path.parent / unquote(target.path)).resolve())
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refresh", action="store_true", help="Record fingerprints after reviewing both translations")
    args = parser.parse_args()
    pairs = json.loads(MANIFEST.read_text(encoding="utf-8"))
    errors = []
    for pair in pairs:
        ru, en = ((ROOT / pair[lang]).resolve() for lang in ("ru", "en"))
        if ru == en or any(not p.is_relative_to(ROOT) or p.suffix != ".md" for p in (ru, en)):
            errors.append("Invalid language pair paths")
            continue
        for path, other, lang in ((ru, en, "ru"), (en, ru, "en")):
            if not path.is_file():
                errors.append(f"{path.relative_to(ROOT)}: missing file")
                continue
            targets = links(path)
            lines = path.read_text(encoding="utf-8").splitlines()
            switch = lines[2] if len(lines) > 2 else ""
            if f"]({GITHUB_BLOB}{other.relative_to(ROOT).as_posix()})" not in switch:
                errors.append(f"{path.relative_to(ROOT)}: missing canonical GitHub language switch")
            if other.resolve() not in targets:
                errors.append(f"{path.relative_to(ROOT)}: missing language switch to {other.relative_to(ROOT)}")
            for target in sorted(targets):
                if not target.is_relative_to(ROOT) or not target.exists():
                    errors.append(f"{path.relative_to(ROOT)}: missing or external relative link {target}")
            sha = digest(path)
            if args.refresh:
                pair[f"{lang}_sha256"] = sha
            elif pair.get(f"{lang}_sha256") != sha:
                errors.append(f"{path.relative_to(ROOT)}: changed since bilingual review; update the other language and refresh")
    if errors:
        raise SystemExit("\n".join(errors))
    if args.refresh:
        MANIFEST.write_text(json.dumps(pairs, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"OK: {len(pairs)} reviewed language pairs and relative links")


if __name__ == "__main__":
    main()
