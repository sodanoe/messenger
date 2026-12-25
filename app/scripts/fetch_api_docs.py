"""Fetch pinned official frontend packages at build/setup time, never at runtime.

The npm integrity values are SHA-512 digests for the exact published tarballs.
Only named regular files are copied; no npm scripts or tar extraction run.
"""

import argparse
import base64
import hashlib
import io
import json
import tarfile
from pathlib import Path
from urllib.request import urlopen

PACKAGES = (
    (
        "https://registry.npmjs.org/swagger-ui-dist/-/swagger-ui-dist-5.36.0.tgz",
        "Lt6/Kb0gXmLdiabLhvso4VdJP9V7qJWB0zh0gzeXUV3+CMOTzMmvpJRSXN7EAjfwixwmoi9ezDbLHiexC7lA9A==",
        {
            "package/swagger-ui-bundle.js": "swagger-ui-bundle.js",
            "package/swagger-ui.css": "swagger-ui.css",
            "package/favicon-32x32.png": "favicon-32x32.png",
            "package/LICENSE": "swagger-LICENSE",
            "package/NOTICE": "swagger-NOTICE",
        },
    ),
    (
        "https://registry.npmjs.org/redoc/-/redoc-3.4.2.tgz",
        "ciRhK/aJcEIEZNnKntyDSrYMKpFX6bRPIOBuBkUu2lR0CfUKRJmRPTps3tVNP0sYkwvIdS+i6sVHHLfVGzOgnA==",
        {
            "package/bundles/redoc.standalone.js": "redoc.standalone.js",
            "package/LICENSE": "redoc-LICENSE",
        },
    ),
)
MAX_PACKAGE_SIZE = 64 * 1024 * 1024
DEFAULT_DIRECTORY = Path(__file__).resolve().parents[1] / "_docs_assets"


def fetch_package(url: str, integrity: str, files: dict[str, str]) -> dict[str, bytes]:
    with urlopen(url, timeout=90) as response:
        data = response.read(MAX_PACKAGE_SIZE + 1)
    if len(data) > MAX_PACKAGE_SIZE or hashlib.sha512(data).digest() != base64.b64decode(integrity):
        raise ValueError(f"API docs package integrity check failed: {url}")
    result = {}
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
        for source, target in files.items():
            info = archive.getmember(source)
            if not info.isfile() or info.size > MAX_PACKAGE_SIZE:
                raise ValueError(f"Invalid API docs asset: {source}")
            with archive.extractfile(info) as asset:
                result[target] = asset.read()
        for source, target in files.items():
            if not source.endswith(".js"):
                continue
            for suffix in (".LICENSE.txt", ".license.txt"):
                try:
                    info = archive.getmember(source + suffix)
                except KeyError:
                    continue
                if not info.isfile() or info.size > MAX_PACKAGE_SIZE:
                    raise ValueError("Invalid API docs license asset")
                with archive.extractfile(info) as asset:
                    result[target + suffix] = asset.read()
    return result


def prepare(output: Path) -> None:
    marker = output / "manifest.json"
    versions = {url: digest for url, digest, _ in PACKAGES}
    required = {filename for _, _, files in PACKAGES for filename in files.values()}
    if marker.is_file() and all((output / name).is_file() for name in required):
        if json.loads(marker.read_text()) == versions:
            return
    assets = {}
    for url, digest, files in PACKAGES:
        assets.update(fetch_package(url, digest, files))
    output.mkdir(parents=True, exist_ok=True)
    for name, content in assets.items():
        (output / name).write_bytes(content)
    marker.write_text(json.dumps(versions, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", nargs="?", type=Path, default=DEFAULT_DIRECTORY)
    prepare(parser.parse_args().output)
