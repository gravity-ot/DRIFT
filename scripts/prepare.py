"""Prepare a checkout or a staging directory. No network access required."""
from pathlib import Path
from zipfile import ZipFile
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]


def prepare(root=ROOT, dev=True):
    assets = root / "app" / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ROOT / "app" / "Inter.ttf", assets / "Inter.ttf")
    with ZipFile(ROOT / "app" / "icons.zip") as icons:
        for item in icons.infolist():
            if not item.filename.endswith(".png") or Path(item.filename).name != item.filename:
                raise ValueError("Unexpected icon path")
            icons.extract(item, assets)
    if dev and sys.platform == "win32":
        from imageio_ffmpeg import get_ffmpeg_exe
        (root / "tools").mkdir(exist_ok=True)
        shutil.copyfile(get_ffmpeg_exe(), root / "tools" / "ffmpeg.exe")


if __name__ == "__main__":
    prepare()
