# Run and build DRIFT

## Windows source checkout

Install Git and 64-bit Python 3.12. From PowerShell run the commands below. No PowerShell policy change or virtual environment activation is needed.

```powershell
git clone https://github.com/gravity-ot/DRIFT.git
cd DRIFT
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe scripts\prepare.py
.\.venv\Scripts\python.exe app\drift.py
```

The preparation script expands the Lucide PNGs from `app/icons.zip`, copies Inter into the generated assets directory and places the FFmpeg executable from imageio-ffmpeg in `tools`. Run it again after changing these dependencies. The packaged launcher uses pythonw to avoid a terminal window.

## Development on Linux

Windows is the target for goggles and driver support. You can run the demo, test clips and exercise filters on Linux. Install FFmpeg, the Qt runtime libraries and Python 3.12 with venv support.

```bash
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python scripts/prepare.py
python -m unittest discover -s tests -v
python app/drift.py
```

Tests use an offscreen Qt platform and isolated preferences. They require no goggles or personal footage. They check all six preset buttons and a demo start/stop cycle, private address validation, frame-rate selection, model outputs and rejection of bad downloads.

## Native acceleration

A NumPy fallback is available without compiling native code. For x86-64 Linux, run `cc -O3 -ffast-math -shared -fPIC app/fast.c -o app/fast.so`. The Windows package builds the equivalent DLL automatically. Never copy unknown DLLs into the app folder.

## Build the Windows installer on Linux

From the repository root, use a Python 3.12 environment and NSIS 3. On Ubuntu, install NSIS with `sudo apt-get install nsis`. The build itself runs as a regular user.

```bash
python -m pip install ziglang==0.13.0
python scripts/build.py
cd dist
sha256sum -c SHA256SUMS.txt
```

The script cross-compiles the GUI launcher and image kernels. It checks the embedded CPython 3.12.10 archive and downloads the pinned Windows wheels to enumerate paths for uninstall. The wheels stay in the local build cache. Setup downloads and verifies each dependency separately. The final ZIP includes the unsigned installer, installation notes and the GPLv3 license.

Build output goes into `dist/`. The script replaces only its own `build/stage/` directory when run again. To change an installer dependency, update its Windows wheel URL, size and SHA-256 in [components.json](../app/components.json) and keep [requirements.txt](../requirements.txt) and the license notices in sync. Use a clean checkout when publishing a release.

## Windows verification checklist

1. Install under a standard user account. Check that the console stays closed, shortcuts open DRIFT and **Help** opens the guide.
2. Test a demo and a clip, start and stop recording, save a replay and export a trim. Confirm the original is unchanged.
3. On a bench with a safely cooled air unit and propellers removed, test each available receiver. Record the exact headset, firmware, picture mode and measured frame rate.
4. Test HDMI and the browser viewer separately. Check sound in the saved MP4 with a microphone enabled.
5. Close the app, uninstall and confirm existing recordings remain. Report exact hardware and limitations with the results.
