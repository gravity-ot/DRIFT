"""Windows GUI entry point. Keep native library loading inside this installation."""

import os, sys, runpy, traceback, ctypes
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUNTIME = ROOT / "runtime"
qt = RUNTIME / "PySide6"
try:
    system = Path(os.environ["SystemRoot"])
    folders = [
        RUNTIME,
        qt,
        RUNTIME / "shiboken6",
        RUNTIME / "av.libs",
        RUNTIME / "numpy.libs",
    ]
    dirs = [os.add_dll_directory(str(p)) for p in folders if p.is_dir()]
    os.environ["PATH"] = os.pathsep.join(
        map(str, folders + [system / "System32", system])
    )
    os.environ["QT_QPA_PLATFORM_PLUGIN_PATH"] = str(qt / "plugins/platforms")
    os.environ["QT_PLUGIN_PATH"] = str(qt / "plugins")
    os.environ.pop("QT_QPA_PLATFORM", None)
    # Some libraries expect a stream even under pythonw.
    sys.stdout = sys.stderr = open(os.devnull, "w", encoding="utf-8")
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("DriftFPV.Studio.4")
    runpy.run_path(str(ROOT / "app" / "drift.py"), run_name="__main__")
except Exception:
    detail = traceback.format_exc()
    msg = "DRIFT could not start. Run Setup again to repair the app."
    try:
        file = Path(os.environ["LOCALAPPDATA"]) / "DRIFT" / "startup-error.txt"
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(detail, encoding="utf-8")
        msg += "\n\nDiagnostic saved on this PC\n" + str(file)
    except Exception:
        pass
    ctypes.windll.user32.MessageBoxW(None, msg, "DRIFT FPV Studio", 16)
    sys.exit(1)
