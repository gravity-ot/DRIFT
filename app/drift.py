"""DRIFT 4.0 • local FPV studio."""

import sys, queue, datetime, json, threading, os
from pathlib import Path
from collections import deque
import numpy as np
import cv2 as cv
from PySide6.QtCore import Qt, QTimer, QRect, QSettings, QStandardPaths, QUrl
from PySide6.QtGui import (
    QPainter,
    QColor,
    QImage,
    QDesktopServices,
    QShortcut,
    QKeySequence,
    QFont,
    QPen,
    QPainterPath,
    QPixmap,
)
from PySide6.QtWidgets import (
    QApplication,
    QMainWindow,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QFileDialog,
    QComboBox,
    QMessageBox,
    QFrame,
    QScrollArea,
    QCheckBox,
    QInputDialog,
    QLineEdit,
    QTabWidget,
    QSizePolicy,
    QDialog,
    QDialogButtonBox,
)
import usb_windows as usbwin
import broadcast as bc
import video, optics, resources
from studio import Studio, FX
from PySide6.QtGui import QIcon
from video import Pipeline, clock, read_cube

HERE = Path(__file__).resolve().parent
import design

CSS = design.style()
PRESETS = {
    "Balanced": (78, 20, 12, 12, 0, 0, 0, "Neutral"),
    "Freestyle": (64, 18, 0, 15, 0, 3, 6, "Neutral"),
    "Cinematic": (97, 30, 22, 12, 0, 3, 5, "Amber dusk"),
    "Live events": (88, 24, 18, 20, 0, 2, 2, "Neutral"),
}
KEYS = ["smooth", "zoom", "level", "sharp", "noise", "contrast", "sat", "look"]


def label(text="", style="", wrap=False):
    v = QLabel(text)
    v.setTextFormat(Qt.PlainText)
    v.setObjectName(style)
    v.setWordWrap(wrap)
    return v


def btn(name, fn, style="", toggle=False):
    b = QPushButton(name)
    b.setObjectName(style)
    b.setCursor(Qt.PointingHandCursor)
    b.setCheckable(toggle)
    b.clicked.connect(fn)
    return b


def row(parent, *widgets):
    box = QHBoxLayout()
    box.setSpacing(7)
    for w in widgets:
        if w is None:
            box.addStretch()
        else:
            box.addWidget(w)
    parent.addLayout(box)
    return box


def combo(names=()):
    c = QComboBox()
    c.addItems(list(names))
    c.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
    c.setMinimumContentsLength(4)
    return c


def rgb(name):
    return QColor(name)


def qimage(frame, display=False):
    h, w = frame.shape[:2]
    if not frame.flags.c_contiguous:
        frame = np.ascontiguousarray(frame)
    if display and sys.byteorder == "little":
        # The preview and external display share a single raster-native
        # picture. Avoid converting every row separately in both painters.
        frame = cv.cvtColor(frame, cv.COLOR_BGR2BGRA)
        fmt = QImage.Format_RGB32
    else:
        fmt = QImage.Format_BGR888
    image = QImage(frame.data, w, h, frame.strides[0], fmt)
    image._pixels = frame
    return image


class Screen(QWidget):
    def __init__(self, tv=False):
        super().__init__()
        self.tv = tv
        self.painted = 0
        self.gaps = deque(maxlen=120)
        self.last_paint = None
        self.draw_ms = 0
        self.last_key = 0
        self._serial = 0
        self._im = None
        self.im = None
        self.raw = None
        self.setMinimumSize(265, 155)
        self.setWindowTitle("DRIFT • Programme")
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        if tv:
            self.setCursor(Qt.BlankCursor)

    @property
    def im(self):
        return self._im

    @im.setter
    def im(self, value):
        if hasattr(self, "welcome") and (self._im is None) != (value is None):
            self.welcome.setVisible(value is None)
        self._im = value
        self._serial += 1

    def paintEvent(self, event):
        started = clock()
        p = QPainter(self)
        p.fillRect(self.rect(), rgb("#000000" if self.tv else "#080b0f"))
        if self.im:
            r = QRect(0, 0, 1, 1)
            r.setSize(self.im.size().scaled(self.size(), Qt.KeepAspectRatio))
            r.moveCenter(self.rect().center())
            p.setRenderHint(QPainter.SmoothPixmapTransform, True)
            p.drawImage(r, self.im)
            if self.last_key != self._serial:
                if self.last_paint is not None:
                    self.gaps.append((started - self.last_paint) * 1000)
                self.last_paint = started
                self.painted += 1
                self.last_key = self._serial
                self.draw_ms = 0.9 * self.draw_ms + 0.1 * (clock() - started) * 1000
            if self.raw and not self.tv:
                p.save()
                p.setClipRect(0, 0, self.width() // 2, self.height())
                p.drawImage(r, self.raw)
                p.restore()
                p.setPen(QPen(rgb("#ffffff"), 2))
                p.drawLine(r.center().x(), r.top(), r.center().x(), r.bottom())
                for x, txt in [
                    (r.left() + 14, "ORIGINAL"),
                    (r.right() - 113, "PROCESSED"),
                ]:
                    t = QRect(x, r.top() + 12, 100, 26)
                    p.fillRect(t, QColor(0, 0, 0, 179))
                    p.drawText(t, Qt.AlignCenter, txt)
        elif not self.tv:
            design.draw_idle(self, p)
        p.end()

    def keyPressEvent(self, e):
        if e.key() in [Qt.Key_Escape, Qt.Key_F11]:
            self.hide()

    def mouseDoubleClickEvent(self, e):
        if self.tv:
            self.hide()


class Meter(QFrame):
    def __init__(self, name, colour):
        super().__init__()
        self.setObjectName("box")
        self.values = deque(maxlen=48)
        self.col = colour
        v = QVBoxLayout(self)
        v.setSpacing(2)
        v.setContentsMargins(11, 8, 9, 28)
        v.addWidget(label(name, "cap"))
        self.val = label("—", "stat")
        v.addWidget(self.val)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)

    def sample(self, value, fmt):
        self.val.setText(fmt.format(value) if value is not None else "—")
        self.values.append(value or 0)
        self.update()

    def paintEvent(self, e):
        super().paintEvent(e)
        if len(self.values) < 2:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        path = QPainterPath()
        hi = max(1, max(self.values))
        bottom = self.height() - 5
        for i, v in enumerate(self.values):
            x = 6 + (self.width() - 12) * (48 - len(self.values) + i) / 47
            y = bottom - 17 * v / hi
            if not i:
                path.moveTo(x, y)
                x0 = x
            else:
                path.lineTo(x, y)
        p.setPen(QPen(rgb(self.col), 1.45))
        p.drawPath(path)
        path.lineTo(x, bottom)
        path.lineTo(x0, bottom)
        c = rgb(self.col)
        c.setAlpha(29)
        p.fillPath(path, c)
        p.end()


class Main(Studio, QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("DRIFT 4.0    /    FPV Studio")
        avail = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1370, avail.width() - 20), min(870, avail.height() - 55))
        self.cfg = QSettings("DriftFPV", "Studio40")
        self.folder = Path(
            self.cfg.value(
                "folder",
                str(
                    Path(
                        QStandardPaths.writableLocation(QStandardPaths.MoviesLocation)
                        or Path.home()
                    )
                    / "Drift"
                ),
            )
        )
        self.home = (
            Path(
                QStandardPaths.writableLocation(QStandardPaths.AppLocalDataLocation)
                or Path.home()
            )
            / "Drift4"
        )
        self.profiles = self.read("profiles", {})
        self.job = self.pipe = self.retry = self.rec = self.cam = self.lan = None
        self.flash = 0
        self.arm = True
        self.closed = False
        self.autostart = False
        self.meter = resources.Monitor()
        self.detected = False
        self.probe = None
        self.probe_time = 0
        self.shape = ""
        self.resume = False
        self.center = 0
        self.logo = self.lut = self.cal = None
        self.logo_path = self.lut_path = self.cal_path = ""
        self.cal_task = None
        self.controls = {}
        self.readouts = {}
        self.loading = True
        self.settings = {}
        self.mark = bc.Watermark()
        self.replay = bc.Replay()
        self.tv = Screen(True)
        self.last = None
        self.benchframe = None
        self.board = None
        self.boardkey = None
        self.on_air = False
        self.since = clock()
        self.sample = clock()
        self.laststat = (0, 0, 0)
        self.dropbase = None
        self.rates = "Waiting for frames"
        self.laststand = 0
        self.cycle = 0
        self.notice = ""
        design.build(self, sys.modules[__name__])
        self.shortcuts = [
            QShortcut(QKeySequence(key), self, activated=fn)
            for key, fn in [
                ("F11", self.project),
                ("Escape", self.tv.hide),
                ("Ctrl+R", self.recbtn.click),
                ("Ctrl+Space", self.repbtn.click),
                ("Ctrl+H", self.recenter),
            ]
        ]
        self.setup_keys()
        state = self.read("state", {})
        self.load_state(state)
        if not state:
            self.mode.setCurrentText("Strong")
            self.mode_changed(self.mode.currentIndex())
        self.loading = False
        self.sync()
        self.refresh_profiles()
        self.message("For spectators only. Fly using your goggles.")
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.start(3)

    def read(self, key, default):
        try:
            return json.loads(self.cfg.value(key, json.dumps(default)))
        except Exception:
            return default

    def message(self, txt):
        self.note.setText(txt)
        self.note.setToolTip(txt)

    def warn(self, txt):
        self.message(txt)
        QMessageBox.warning(self, "DRIFT  /  Studio", txt)

    def tab(self, title):
        page = QWidget()
        page.setObjectName("page")
        v = QVBoxLayout(page)
        v.setContentsMargins(14, 14, 14, 15)
        v.setSpacing(8)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(page)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.tabs.addTab(scroll, title)
        return v

    def cap(self, v, t):
        v.addSpacing(5)
        v.addWidget(label(t, "cap"))

    def text(self, v, t):
        l = label(t, "sub", True)
        v.addWidget(l)
        return l

    def box(self, v, k, name, default=True, tip=""):
        w = QCheckBox(name)
        w.setChecked(default)
        w.setToolTip(tip)
        self.controls[k] = w
        v.addWidget(w)
        w.toggled.connect(self.edit)
        return w

    def slider(self, v, k, title, val, lo=0, hi=100):
        read = label("", "val")
        row(v, label(title), None, read)
        w = QSlider(Qt.Horizontal)
        w.setRange(lo, hi)
        w.setValue(val)
        w.valueChanged.connect(self.edit)
        self.controls[k] = w
        self.readouts[k] = read
        v.addWidget(w)

    def listbox(self, v, k, names):
        w = combo(names)
        v.addWidget(w)
        self.controls[k] = w
        w.currentIndexChanged.connect(self.edit)
        return w

    def picture(self):
        v = self.tab("Picture")
        self.picture_top = v
        v.addWidget(label("STUDIO MODE", "cap"))
        self.cap(v, "STABILIZATION")
        self.motion_note = self.text(v, "Compare shows the before and after picture.")
        self.motion_note.setMinimumHeight(19)
        self.slider(v, "smooth", "Smoothing", 58)
        self.slider(v, "zoom", "Zoom limit", 14, 0, 40)
        self.slider(v, "level", "Horizon leveling", 12)
        row(v, design.decorate(btn(" Recenter horizon", self.recenter), "focus", 16))
        self.box(v, "adaptive", "Follow fast movements")
        self.box(v, "dynamic", "Dynamic zoom")
        self.cap(v, "PICTURE PROFILES")
        self.profile = combo()
        self.profile.activated.connect(self.pick_profile)
        row(v, self.profile, btn("Save as…", self.save_profile)).setStretch(0, 1)
        self.cap(v, "DETAIL")
        self.slider(v, "sharp", "Sharpening", 12)
        self.slider(v, "noise", "Noise reduction", 0)
        self.cap(v, "COLOUR")
        self.listbox(v, "look", video.LOOKS)
        self.slider(v, "contrast", "Contrast", 0, -50, 50)
        self.slider(v, "sat", "Saturation", 0, -100, 80)
        self.lutlabel = self.text(v, "No LUT loaded")
        row(v, btn("Load .cube", self.load_lut), btn("Clear", self.clear_lut))
        self.cap(v, "LENS CORRECTION")
        self.lens = self.listbox(
            v,
            "lens",
            [
                "Off",
                "O3 Normal",
                "O3 Wide",
                "O3 Ultra",
                "Avata O3 reference",
                "Personal calibration",
            ],
        )
        self.slider(v, "lenspower", "Correction", 65)
        self.lensinfo = self.text(v, "")
        row(v, btn("Import JSON", self.import_lens), btn("Calibrate…", self.calibrate))

        v.addStretch()

    def outputs(self):
        v = self.tab("Output")
        self.cap(v, "TV AND WEBCAM")
        self.quality = combo(["720p", "1080p"])
        self.quality.currentIndexChanged.connect(self.sync)
        v.addWidget(self.quality)
        self.text(
            v,
            "Auto scales before filtering. Start at 720p for wireless TV. Try 1080p if the frame rate holds.",
        )
        self.webcam = btn("Virtual camera", self.camera, toggle=True)
        v.addWidget(self.webcam)
        self.camnote = self.text(
            v, "Requires the free OBS Virtual Camera or Unity Capture driver."
        )
        self.cap(v, "WIRELESS TV")
        self.tvinfo = self.text(
            v,
            "H.264 with automatic JPEG fallback. Use Compatibility on the TV if needed.",
        )
        self.nic = combo()
        self.nic.setMinimumWidth(172)
        r = row(v, self.nic, btn("Refresh", self.refresh_lan))
        r.setStretch(0, 1)
        self.share = btn("Start TV link", self.toggle_lan, toggle=True)
        v.addWidget(self.share)
        self.link = QLineEdit()
        self.link.setReadOnly(True)
        self.link.setPlaceholderText("Sharing is off")
        v.addWidget(self.link)
        row(
            v,
            btn("Copy link", self.copy_link),
            btn("QR code", self.show_qr),
            btn("Preview", self.open_link),
        )
        self.text(
            v,
            "Trusted private networks only. Anyone with the link on your network can watch. Video is unencrypted. Stop sharing to expire the link.",
        )
        self.refresh_lan()
        self.cap(v, "IDENTITY")
        self.brand = QLineEdit()
        self.brand.setPlaceholderText("Your name or channel")
        self.brand.setMaxLength(28)
        v.addWidget(self.brand)
        self.box(v, "watermark", "Show watermark", False)
        self.logoinfo = self.text(v, "Using text for the logo and standby card.")
        row(v, btn("Load logo", self.load_logo), btn("Use text", self.clear_logo))
        self.listbox(
            v, "corner", ["Bottom right", "Bottom left", "Top right", "Top left"]
        )
        self.slider(v, "opacity", "Watermark opacity", 72)
        self.cap(v, "RECORDINGS")
        self.place = self.text(v, str(self.folder))
        row(v, btn("Save to…", self.choose_dir), btn("Open folder", self.clips))
        self.text(v, "Set auto recording, original backup and microphone under Record.")
        v.addStretch()

    def system(self):
        v = self.tab("System")
        self.cap(v, "GOGGLES 3   /   DJI OTG")
        row(v, self.usbflag, None, self.setup)
        self.devnote = self.text(v, "Looking for goggles…")
        self.box(v, "auto", "Start when goggles are ready", False)
        self.box(v, "retry", "Reconnect DJI OTG after signal loss")
        self.text(
            v,
            "These two switches apply to DJI OTG. To use TinkerGlass, choose Connect goggles, then Screen Cast.",
        )
        self.cap(v, "PERFORMANCE")
        self.box(v, "hwdecode", "Try hardware clip decoding", True)
        self.text(
            v, "Applies when you next open a clip. Falls back to parallel CPU decoding."
        )
        self.box(v, "gpu", "Prefer OpenCL filters", False)
        self.gpunote = self.text(v, "CPU fallback available")
        self.box(v, "buffer", "Keep a 30-second replay buffer", False)
        self.bufnote = self.text(v, "Buffer empty")
        self.text(
            v,
            "Process measures decoded frame to processed image. CPU is system load. GPU is the busiest Windows engine. A dash means data is unavailable.",
        )
        self.cap(v, "CUSTOM PROFILES")
        self.profileslist = combo()
        v.addWidget(self.profileslist)
        v.addWidget(btn("Delete selected profile", self.delete_profile))
        self.cap(v, "INTERFACE")
        self.listbox(v, "theme", ["Dark", "Light"])
        v.addWidget(btn("Customize shortcuts…", self.hotkeys))
        v.addStretch()

    def value(self, k):
        w = self.controls[k]
        if isinstance(w, QCheckBox):
            return w.isChecked()
        if isinstance(w, QSlider):
            return w.value()
        return w.currentText()

    def assign(self, k, val):
        w = self.controls.get(k)
        if isinstance(w, QCheckBox):
            w.setChecked(bool(val))
        elif isinstance(w, QSlider):
            w.setValue(int(val))
        elif isinstance(w, QComboBox):
            w.setCurrentText(val)

    def values(self):
        return {k: self.value(k) for k in self.controls}

    def edit(self, *_):
        if self.loading:
            return
        if self.sender() in [
            self.controls[k]
            for k in KEYS + FX + ["adaptive", "dynamic", "lens", "lenspower"]
        ]:
            self.profile.setCurrentIndex(0)
            self.mode.setCurrentIndex(0)
        if self.sender() == self.controls["auto"]:
            self.arm = True
            self.probe_time = 0
        if self.sender() == self.controls["buffer"]:
            self.replay.close()
            self.replay = bc.Replay()
        self.sync()

    def sync(self, *_):
        if self.loading:
            return
        s = self.values()
        active_link = bool(self.lan or self.cam or self.encoder)
        limit = 1920 if self.quality.currentIndex() else 1280
        s["tv_limit"] = limit if active_link else 1920
        s["ai_target"] = limit if active_link else 3840
        for k, read in self.readouts.items():
            read.setText(str(s[k]) + {"ahead": " ms", "rate": " Mbps"}.get(k, "%"))
        self.theme()
        self.mic.gain = s["gain"] / 100
        self.lutlabel.setText(Path(self.lut_path).name if self.lut else "No LUT loaded")
        self.logoinfo.setText(
            Path(self.logo_path).name
            if self.logo is not None
            else "Using text for the logo and standby card."
        )
        s.update(
            lut=self.lut,
            center=self.center,
            original=self.original.isChecked(),
            cal=None,
        )
        if s["lens"] == "Personal calibration":
            s["cal"] = self.cal
            self.lensinfo.setText(
                Path(self.cal_path).name
                if self.cal
                else "Import a profile or calibrate. Correction is off."
            )
            if not self.cal:
                s["lens"] = "Off"
        elif s["lens"] == "Avata O3 reference":
            if not hasattr(self, "samplecal"):
                self.samplecal = optics.profile(optics.SAMPLE)
            s["cal"] = self.samplecal
            self.lensinfo.setText(
                "Community 16:9 Avata / Goggles 2 reference. Check fit against your feed."
            )
        else:
            self.lensinfo.setText(
                "O3 presets approximate distortion. Calibrate for your exact field of view."
            )
        self.settings = s
        if self.pipe:
            self.pipe.settings = s

    def recenter(self):
        self.center += 1
        self.sync()
        self.message("Roll reference reset.")

    def bypass(self):
        if self.original.isChecked():
            self.split.setChecked(False)
            self.compare()
        self.sync()

    def compare(self):
        if self.split.isChecked():
            self.original.setChecked(False)
            self.sync()
        else:
            self.preview.raw = None
            self.preview.update()

    def refresh_profiles(self):
        self.profile.clear()
        self.profile.addItems(["Custom", *PRESETS, *self.profiles])
        self.profileslist.clear()
        self.profileslist.addItems(list(self.profiles))
        self.profile.setCurrentIndex(0)
        if not self.lut and not self.value("dynamic") and self.value("adaptive"):
            for name, k in PRESETS.items():
                if tuple(self.value(i) for i in KEYS) == k:
                    self.profile.setCurrentText(name)

    def strong_mode(self):
        self.mode.setCurrentText("Strong")
        self.mode_changed(self.mode.currentIndex())

    def apply_preset(self, name):
        self.loading = True
        for k, x in zip(KEYS, PRESETS[name]):
            self.assign(k, x)
        self.assign("dynamic", False)
        self.assign("adaptive", True)
        self.original.setChecked(False)
        self.lut = None
        self.lut_path = ""
        self.profile.setCurrentText(name)
        self.loading = False
        self.recenter()

    def reset(self):
        self.mode.setCurrentIndex(0)
        for k in FX:
            self.assign(k, {"aimode": "Auto", "clarity": 55}.get(k, 0))
        self.assign("lens", "Off")
        self.assign("lenspower", 65)
        self.apply_preset("Balanced")

    def snapshot(self, all_values=False):
        d = {
            k: self.value(k)
            for k in (
                self.controls
                if all_values
                else KEYS + FX + ["dynamic", "adaptive", "lens", "lenspower"]
            )
        }
        d.update(lut_path=self.lut_path, cal_path=self.cal_path)
        if all_values:
            d.update(
                brand=self.brand.text(),
                logo_path=self.logo_path,
                quality=self.quality.currentText(),
                span=self.span.currentText(),
                mode=self.mode.currentText(),
            )
        return d

    def load_state(self, d):
        self.loading = True
        for k, v in d.items():
            if k in self.controls:
                self.assign(k, v)
        self.lut = self.cal = None
        self.lut_path = self.cal_path = ""
        if "brand" in d:
            self.brand.setText(d["brand"])
        if "span" in d:
            self.span.setCurrentText(d["span"])
        if "mode" in d:
            self.mode.setCurrentText(d["mode"])
        if "quality" in d:
            self.quality.setCurrentText(d["quality"])
        for key, func in [
            ("lut", read_cube),
            ("cal", optics.profile),
            ("logo", bc.load_badge),
        ]:
            path = d.get(key + "_path")
            if path:
                try:
                    setattr(self, key, func(path))
                    setattr(self, key + "_path", path)
                except Exception:
                    self.message("Missing or invalid asset • " + Path(path).name)
        self.loading = False
        self.sync()

    def save_profile(self):
        name, ok = QInputDialog.getText(self, "Save picture", "Profile name")
        name = name.strip()[:32]
        if not ok or not name:
            return
        if name in ["Custom", *PRESETS]:
            self.warn("Choose a new name.")
            return
        if (
            name in self.profiles
            and QMessageBox.question(self, "Replace profile", f"Replace {name}?")
            != QMessageBox.Yes
        ):
            return
        self.profiles[name] = self.snapshot()
        self.persist_profiles()
        self.profile.setCurrentText(name)

    def pick_profile(self, i):
        self.mode.setCurrentIndex(0)
        name = self.profile.itemText(i)
        if name in PRESETS:
            self.apply_preset(name)
        elif name in self.profiles:
            self.original.setChecked(False)
            self.load_state(self.profiles[name])
            self.recenter()

    def persist_profiles(self):
        self.cfg.setValue("profiles", json.dumps(self.profiles))
        self.refresh_profiles()

    def delete_profile(self):
        name = self.profileslist.currentText()
        if (
            name
            and QMessageBox.question(self, "Delete profile", f"Delete {name}?")
            == QMessageBox.Yes
        ):
            self.profiles.pop(name, None)
            self.persist_profiles()

    def load_lut(self):
        path = QFileDialog.getOpenFileName(self, "3D colour LUT", "", "LUT (*.cube)")[0]
        if path:
            try:
                self.lut = read_cube(path)
                self.lut_path = path
                self.profile.setCurrentIndex(0)
                self.sync()
            except Exception as e:
                self.warn(str(e))

    def clear_lut(self):
        self.lut = None
        self.lut_path = ""
        self.profile.setCurrentIndex(0)
        self.sync()

    def load_logo(self):
        path = QFileDialog.getOpenFileName(
            self, "Transparent logo", "", "Logo (*.png *.jpg *.jpeg *.webp)"
        )[0]
        if path:
            try:
                self.logo = bc.load_badge(path)
                self.logo_path = path
                self.assign("watermark", True)
                self.sync()
            except Exception as e:
                self.warn(str(e))

    def clear_logo(self):
        self.logo = None
        self.logo_path = ""
        self.sync()

    def set_cal(self, p):
        self.cal = optics.profile(p)
        self.cal_path = str(p)
        self.assign("lens", "Personal calibration")
        self.assign("lenspower", 100)
        self.sync()

    def import_lens(self):
        path = QFileDialog.getOpenFileName(
            self, "OpenCV fisheye profile", "", "JSON (*.json)"
        )[0]
        if path:
            try:
                self.set_cal(path)
            except Exception as e:
                self.warn(str(e))

    def calibrate(self):
        if self.cal_task:
            self.cal_task["stop"] = True
            self.message("Stopping lens calibration…")
            return
        dlg = QMessageBox(self)
        dlg.setWindowTitle("Calibrate your lens")
        dlg.setText(
            "Record the entire flat checkerboard at 12–20 different angles, including the frame edges. Use Original with the watermark off and keep your usual aspect and FOV. See the guide. Run calibration again to cancel."
        )
        board = dlg.addButton("Open board", QMessageBox.ActionRole)
        choose = dlg.addButton("Choose clip", QMessageBox.AcceptRole)
        dlg.addButton(QMessageBox.Cancel)
        dlg.exec()
        if dlg.clickedButton() == board:
            QDesktopServices.openUrl(
                QUrl.fromLocalFile(str(HERE.parent / "Checkerboard.html"))
            )
            return
        if dlg.clickedButton() != choose:
            return
        path = QFileDialog.getOpenFileName(
            self, "Checkerboard clip", "", "Video (*.mp4 *.mov *.mkv *.avi)"
        )[0]
        if not path:
            return
        task = self.cal_task = {"stop": False, "progress": "Starting calibration"}

        def status(n, i):
            task["progress"] = (
                f"Calibrating • {n} grid positions found. Click Calibrate to cancel."
            )
            return not task["stop"]

        def work():
            try:
                task["data"] = optics.calibrate(path, status)
            except Exception as e:
                task["error"] = str(e)
            task["finished"] = True

        bc.thread(work)

    def cal_tick(self):
        job = self.cal_task
        if not job:
            return
        if not job.get("finished"):
            self.message(job["progress"])
            return
        self.cal_task = None
        if job["stop"]:
            self.message("Calibration cancelled.")
            return
        if "error" in job:
            self.warn("Calibration failed. " + job["error"][:250])
            return
        try:
            self.home.mkdir(parents=True, exist_ok=True)
            path = self.home / datetime.datetime.now().strftime(
                "Lens-%Y%m%d-%H%M%S.json"
            )
            path.write_text(json.dumps(job["data"], indent=2), encoding="utf8")
            self.set_cal(path)
            self.message("Calibrated and saved • " + str(path))
        except Exception as e:
            self.warn(str(e))

    def refresh_lan(self):
        if self.lan:
            return
        self.nic.clear()
        self.nic.addItems(bc.networks() or ["No private address"])

    def copy_link(self):
        if self.lan:
            QApplication.clipboard().setText(self.lan.url)
            self.message("Private viewing link copied.")

    def show_qr(self):
        if not self.lan:
            self.message("Start a TV link first.")
            return
        try:
            code = cv.QRCodeEncoder_create().encode(self.lan.url)
            code = cv.copyMakeBorder(code, 4, 4, 4, 4, cv.BORDER_CONSTANT, value=255)
            code = cv.resize(code, None, fx=7, fy=7, interpolation=cv.INTER_NEAREST)
            pic = QPixmap.fromImage(qimage(cv.cvtColor(code, cv.COLOR_GRAY2BGR)))
            dlg = QDialog(self)
            dlg.setWindowTitle("DRIFT  /  Private TV link")
            layout = QVBoxLayout(dlg)
            box = QLabel()
            box.setPixmap(pic)
            box.setAlignment(Qt.AlignCenter)
            layout.addWidget(box)
            layout.addWidget(label(self.lan.url, "sub"))
            layout.addWidget(btn("Close", dlg.accept))
            dlg.exec()
        except Exception:
            self.message("Use Copy link instead.")

    def open_link(self):
        if self.lan:
            QDesktopServices.openUrl(QUrl(self.lan.url))

    def toggle_lan(self, on):
        if self.lan:
            self.lan.close()
            self.lan = None
        self.link.clear()
        if on:
            try:
                self.lan = bc.Lan(self.nic.currentText(), self.quality.currentText())
                self.link.setText(self.lan.url)
                self.link.setCursorPosition(0)
                self.message(
                    "TV link active • Open the link in a browser on the same private network."
                )
            except Exception as e:
                self.share.setChecked(False)
                self.warn("Choose a private network address and try again. " + str(e))
        self.nic.setEnabled(not self.lan)
        self.share.setText("Stop TV link" if self.lan else "Start TV link")
        self.quality.setEnabled(not (self.cam or self.lan or self.encoder))
        self.sync()
        self.laststand = 0

    def camera(self, on):
        if self.cam:
            self.cam.close()
            self.cam = None
        if on:
            self.cam = bc.Webcam(self.quality.currentText())
        self.camnote.setText("Starting camera…" if on else "Virtual camera off")
        self.quality.setEnabled(not (self.cam or self.lan or self.encoder))
        self.sync()
        self.laststand = 0

    def choose_dir(self):
        d = QFileDialog.getExistingDirectory(
            self, "Save recordings in", str(self.folder)
        )
        if d:
            self.folder = Path(d)
            self.cfg.setValue("folder", d)
            self.place.setText(d)

    def clips(self):
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.folder)))
        except OSError as e:
            self.message(str(e))

    def screens(self, *_):
        self.screen.clear()
        for i, s in enumerate(QApplication.screens()):
            self.screen.addItem("Display " + str(i + 1))
            self.screen.setItemData(
                i,
                s.name() + "  " + str(s.size().width()) + "×" + str(s.size().height()),
                Qt.ToolTipRole,
            )
            if s != QApplication.primaryScreen():
                self.screen.setCurrentIndex(i)

    def project(self):
        if self.tv.isVisible():
            self.tv.hide()
            return
        screens = QApplication.screens()
        s = screens[min(len(screens) - 1, self.screen.currentIndex())]
        self.tv.setScreen(s)
        self.tv.setGeometry(s.geometry())
        self.tv.showFullScreen()
        self.tv.activateWindow()
        self.laststand = 0

    def replay_now(self):
        if not self.value("buffer"):
            self.assign("buffer", True)
            self.message("Replay buffer started • press Replay again to watch.")
            return
        if self.replay.playing:
            self.replay.playing = None
        elif self.replay.duration() > 0.2:
            self.hold.setChecked(False)
            self.intro_end = 0
            self.replay.speed = float(self.speed.currentText()[:-1])
            self.replay.play(int(self.span.currentText().split()[0]))
        self.repbtn.setText("Go live" if self.replay.playing else "Replay")

    def standby(self, *_):
        self.intro_end = 0
        self.replay.playing = None
        self.laststand = 0

    def resizeEvent(self, event):
        super().resizeEvent(event)
        design.responsive(self)

    def dragEnterEvent(self, event):
        if self.file.isEnabled() and design.drop_file(event):
            event.acceptProposedAction()

    def dropEvent(self, event):
        path = design.drop_file(event)
        if self.file.isEnabled() and path:
            self.start(path)
            event.acceptProposedAction()

    def clip(self):
        path = QFileDialog.getOpenFileName(
            self, "Play local video", "", "Clips (*.mp4 *.mov *.mkv *.avi *.m4v)"
        )[0]
        if path:
            self.start(path)

    def cast_dialog(self):
        if self.pipe or self.job is not None or self.retry:
            return
        import cast

        d = QDialog(self)
        d.setWindowTitle("DRIFT 4.0    /    TinkerGlass")
        d.setFixedWidth(470)
        v = QVBoxLayout(d)
        v.setContentsMargins(24, 20, 24, 20)
        v.setSpacing(10)
        v.addWidget(label("Screen Cast", "title"))
        self.text(v, "Goggles 3  /  TinkerGlass v0.4.0  •  Leave DJI OTG off.")
        link = combo(["USB data cable", "Wi-Fi network"])
        fmt = combo(["Drone camera  •  No OSD", "Liveview  •  H.264 with OSD"])
        link.setCurrentIndex(int(bool(self.cast_settings.get("wifi"))))
        fmt.setCurrentIndex(int(not self.cast_settings.get("clean")))
        self.cap(v, "CONNECTION")
        v.addWidget(link)
        address = QWidget()
        box = QHBoxLayout(address)
        box.setContentsMargins(0, 0, 0, 0)
        host = QLineEdit(str(self.cast_settings.get("host", "192.168.4.1")))
        port = QLineEdit(str(self.cast_settings.get("port", 47800)))
        port.setFixedWidth(88)
        for item in [label("IP"), host, label("Port"), port]:
            box.addWidget(item)
        v.addWidget(address)
        self.cap(v, "PICTURE")
        v.addWidget(fmt)
        quality = label("", "good", True)
        v.addWidget(quality)
        self.cap(v, "ON THE GOGGLES")
        steps = self.text(v, "")
        steps.setMinimumHeight(120)
        helptext = label("", "val", True)
        v.addWidget(helptext)

        def refresh(*args):
            wifi = bool(link.currentIndex())
            address.setVisible(wifi)
            clean = not fmt.currentIndex()
            quality.setText(
                (
                    "Typically 360 × 270  •  up to 30 fps"
                    if wifi
                    else "Typically 720 × 540  •  up to 30 fps"
                )
                if clean
                else "Typically 1920 × 1080  •  includes received overlays"
            )
            steps.setText(
                (
                    "1   Turn off DJI Wi-Fi and PC Display.\n2   More → tinkerglass → Mods → Network. Choose Hotspot or Join, then turn Network on.\n3   Connect the PC to that network. Start Screen Cast on the goggles. Use the IP shown on the goggles, or 192.168.4.1 for Hotspot."
                    if wifi
                    else "1   Use TinkerGlass USB mode and a USB data cable. Turn off Network and PC Display. Close the web viewer.\n2   More → tinkerglass → Mods → Screen Cast. Switch it on.\n3   Click Connect below within 30 seconds."
                )
            )
            helptext.setText(
                "Use a trusted network. Change the hotspot password. Video is unencrypted."
                if wifi
                else "If Windows cannot find the video interface, choose Wi-Fi above."
            )

        link.currentIndexChanged.connect(refresh)
        fmt.currentIndexChanged.connect(refresh)
        refresh()

        def connect():
            wifi = bool(link.currentIndex())
            ip, num = self.cast_settings.get(
                "host", "192.168.4.1"
            ), self.cast_settings.get("port", 47800)
            if wifi:
                try:
                    ip, num = cast.endpoint(host.text(), port.text())
                except ValueError as e:
                    helptext.setText(str(e))
                    return
            self.cast_settings = dict(
                wifi=wifi, clean=not fmt.currentIndex(), host=ip, port=num
            )
            self.cfg.setValue("cast", json.dumps(self.cast_settings))
            d.accept()

        row(v, btn("Cancel", d.reject), None, btn("Connect", connect, "go"))
        self.arm = False
        if d.exec() and not self.pipe:
            self.start("cast")

    def live(self):
        if self.pipe or self.retry:
            self.stop()
        else:
            self.usb(True)

    def start(self, source, again=False):
        if self.pipe:
            return
        self.retry = None
        self.arm = False
        if not again:
            self.replay.close()
            self.replay = bc.Replay()
            self.hold.setChecked(False)
        for surface in (self.preview, self.tv, self.detach_view):
            surface.gaps.clear()
            surface.last_paint = None
        opts = dict(self.settings)
        if source == "cast":
            opts["cast"] = dict(self.cast_settings)
        self.pipe = Pipeline(source, opts)
        self.since = self.sample = clock()
        self.laststat = (0, 0, 0)
        self.dropbase = None
        self.rates = "Waiting for frames"
        self.stopbutton.show()
        self.file.hide()
        self.preview.welcome.hide()
        for b in (self.setup, self.demo, self.file, self.cast_btn):
            b.setEnabled(False)
        self.title = {
            "usb": "GOGGLES 3",
            "v2": "FPV GOGGLES V2",
            "demo": "MOTION DEMO",
            "cast": "SCREEN CAST",
        }.get(source, "LOCAL CLIP")
        self.message("For spectators only. Fly using your goggles.")
        if source == "cast":
            self.usbflag.setText("Connecting…")
            self.message(
                "Connecting to TinkerGlass • keep Screen Cast on. Fly using your goggles."
            )
        self.pipe.start()

    def detach(self):
        p = self.pipe
        self.pipe = None
        if p:
            if p.source == "cast":
                self.usbflag.setText("Cast off")
                self.devnote.setText("Screen Cast disconnected")
            p.close()
        self.recbtn.setEnabled(False)
        if self.rec:
            self.record(False)
        self.last = None
        self.benchframe = None
        self.info.setText("No video")
        self.engine.clear()

    def stop(self, reason=""):
        self.detach()
        self.retry = None
        self.arm = False
        self.resume = False
        self.replay.playing = None
        self.hold.setChecked(False)
        self.stopbutton.hide()
        self.file.show()
        self.preview.welcome.show()
        for b in (self.setup, self.demo, self.file, self.cast_btn):
            b.setEnabled(True)
        if reason:
            self.message(reason)
        self.laststand = 0
        self.on_air = False
        self.source.setText("STANDBY")
        self.state.clear()
        self.preview.im = self.preview.raw = None
        self.preview.update()

    def lost(self, msg):
        if self.pipe.source == "usb" and self.value("retry"):
            self.resume = self.resume or bool(self.rec)
            self.detach()
            self.retry = clock() + 2.5
            self.message("Retrying USB • " + msg)
            self.laststand = 0
        else:
            self.stop(msg)

    def probe_tick(self, t):
        if self.pipe and self.pipe.source == "v2":
            self.usbflag.setText("V2 USB")
            self.devnote.setText("Experimental FPV Goggles V2 session")
            return
        if self.pipe and self.pipe.source == "cast":
            self.usbflag.setText(
                ("Wi-Fi" if self.cast_settings["wifi"] else "TG USB")
                + (" • clean" if self.cast_settings["clean"] else " • OSD")
            )
            self.devnote.setText(self.pipe.decode_info or "Waiting for TinkerGlass")
            return
        if sys.platform != "win32":
            self.usbflag.setText("OTG offline")
            return
        if self.job is not None:
            return
        if self.pipe and self.pipe.source == "usb" and t - self.pipe.last < 1.5:
            self.usbflag.setText("OTG connected")
            self.devnote.setText("Receiving video from Goggles 3")
            return
        if self.probe and self.probe.get("done"):
            d = self.probe
            self.probe = None
            ready = d.get("ready", False)
            self.detected = ready
            self.usbflag.setText(
                "OTG ready"
                if ready
                else ("OTG setup needed" if d.get("found") else "OTG offline")
            )
            self.devnote.setText(d["text"])
            if (
                ready
                and self.arm
                and self.value("auto")
                and not self.pipe
                and not self.retry
            ):
                self.start("usb")
        if not self.probe and t >= self.probe_time:
            self.probe_time = t + 2.5
            d = self.probe = {}

            def probe():
                try:
                    a, ready = usbwin.inspect()
                    d.update(
                        ready=ready,
                        found=True,
                        text=a.name
                        + (" • ready" if ready else " • choose System → USB setup"),
                    )
                except Exception as e:
                    d["text"] = str(e)
                d["done"] = True

            bc.thread(probe)

    def name(self):
        return self.brand.text().strip().encode("ascii", "replace").decode() or "DRIFT"

    def deliver(self, out, raw=None, preview=True):
        out = self.blend_image(out)
        started = clock()
        image = qimage(out, True)
        self.uicost["Preview setup"] = (clock() - started) * 1000
        if self.encoder:
            self.encoder.push(clock(), out)
        if self.detach_view.isVisible():
            self.detach_view.im = image
            self.detach_view.update()
        if preview:
            self.preview.im = image
            self.preview.raw = (
                qimage(raw) if raw is not None and self.split.isChecked() else None
            )
            self.preview.update()
        self.tv.im = image
        if self.tv.isVisible():
            self.tv.update()
        if self.lan:
            self.lan.push(out)
        if self.cam:
            self.cam.push(out)

    def show_standby(self, t, lost):
        key = self.name(), id(self.logo), lost
        if key != self.boardkey:
            self.board = bc.slate(self.name(), self.logo, lost)
            self.boardkey = key
            self.laststand = 0
        if t - self.laststand > 0.35:
            self.laststand = t
            preview = bool(self.pipe or self.retry or self.hold.isChecked())
            if not preview and self.preview.im:
                self.preview.im = None
                self.preview.raw = None
                self.preview.update()
            self.deliver(self.board, preview=preview)

    def tick(self):
        t = clock()
        if self.closed:
            return
        if t - getattr(self, "last_controls", 0) >= 0.016:
            self.studio_tick(t)
            self.last_controls = t
        if t - self.cycle > 0.50:
            self.slow_tick(t)
            self.cycle = t
            self.probe_tick(t)
            self.cal_tick()
            self.air.setText(
                "  •  ".join(
                    n
                    for n, b in [
                        ("SEND", self.encoder),
                        ("MIC", self.active_mic()),
                        ("B", self.bcam),
                        ("TV", self.lan),
                        ("CAM", self.cam),
                        ("RMT", self.remote),
                    ]
                    if b
                )
            )
            if self.cam:
                if self.cam.error:
                    err = self.cam.error
                    self.webcam.setChecked(False)
                    self.camera(False)
                    self.camnote.setText(
                        "Install OBS Studio with Virtual Camera, leave OBS closed and try again. "
                        + err[:120]
                    )
                    self.message("Virtual camera unavailable • see Output")
                else:
                    self.camnote.setText(self.cam.info)
            if self.lan and self.lan.error:
                self.share.setChecked(False)
                self.message(self.lan.error)
                self.toggle_lan(False)
            if self.rec:
                if self.rec.error:
                    self.record(False)
                else:
                    sec = int(t - self.rstart)
                    self.recbtn.setText("■  %02d:%02d" % (sec // 60, sec % 60))
            duration = self.replay.duration()
            self.repbtn.setEnabled(duration > 0.2 or not self.value("buffer"))
            self.bufnote.setText(
                "%.1f s  /  %.1f MB" % (duration, self.replay.used / 1e6)
            )
            if self.retry and (not self.value("retry")):
                self.stop()
            if self.retry and t >= self.retry:
                if self.detected or sys.platform != "win32":
                    self.start("usb", True)
                else:
                    self.retry = t + 2
                    self.message(
                        "Waiting for USB. If the adapter needs setup, stop the feed and choose System → USB setup."
                    )
        p = self.pipe
        if p and (p.error or t - (p.last or self.since) > 13):
            self.lost(
                p.error
                or (
                    "Screen Cast stopped. Restart it on the goggles, then reconnect."
                    if p.source == "cast"
                    else (
                        "No V2 video. Check the cable and active air link."
                        if p.source == "v2"
                        else "No camera frames received. Check LiveView sharing."
                    )
                )
            )
            p = None
        fresh = False
        if p:
            try:
                ts, raw, out = p.take(clock())
                self.benchframe = raw
                self.uicost.pop("Watermark", None)
                if self.value("watermark"):
                    stamp = clock()
                    out = self.mark.add(
                        out,
                        self.name(),
                        self.logo,
                        self.value("corner"),
                        self.value("opacity"),
                    )
                    self.uicost["Watermark"] = (clock() - stamp) * 1000
                if self.resume or (
                    self.last is None
                    and p.source in ("usb", "cast", "v2")
                    and self.value("autorec")
                ):
                    self.resume = False
                    self.recbtn.setChecked(True)
                    self.record(True)
                if self.rec:
                    self.rec.push(ts, out)
                if self.value("buffer"):
                    self.replay.push(ts, out)
                self.last = t
                self.recbtn.setEnabled(True)
                fresh = True
            except queue.Empty:
                pass
        if fresh:
            self.shape = f"{out.shape[1]} × {out.shape[0]}"
        signal = bool(p and self.last and t - self.last < 1.0)
        if t - self.sample >= 1:
            elapsed = t - self.sample
            self.sample = t
            now = (p.count, p.player.presented, p.nbytes) if p else (0, 0, 0)
            fps, rate, mbps = [(n - o) / elapsed for n, o in zip(now, self.laststat)]
            self.laststat = now
            self.update_rates(p, elapsed, fps, rate)
            for m, x, fmt in zip(
                self.meters,
                [
                    mbps * 8e-6 if p and p.source in ("usb", "cast", "v2") else None,
                    (self.outputrate if signal else None),
                    p.delay if signal else None,
                    p.correction if signal else None,
                    self.meter.cpu,
                    self.meter.gpu,
                ],
                ["{:.1f} Mb/s", "{:.1f}", "{:.1f} ms", "{:.0f}%", "{:.0f}%", "{:.0f}%"],
            ):
                m.sample(x, fmt)
            if signal:
                self.engine.setText(f"{p.backend}   /   {p.track}   /   {p.zoom:.2f}×")
                self.gpunote.setText(
                    p.backend
                    + " • "
                    + ("OpenCL requested" if self.value("gpu") else "CPU selected")
                )
                self.info.setText(
                    f"{self.shape}  •  {self.outputrate:.1f} fps out  "
                    + (p.warning or p.ai_info or self.pace_hint)
                )
                self.info.setToolTip(self.rates)
            else:
                self.info.setText("No incoming video")
                self.engine.clear()

        if self.replay.playing:
            shot = self.replay.next(t)
            if self.replay.playing:
                if shot is not None:
                    self.source.setText("REPLAY")
                    self.state.setText(
                        "Live capture continues" if signal else "Buffered video"
                    )
                    self.deliver(shot)
                    self.timertext.setText("%.1f s" % (t - self.replay.start))
                return
        caption = "Replay" if self.value("buffer") else "Arm replay"
        if self.repbtn.text() != caption:
            self.repbtn.setText(caption)
        if self.timertext.text():
            self.timertext.clear()
        if not self.hold.isChecked() and self.alternate(t):
            return
        if self.hold.isChecked() or not signal:
            lost = bool((self.retry or (p and self.last)) and not self.hold.isChecked())
            self.source.setText("SIGNAL LOST" if lost else "STANDBY")
            self.state.setText("Waiting for video" if p or self.retry else "")
            self.show_standby(t, lost)
        elif fresh:
            self.source.setText(self.title)
            self.state.setText(
                "LIVE" if p.source in ("usb", "cast", "v2") else "PLAYING"
            )
            self.deliver(out, raw)
            self.laststand = 0

    def usb(self, autostart=False):
        if self.pipe or self.job is not None:
            return
        if sys.platform != "win32":
            self.note.setText("DJI OTG setup requires Windows.")
            return
        self.autostart = autostart
        try:
            adapter, ready = usbwin.inspect()
            if ready:
                self.usb_ready(adapter)
                return
            msg = (
                f"Goggles 3 found on {adapter.name} (interface {adapter.idx}).\n\n"
                "Set this USB adapter to 192.168.60.1 / 24 with no gateway for this Windows session? "
                "This replaces automatic IPv4 settings on that adapter until restart. "
                "Windows will ask for administrator permission for netsh.exe. "
                "Leave the goggles connected until setup finishes."
            )
            if (
                QMessageBox.question(
                    self,
                    "Goggles 3 USB setup",
                    msg,
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.No,
                )
                != QMessageBox.Yes
            ):
                self.note.setText("Setup cancelled. No changes made.")
                return
            usbwin.request_address(adapter)
            self.job = (adapter.guid, clock() + 15)
            for b in [self.setup, self.go, self.file, self.demo, self.cast_btn]:
                b.setEnabled(False)
            self.note.setText("Waiting for Windows to confirm the goggles address…")
            QTimer.singleShot(400, self.verify_usb)
        except Exception as ex:
            self.usb_problem(str(ex))

    def unlock_usb(self):
        self.job = None
        for b in [self.setup, self.go, self.file, self.demo, self.cast_btn]:
            b.setEnabled(True)

    def usb_problem(self, reason):
        self.unlock_usb()
        self.note.setText("USB setup incomplete. Check the connection and try again.")
        QMessageBox.warning(self, "DRIFT 4.0  /  USB setup", reason)

    def usb_ready(self, adapter):
        self.unlock_usb()
        self.note.setText(
            "Goggles ready on "
            + adapter.name
            + ". Enable LiveView sharing and choose Connect goggles, then DJI OTG."
        )
        if self.autostart:
            self.start("usb")

    def verify_usb(self):
        if self.job is None:
            return
        guid, until = self.job
        try:
            adapter, ready = usbwin.inspect()
            if adapter.guid != guid:
                self.usb_problem(
                    "Goggles adapter changed during setup. Please reconnect."
                )
                return
            if ready:
                self.usb_ready(adapter)
                return
            msg = "Address not applied. Check that you approved the Windows prompt or use the manual setup in START HERE.txt."
        except Exception as ex:
            msg = str(ex)
        if clock() > until:
            self.usb_problem(msg)
        else:
            QTimer.singleShot(500, self.verify_usb)

    def closeEvent(self, e):
        if self.cutjob or (self.editor and self.editor.job):
            self.message("Wait for the replay or export to finish before closing.")
            e.ignore()
            return
        if self.job is not None:
            e.ignore()
            return
        self.closed = True
        self.timer.stop()
        self.meter.stop.set()
        if self.cal_task:
            self.cal_task["stop"] = True
        if self.lan:
            self.lan.close()
        if self.cam:
            self.cam.close()
        self.stop()
        self.replay.close()
        self.tv.close()
        self.end_studio()
        self.cfg.setValue("state", json.dumps(self.snapshot(True)))
        self.cfg.sync()
        e.accept()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setApplicationName("DRIFT Studio")
    app.setApplicationVersion("4.0.0")
    design.load_font()
    app.setWindowIcon(QIcon(str(HERE.parent / "Drift.png")))
    app.setStyle("Fusion")
    app.setStyleSheet(CSS)
    w = Main()
    w.show()
    sys.exit(app.exec())
