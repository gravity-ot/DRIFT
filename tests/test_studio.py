"""Headless checks using a generated chart and temporary preferences."""
import io
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest

TEMP = tempfile.TemporaryDirectory()
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["XDG_CONFIG_HOME"] = TEMP.name
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

import numpy as np
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication
import cast, drift, packages, pacing, video, vision
from unittest.mock import patch


class Core(unittest.TestCase):
    def test_camera_addresses(self):
        self.assertEqual(cast.endpoint("192.168.4.1", "47800"), ("192.168.4.1", 47800))
        for host, port in [("8.8.8.8", 47800), ("127.0.0.1", 65536), ("10.0.0.1", 0)]:
            with self.assertRaises(ValueError):
                cast.endpoint(host, port)

    def test_cadence(self):
        for rate, cap, expected in [(50,30,25), (59.94,30,29.97), (100,30,25),
                                     (119.88,60,59.94), (60,60,60), (24,30,24)]:
            self.assertAlmostEqual(pacing.output_rate(rate, cap), expected)

    def test_image_models(self):
        frame = np.random.default_rng(2).integers(0, 256, (32, 48, 3), dtype=np.uint8)
        for mode in ["Fast", "Detail", "Restore"]:
            result = vision.upsample(frame, mode)
            self.assertEqual(result.shape, frame.shape if mode=="Restore" else (64, 96, 3))
            self.assertEqual(result.dtype, np.uint8)
        self.assertEqual(vision.scale_for(3840, 2160, "Fast"), 1)

    def test_download_checks(self):
        with self.assertRaises(ValueError):
            packages.install({"size":3, "sha":"0"*64}, io.BytesIO(b"bad"))
        for path in ["../outside", "/etc/file", "C:/file", "a\\b"]:
            with self.assertRaises(ValueError):
                packages.destination(path)


class Interface(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setStyle("Fusion")
        cls.app.setStyleSheet(drift.CSS)

    def test_demo_and_outputs(self):
        with patch.object(drift, "QSettings", return_value=QSettings(
                str(Path(TEMP.name)/"test.ini"), QSettings.IniFormat)):
            w = drift.Main()
        try:
            w.resize(1280,720)
            w.show()
            self.app.processEvents()
            self.assertFalse(w.value("watermark"))
            self.assertFalse(w.brand.text())
            self.assertIsNone(w.rec)
            self.assertIsNone(w.lan)
            self.assertIsNone(w.remote)
            self.assertEqual(w.mode.currentText(), "Strong")
            for i in range(7):
                w.navigation.button(i).click()
                self.assertEqual(w.tabs.currentIndex(), w.page.itemData(i))
            w.navigation.button(0).click()
            for mode in range(1,7):
                w.mode_buttons.button(mode).click()
                self.assertEqual(w.mode.currentIndex(), mode)
            self.assertEqual(w.settings["ahead"], 240)
            v2 = video.Pipeline("v2", dict(w.settings))
            self.assertEqual((v2.config.model, v2.config.transport), ("v2","usb"))
            w.demo.click()
            deadline = time.monotonic()+12
            while time.monotonic() < deadline and w.pipe and not w.pipe.player.presented:
                self.app.processEvents()
                time.sleep(.01)
            self.assertIsNotNone(w.pipe)
            self.assertGreater(w.pipe.player.presented,0)
            self.assertFalse(w.preview.welcome.isVisible())
            w.stopbutton.click()
            self.assertIsNone(w.pipe)
            self.assertTrue(w.preview.welcome.isVisible())
        finally:
            w.close()


if __name__ == "__main__":
    unittest.main()
