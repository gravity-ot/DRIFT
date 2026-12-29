"""One-time setup for pinned Windows x64 dependencies. No pip or global install."""

from pathlib import Path, PurePosixPath
import json, hashlib, os, tempfile, sys, zipfile, shutil
from urllib.request import urlopen
from urllib.parse import urlparse

APP = Path(__file__).resolve().parent
ROOT = APP.parent
LOCK = json.loads((APP / "components.json").read_text(encoding="utf-8"))


def destination(member):
    if member.endswith("/"):
        return None
    name = PurePosixPath(member)
    if name.is_absolute() or ".." in name.parts or ":" in member or "\\" in member:
        raise ValueError("Unsafe component path")
    if member.startswith("imageio_ffmpeg/binaries/") and member.endswith(".exe"):
        return Path("tools") / "ffmpeg.exe"
    if member.startswith("PySide6/"):
        if member.startswith("PySide6/plugins/"):
            if not (
                member.startswith("PySide6/plugins/platforms/")
                or member.startswith("PySide6/plugins/styles/")
            ):
                return None
        elif name.suffix.lower() in (".dll", ".pyd"):
            if not name.name.startswith(
                (
                    "Qt6Core.",
                    "Qt6Widgets.",
                    "Qt6Gui.",
                    "QtCore.",
                    "QtWidgets.",
                    "QtGui.",
                    "pyside6.abi",
                    "msvcp",
                    "vcruntime",
                )
            ):
                return None
        elif len(name.parts) > 2 and name.parts[1] != "support":
            return None
        elif name.suffix.lower() not in (".py", ".pyi", ".txt"):
            return None
    return Path("runtime") / name


def install(pkg, stream):
    size = 0
    digest = hashlib.sha256()
    with tempfile.TemporaryFile() as tmp:
        while True:
            block = stream.read(512 * 1024)
            if not block:
                break
            size += len(block)
            if size > pkg["size"]:
                raise ValueError("Unexpected download size")
            tmp.write(block)
            digest.update(block)
        if size != pkg["size"] or digest.hexdigest() != pkg["sha"]:
            raise ValueError("Component verification failed")
        with zipfile.ZipFile(tmp) as archive:
            for item in archive.infolist():
                rel = destination(item.filename)
                if not rel:
                    continue
                target = ROOT / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(item) as src, target.open("wb") as dest:
                    shutil.copyfileobj(src, dest, 512 * 1024)


def main():
    p = next(p for p in LOCK if p["name"] == sys.argv[1])
    url = p["url"]
    if urlparse(url).netloc != "files.pythonhosted.org" or not url.startswith(
        "https://"
    ):
        raise ValueError("Unexpected package repository")
    with urlopen(url, timeout=50) as stream:
        install(p, stream)


if __name__ == "__main__":
    try:
        main()
    except Exception as err:
        (ROOT / "setup-error.txt").write_text(
            f"{sys.argv[1]} — {err}", encoding="utf-8"
        )
        sys.exit(1)
