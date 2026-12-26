"""Generate presentation metadata for both independent Docker build contexts.

The canonical public brand is frontend/src/branding.json. Technical product
IDs, storage keys, cookies, URLs, protocol names and PWA identity are unchanged.
"""
import argparse
import json
from pathlib import Path
import re
import unicodedata


ROOT = Path(__file__).resolve().parents[2]
FIELDS = {"name": 64, "short_name": 32, "wordmark": 64, "description": 160}
ICONS = {"favicon", "apple_touch_icon", "icon_192", "icon_512"}


def load_brand(root: Path = ROOT) -> dict:
    public = root / "frontend/public"
    data = json.loads((root / "frontend/src/branding.json").read_text(encoding="utf-8"))
    if not isinstance(data, dict) or set(data) != FIELDS.keys() | ICONS:
        raise ValueError("Brand fields must match the documented configuration")
    for field, limit in FIELDS.items():
        value = data[field]
        if (not isinstance(value, str) or not 1 <= len(value) <= limit or value != value.strip()
                or any(unicodedata.category(char).startswith("C") for char in value)):
            raise ValueError(f"Invalid branding text: {field}")
    for field in ICONS:
        value = data[field]
        # Only same-origin relative asset paths, no traversal or remote icons.
        extension = r"(?:svg|png)" if field == "favicon" else "png"
        if (not isinstance(value, str)
                or not re.fullmatch(r"/(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_.-]+\." + extension, value)):
            raise ValueError(f"Invalid local brand icon: {field}")
        target = public / value.lstrip("/")
        if not target.is_file() or not target.resolve().is_relative_to(public.resolve()):
            raise ValueError(f"Missing brand icon: {field}")
    return data


def generated_files(root: Path = ROOT) -> dict[Path, str]:
    brand = load_brand(root)
    manifest = {
        "name": brand["name"],
        "short_name": brand["short_name"],
        "description": brand["description"],
        # Existing installed PWA identity: start_url "/", implicit ID/scope.
        "start_url": "/",
        "display": "standalone",
        "background_color": "#0d1117",
        "theme_color": "#161b27",
        "orientation": "portrait",
        "icons": [
            {"src": brand["icon_192"], "sizes": "192x192", "type": "image/png"},
            {"src": brand["icon_512"], "sizes": "512x512", "type": "image/png"},
            {"src": brand["icon_512"], "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
        ],
    }
    # Generated Python ships inside the backend context without copying the
    # frontend or requiring an operator to change their private build script.
    python = (
        '"""Generated public branding. Run python3 frontend/scripts/sync_branding.py."""\n\n'
        f"BRAND_NAME = {brand['name']!r}\n"
    )
    return {
        root / "frontend/public/manifest.json": json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        root / "app/core/branding.py": python,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Fail if generated metadata is stale")
    args = parser.parse_args()
    for path, content in generated_files().items():
        if args.check:
            if not path.is_file() or path.read_text(encoding="utf-8") != content:
                raise SystemExit(f"Brand metadata is stale: {path.relative_to(ROOT)}")
        else:
            path.write_text(content, encoding="utf-8")
    print("Brand metadata OK")


if __name__ == "__main__":
    main()
