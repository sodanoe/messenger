"""Install explicitly pinned Linux/amd64 QA tools in a private local cache."""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import shutil
import subprocess
import tarfile
import tempfile

LOCK = Path(__file__).with_name("tools.lock.json")
CACHE = Path.home() / ".cache/messenger-local-qa/bin"


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def install(name: str, spec: dict) -> None:
    target=CACHE/name
    metadata=CACHE/f"{name}.json"
    if target.is_file() and metadata.is_file():
        saved=json.loads(metadata.read_text())
        if saved.get("artifact_sha256")==spec["sha256"] and saved.get("binary_sha256")==digest(target):
            print(f"PASS: {name} {spec['version']} verified in cache",flush=True)
            return
    with tempfile.TemporaryDirectory(prefix="messenger-qa-tool-") as directory:
        archive=Path(directory)/"asset"
        subprocess.run(["curl","-fL","--retry","2","--connect-timeout","10","--max-time","240",
                        "-o",str(archive),spec["url"]],check=True)
        if digest(archive)!=spec["sha256"]:
            raise RuntimeError(f"Refusing unexpected {name} artifact")
        binary=Path(directory)/name
        if spec["member"] is None:
            shutil.copyfile(archive,binary)
        else:
            with tarfile.open(archive,mode="r:gz") as tar:
                matches=[item for item in tar.getmembers() if item.isfile() and Path(item.name).name==spec["member"]]
                if len(matches)!=1 or matches[0].size>256*1024**2:
                    raise RuntimeError(f"Unexpected {name} archive")
                with tar.extractfile(matches[0]) as src, binary.open("wb") as out:
                    shutil.copyfileobj(src,out)
        binary.chmod(0o700)
        CACHE.mkdir(mode=0o700,parents=True,exist_ok=True)
        shutil.copy2(binary,target)
        metadata.write_text(json.dumps({"artifact_sha256":spec["sha256"],"binary_sha256":digest(target)},indent=2))
    print(f"PASS: {name} {spec['version']} installed and checksum verified",flush=True)


def main():
    if platform.system()!="Linux" or platform.machine() not in ("x86_64","amd64"):
        raise RuntimeError("Pinned binary installer is Linux/amd64 only; use official platform packages otherwise")
    specs=json.loads(LOCK.read_text())
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tools",nargs="*",choices=tuple(specs))
    args=parser.parse_args()
    for name in args.tools or list(specs):
        install(name,specs[name])


if __name__=="__main__":
    main()
