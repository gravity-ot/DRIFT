"""Cross-build the unsigned Windows x64 installer from source on Linux."""
from pathlib import Path
from urllib.request import urlopen
from concurrent.futures import ThreadPoolExecutor
from zipfile import ZipFile, ZIP_DEFLATED
import shutil, sys, hashlib, subprocess, os, json

from prepare import ROOT, prepare

sys.path.insert(0, str(ROOT / "app"))
import packages

BUILD = ROOT / "build"
DIST = ROOT / "dist"
STAGE = BUILD / "stage"
PYTHON = "https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip"
DIGEST = "4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3"


def download(url, digest):
    dest = BUILD / url.split("/")[-1]
    if not dest.exists():
        with urlopen(url, timeout=90) as src, dest.open("wb") as f:
            shutil.copyfileobj(src, f)
    if hashlib.file_digest(dest.open("rb"), "sha256").hexdigest() != digest:
        dest.unlink()
        raise ValueError("Invalid component hash for " + url)
    return dest


def wheel_paths(component):
    # Only enumerate verified files for precise removal. Setup fetches wheels
    # separately. Third-party wheels are never linked into the installer.
    path = download(component["url"], component["sha"])
    with ZipFile(path) as archive:
        return [p for n in archive.namelist() if (p := packages.destination(n))]


def compile_windows():
    cc = [sys.executable, "-m", "ziglang", "cc", "-target", "x86_64-windows-gnu", "-s"]
    subprocess.run(cc + ["-Os", "-Wl,--subsystem,windows", "-municode",
                         "packaging/launch.c", "packaging/brand.rc",
                         "-o", str(STAGE / "Drift.exe")], check=True)
    subprocess.run(cc + ["-O3", "-ffast-math", "-shared", "app/fast.c",
                         "-o", str(STAGE / "app/fast.dll")], check=True)
    for lib in STAGE.rglob("*.lib"):
        lib.unlink()


def install_scripts(files):
    def win(path):
        return str(path).replace("/", "\\").replace("$", "$$")
    with (BUILD / "install.nsh").open("w") as f:
        for i, component in enumerate(packages.LOCK):
            print(f'!insertmacro Component {i} "{component["name"]}" "{component["size"]/1048576:.1f}"', file=f)
    with (BUILD / "remove.nsh").open("w") as f:
        for path in sorted(set(files)):
            print(f'Delete "$INSTDIR\\{win(path)}"', file=f)
        dirs = {sub for path in files for sub in path.parents if str(sub) != "."}
        for directory in sorted(dirs, key=lambda p: (-len(p.parts), str(p))):
            print(f'RMDir "$INSTDIR\\{win(directory)}"', file=f)


def main():
    os.chdir(ROOT)
    BUILD.mkdir(exist_ok=True)
    DIST.mkdir(exist_ok=True)
    if STAGE.exists():
        shutil.rmtree(STAGE)
    (STAGE / "app").mkdir(parents=True)
    for file in ["Drift.ico", "Drift.png", "Checkerboard.html", "START HERE.txt", "LICENSE"]:
        shutil.copyfile(file, STAGE / file)
    for file in (ROOT / "app").iterdir():
        if file.suffix in {".py", ".pyw", ".c", ".txt", ".json"}:
            shutil.copyfile(file, STAGE / "app" / file.name)
    for folder in ["licenses", "models", "lenses"]:
        shutil.copytree(folder, STAGE / folder)
    prepare(STAGE, dev=False)
    compile_windows()
    runtime = STAGE / "runtime"
    with ZipFile(download(PYTHON, DIGEST)) as archive:
        archive.extractall(runtime, members=[n for n in archive.namelist()
                           if not n.endswith((".exe", ".cat")) or n == "pythonw.exe"])
    (runtime / "python312._pth").write_text("python312.zip\n.\n../app\nimport site\n")
    files = [p.relative_to(STAGE) for p in STAGE.rglob("*") if p.is_file()]
    with ThreadPoolExecutor(4) as pool:
        for more in pool.map(wheel_paths, packages.LOCK):
            files.extend(more)
    install_scripts(files + [Path("setup-error.txt")])
    subprocess.run(["makensis", "-V2", "-NOCD", "packaging/installer.nsi"], check=True)
    target = DIST / "DRIFT-4.0-Windows-x64.zip"
    with ZipFile(target, "w", ZIP_DEFLATED) as z:
        z.write(BUILD / "DRIFT-4.0-Setup.exe", "DRIFT-4.0-Setup.exe")
        z.write("docs/Windows.txt", "Read-me.txt")
        z.write("LICENSE", "LICENSE.txt")
    with ZipFile(target) as z:
        assert z.testzip() is None
    with target.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    (DIST / "SHA256SUMS.txt").write_text(digest + "  " + target.name + "\n")
    print(target, digest)


if __name__ == "__main__":
    main()
