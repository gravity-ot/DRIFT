"""Public studio layout, artwork and connection chooser."""

from pathlib import Path
import math
from PySide6.QtCore import Qt, QSize, QUrl, QPointF
from PySide6.QtGui import (
    QIcon,
    QPixmap,
    QDesktopServices,
    QPainter,
    QFontDatabase,
    QColor,
    QPen,
    QPainterPath,
    QRadialGradient,
    QLinearGradient,
)
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QGridLayout,
    QLabel,
    QDialog,
    QPushButton,
    QToolButton,
    QSizePolicy,
    QTabWidget,
    QButtonGroup,
)

ASSETS = Path(__file__).resolve().parent / "assets"
ROOT = ASSETS.parent.parent


def style(light=False):
    colors = (
        (
            "#f0f4f7",
            "#ffffff",
            "#eff3f6",
            "#d9e1e7",
            "#182531",
            "#536678",
            "#00795a",
            "#d9f6eb",
            "#e3ecf2",
            "#7d8e98",
            "#bf3b47",
            "#fdfefe",
        )
        if light
        else (
            "#0c1014",
            "#14191f",
            "#1d242c",
            "#2a323c",
            "#edf2f6",
            "#9aa9b9",
            "#6cebc1",
            "#15372f",
            "#27323c",
            "#748190",
            "#ff838c",
            "#0f141a",
        )
    )
    (
        base,
        panel,
        button,
        edge,
        ink,
        soft,
        accent,
        selected,
        hover,
        disabled,
        rec,
        field,
    ) = colors
    # Paths in Qt style sheets use forward slashes.
    arrow = (
        ASSETS / ("chevron-downl.png" if light else "chevron-downp.png")
    ).as_posix()
    tick = (ASSETS / "checkd.png").as_posix()
    return f"""
    QWidget {{color:{ink};font: 13px 'Inter','Segoe UI';selection-color:#071914;selection-background-color:#6bf0c6;}}
    QMainWindow,QDialog,QWidget#root,QMessageBox {{background:{base}}}
    QLabel {{background:transparent;}}
    QLabel#title {{font-size:21px;font-weight:800;letter-spacing:.5px}}
    QLabel#word {{font-size:21px;font-weight:850;letter-spacing:3px}}
    QLabel#cap,QLabel#tag {{color:{soft};font-size:10px;font-weight:700;letter-spacing:1.1px}}
    QLabel#tag {{padding:4px 7px;border-radius:5px;background:{button};letter-spacing:.7px}}
    QLabel#sub {{color:{soft};font-size:12px}}
    QLabel#val,QLabel#good {{font-weight:600;color:{accent};font-size:12px}}
    QLabel#good {{font-size:11px;letter-spacing:.7px}}
    QLabel#stat {{font-size:17px;font-weight:650}}
    QLabel#h2 {{font-size:17px;font-weight:680}}
    QLabel#hero {{font-size:30px;font-weight:690;letter-spacing:-.6px;color:#f0f8f8;}}
    QLabel#caption {{font-size:13px;color:#a9bac4}}
    QLabel#micro {{font-size:11px;font-weight:550;color:#8b9ea9}}
    QLabel#pill {{color:{accent};font-size:10px;letter-spacing:1.1px;font-weight:680;background:{selected};border-radius:6px;padding:6px 10px}}
    QFrame#head {{background:{panel};border-bottom:1px solid {edge}}}
    QFrame#box,QFrame#shell,QFrame#card {{background:{panel};border-radius:12px;border:1px solid {edge}}}
    QFrame#box {{border-radius:9px}}
    QFrame#rule {{background:{edge}}}
    QFrame#rail {{background:{panel};border-left:1px solid {edge}}}
    QWidget#page,QScrollArea,QTabWidget::pane,QScrollArea>QWidget>QWidget {{background:{panel};border:none}}
    QPushButton,QLineEdit,QDoubleSpinBox,QSpinBox,QComboBox {{
      background:{button};border:1px solid {edge};border-radius:7px;padding:7px 10px;font-weight:530;min-height:17px;
    }}
    QPushButton#quiet,QPushButton#nav {{background:transparent;border-color:transparent;color:{soft};padding:7px 9px}}
    QPushButton#nav {{font-weight:580;padding:9px 11px}}
    QPushButton#nav:checked {{background:{selected};color:{accent};}}
    QPushButton#small {{background:transparent;border:1px solid transparent;color:{soft};padding:4px 6px;font-size:12px}}
    QPushButton#small:checked {{background:{selected};color:{accent};}}
    QPushButton#preset {{text-align:left;padding:9px 10px;font-size:12px;border-radius:8px}}
    QPushButton#preset:checked {{border:1px solid {accent};background:{selected};color:{accent};font-weight:670}}
    QPushButton:hover,QComboBox:hover,QPushButton#nav:hover,QPushButton#quiet:hover,QPushButton#small:hover,QPushButton#preset:hover {{background:{hover};color:{ink}}}
    QPushButton:checked {{background:{selected};color:{accent};border-color:{accent}}}
    QPushButton:pressed {{background:{edge}}}
    QPushButton#go {{background:#6cebc1;color:#08231d;border:1px solid #6cebc1;font-weight:680;padding:9px 15px}}
    QPushButton#go:hover {{background:#92f6d5;border-color:#92f6d5}}
    QPushButton#go:pressed {{background:#49ceaa}}
    QPushButton#demo {{background:#1c2830;color:#eaf4f6;border-color:#35444a;font-weight:580;padding:9px 15px}}
    QPushButton#demo:hover {{background:#2b3941}}
    QPushButton#record {{color:{rec};font-weight:650}}
    QPushButton#record:checked {{background:#9e293e;color:white;border-color:#ff879e}}
    QPushButton#record:disabled,QPushButton:disabled,QComboBox:disabled,QPushButton#go:disabled,QPushButton#demo:disabled {{background:{button};color:{disabled};border-color:{edge}}}
    QPushButton:focus,QComboBox:focus,QLineEdit:focus,QDoubleSpinBox:focus,QToolButton:focus {{border:1px solid {accent};}}
    QToolButton {{color:{soft};border:1px solid transparent;font-size:11px;font-weight:550;border-radius:9px;padding:3px}}
    QToolButton:hover {{background:{hover};color:{ink}}}
    QToolButton:checked {{color:{accent};background:{selected};font-weight:640}}
    QComboBox {{padding-right:8px}}
    QComboBox::drop-down {{border:none;width:25px}}
    QComboBox::down-arrow {{image:url("{arrow}");width:14px;height:14px}}
    QLineEdit,QDoubleSpinBox {{background:{field};font-weight:450}}
    QComboBox QAbstractItemView,QMenu {{background:{panel};color:{ink};selection-background-color:{selected};selection-color:{accent};outline:none;border:1px solid {edge};padding:4px}}
    QMenu::item {{padding:7px 14px}}
    QMenu::item:selected {{background:{selected};color:{accent}}}
    QDoubleSpinBox::up-button,QDoubleSpinBox::down-button {{width:15px;border:none;background:{button}}}
    QDoubleSpinBox::down-arrow {{image:url("{arrow}");width:11px;height:11px}}
    QDoubleSpinBox::up-arrow {{image:url("{arrow.replace('chevron-down','chevron-up')}");width:11px;height:11px}}
    QSlider {{min-height:18px}}
    QSlider::groove:horizontal {{height:4px;background:{edge};border-radius:2px}}
    QSlider::sub-page:horizontal {{background:{accent};border-radius:2px}}
    QSlider::handle:horizontal {{width:12px;margin:-5px 0;background:{accent};border:1px solid {panel};border-radius:7px}}
    QSlider::handle:horizontal:hover {{border-color:{accent};background:{ink}}}
    QCheckBox {{spacing:9px;min-height:23px}}
    QCheckBox::indicator {{width:15px;height:15px;border:1px solid {disabled};border-radius:5px;background:{field}}}
    QCheckBox::indicator:checked {{background:#6cebc1;image:url("{tick}");border:1px solid #6cebc1}}
    QScrollBar:vertical {{background:transparent;width:6px;margin:2px 0}}
    QScrollBar::handle:vertical {{background:{edge};border-radius:3px;min-height:40px}}
    QScrollBar::handle:vertical:hover {{background:{soft}}}
    QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical {{background:transparent}}
    QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {{height:0}}
    QToolTip {{background:{panel};color:{ink};padding:6px;border:1px solid {edge}}}
    QProgressBar {{border:none;background:{edge};border-radius:5px;text-align:center;min-height:10px}}
    QProgressBar::chunk {{border-radius:5px;background:{accent}}}
    """


def load_font():
    QFontDatabase.addApplicationFont(str(ASSETS / "Inter.ttf"))


def icon(name, shade="p"):
    return QIcon(str(ASSETS / (name + shade + ".png")))


def decorate(b, name, size=17, shade=None):
    b.setIconSize(QSize(size, size))
    b.setProperty("glyph", name)
    b.setProperty("shade", shade)
    b.setCursor(Qt.PointingHandCursor)
    refresh_icon(b)
    if b.isCheckable():
        b.toggled.connect(lambda on: refresh_icon(b))
    return b


def refresh_icon(b):
    key = b.property("glyph")
    if not key:
        return
    light = QApplication.instance().property("light")
    tint = b.property("shade") or (
        ("g" if light else "a") if b.isChecked() else ("l" if light else "p")
    )
    b.setIcon(icon(key, tint))


def theme(main, light):
    app = QApplication.instance()
    app.setProperty("light", light)
    app.setStyleSheet(style(light))
    for b in main.findChildren(QPushButton) + main.findChildren(QToolButton):
        refresh_icon(b)


def panel(name, margins=(0, 0, 0, 0), space=0, h=False):
    f = QFrame()
    f.setObjectName(name)
    lay = (QHBoxLayout if h else QVBoxLayout)(f)
    lay.setContentsMargins(*margins)
    lay.setSpacing(space)
    return f, lay


def line(vertical=False):
    f = QFrame()
    f.setObjectName("rule")
    if vertical:
        f.setFixedSize(1, 22)
    else:
        f.setFixedHeight(1)
    return f


def draw_idle(view, painter):
    # Cache an original vector terrain map. No work is done on live frames.
    w, h = view.width(), view.height()
    tile = getattr(view, "terrain", None)
    if tile is not None and tile.size() == view.size():
        painter.drawPixmap(0, 0, tile)
        return
    view.terrain = tile = QPixmap(view.size())
    tile.fill(QColor("#091216"))
    p = QPainter(tile)
    p.setRenderHint(QPainter.Antialiasing)
    grad = QRadialGradient(0.48 * w, 0.31 * h, 0.67 * w)
    grad.setColorAt(0, QColor("#162c30"))
    grad.setColorAt(0.56, QColor("#0b191f"))
    grad.setColorAt(1, QColor("#091117"))
    p.fillRect(view.rect(), grad)
    p.setPen(QColor(100, 180, 179, 19))
    for x in range(w // 2 % 28, w, 28):
        for y in range(h // 2 % 28, h, 28):
            p.drawPoint(x, y)
    for i in range(62):
        t = i / 61
        path = QPainterPath()
        path.moveTo(-0.10 * w, (0.14 + 0.85 * t) * h)
        path.cubicTo(
            0.19 * w,
            (0.13 + 1.06 * t) * h,
            0.065 * w,
            (0.92 + 0.29 * t) * h,
            (0.41 + 0.18 * t) * w,
            (0.96 + 0.29 * t) * h,
        )
        path.cubicTo(
            0.87 * w,
            (1.04 + 0.11 * t) * h,
            (0.74 + 0.18 * t) * w,
            (0.36 + 0.39 * t) * h,
            1.14 * w,
            (-0.14 + 0.66 * t) * h,
        )
        p.setPen(
            QPen(
                QColor(83, 202, 171, 21 + int(19 * t) + (10 if i % 6 == 0 else 0)), 0.85
            )
        )
        p.drawPath(path)
    for i in range(22):
        path = QPainterPath()
        path.moveTo(0.44 * w, -0.16 * h + i * h * 0.009)
        path.cubicTo(
            0.81 * w,
            -0.16 * h + i * h * 0.003,
            0.69 * w,
            0.29 * h + i * h * 0.022,
            1.1 * w,
            0.20 * h + i * h * 0.012,
        )
        p.setPen(QPen(QColor(73, 153, 173, 16), 0.9))
        p.drawPath(path)
    for x, dx in [(20, 1), (w - 20, -1)]:
        for y, dy in [(20, 1), (h - 20, -1)]:
            p.setPen(QPen(QColor(140, 199, 192, 94), 1.5))
            p.drawLine(x, y, x + dx * 15, y)
            p.drawLine(x, y, x, y + dy * 15)
    p.end()
    painter.drawPixmap(0, 0, tile)


def welcome(s, ui):
    overlay = QVBoxLayout(s.preview)
    overlay.setContentsMargins(0, 0, 0, 0)
    host = s.preview.welcome = QWidget()
    overlay.addWidget(host)
    v = QVBoxLayout(host)
    v.setSpacing(0)
    v.setContentsMargins(0, 0, 0, 0)
    v.addStretch()

    def center(w):
        v.addWidget(w, 0, Qt.AlignHCenter)

    icon_label = ui.label()
    icon_label.setPixmap(icon("radio", "a").pixmap(42, 42))
    center(icon_label)
    v.addSpacing(12)
    center(ui.label("Ready for video", "hero"))
    v.addSpacing(6)
    center(ui.label("Connect compatible DJI goggles or drop a video here.", "caption"))
    v.addSpacing(22)
    r = QHBoxLayout()
    r.setSpacing(10)
    r.addStretch()
    for b in [s.go, s.demo]:
        b.setMinimumHeight(24)
        r.addWidget(b)
    r.addStretch()
    v.addLayout(r)
    v.addStretch()


def choose(s, ui):
    if s.pipe or s.retry or s.job is not None:
        return
    dialog = QDialog(s)
    dialog.setWindowTitle("DRIFT  /  Connect goggles")
    dialog.setFixedWidth(518)
    v = QVBoxLayout(dialog)
    v.setContentsMargins(25, 24, 25, 23)
    v.setSpacing(11)
    v.addWidget(ui.label("Connect goggles", "title"))
    v.addWidget(
        ui.label("Choose how your goggles send video to this computer.", "sub", True)
    )
    v.addSpacing(4)
    v.addWidget(ui.label("DJI GOGGLES 3", "cap"))

    def choice(title, desc, glyph, code):
        box, layout = panel("card", (14, 13, 14, 13), 8)
        b = decorate(ui.btn(" " + title, lambda: dialog.done(code)), glyph)
        b.setMinimumHeight(20)
        layout.addWidget(b)
        layout.addWidget(ui.label(desc, "sub", True))
        v.addWidget(box)

    choice(
        "TinkerGlass Screen Cast",
        "USB or Wi-Fi with DJI OTG off. Needs the TinkerGlass Screen Cast mod. Choose a clean picture or keep the flight overlay.",
        "screen-share",
        2,
    )
    choice(
        "DJI OTG",
        "Connect a USB data cable. Turn on OTG and LiveView sharing in the goggles. DRIFT will check the Windows adapter.",
        "cable",
        3,
    )
    v.addSpacing(5)
    v.addWidget(ui.label("DJI FPV GOGGLES V2     /     EXPERIMENTAL", "cap"))
    choice(
        "FPV Goggles V2 USB",
        "For the V2 model with an active air link and WinUSB on the video interface (MI_03). DRIFT does not install drivers.",
        "usb",
        4,
    )
    ui.row(
        v,
        ui.btn("Compatibility", lambda: guide(s, ui), "quiet"),
        None,
        ui.btn("Cancel", dialog.reject),
    )
    result = dialog.exec()
    if s.pipe or s.retry or s.job is not None:
        return
    if result == 2:
        s.cast_btn.click()
    elif result == 3:
        s.live()
    elif result == 4:
        s.start("v2")


def guide(s, ui):
    d = QDialog(s)
    d.setWindowTitle("About DRIFT")
    d.setFixedWidth(500)
    v = QVBoxLayout(d)
    v.setContentsMargins(26, 24, 26, 24)
    v.setSpacing(12)
    badge = ui.label()
    badge.setPixmap(
        QPixmap(str(ROOT / "Drift.png")).scaledToWidth(40, Qt.SmoothTransformation)
    )
    ui.row(
        v,
        badge,
        ui.label("DRIFT", "word"),
        ui.label("4.0", "tag"),
        None,
        ui.label("Made by Oded Terner", "val"),
    )
    v.addWidget(
        ui.label(
            "A live video studio for DJI digital FPV systems with compatible goggles.",
            "h2",
            True,
        )
    )
    for title, text in [
        (
            "COMPATIBLE INPUTS",
            "DJI Goggles 3   •   DJI OTG or TinkerGlass Screen Cast\nDJI FPV Goggles V2   •   Experimental USB with WinUSB",
        ),
        (
            "BEFORE CONNECTING",
            "Pair your aircraft or air unit with your goggles first. Video output depends on firmware and mode. Goggles 2, Integra and N3 do not have direct inputs here.",
        ),
        (
            "FIRST SESSION",
            "Start with Try demo. Use Compare to check stabilization, then choose a display and Fullscreen for a TV. Record saves to your Videos folder by default. Open Clip editor for trims and exports.",
        ),
        (
            "SPECTATOR VIDEO",
            "Video processing adds delay. Always fly using your goggles. Use TV sharing and remote control only on a trusted private network.",
        ),
    ]:
        v.addWidget(ui.label(title, "cap"))
        v.addWidget(ui.label(text, "", True))
    v.addWidget(
        ui.label(
            "Independent software. No affiliation with DJI or TinkerGlass.", "sub", True
        )
    )

    def read(rel):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(ROOT / rel)))

    ui.row(
        v,
        ui.btn("User guide", lambda: read("START HERE.txt")),
        ui.btn("Licenses", lambda: read("licenses/NOTICE.txt")),
        None,
        ui.btn("Done", d.accept, "go"),
    )
    d.exec()


def modes(s, ui):
    v = s.picture_top
    s.mode.setParent(s)
    s.mode.hide()
    presets = [
        (
            6,
            "Strong",
            "scan-line",
            "Maximum stabilization with 240 ms of look-ahead and a 32% zoom limit.",
        ),
        (
            4,
            "Smooth TV",
            "tv-minimal",
            "Paced 720p output with 150 ms of look-ahead for smoother viewing.",
        ),
        (
            2,
            "Cinematic",
            "clapperboard",
            "Longer 280 ms look-ahead, warm colour and auto exposure.",
        ),
        (
            3,
            "Broadcast",
            "radio",
            "Auto exposure and white balance with 150 ms of look-ahead.",
        ),
        (1, "Performance", "zap", "720p processing without look-ahead or pacing."),
        (
            5,
            "Direct",
            "arrow-right",
            "Turn off stabilization and look-ahead for the shortest processing path.",
        ),
    ]
    grid = QGridLayout()
    grid.setSpacing(7)
    group = s.mode_buttons = QButtonGroup(s)

    def pick(code):
        s.mode.setCurrentIndex(code)
        s.mode_changed(code)

    for n, (code, title, glyph, helptext) in enumerate(presets):
        btn = decorate(
            ui.btn(" " + title, lambda _, code=code: pick(code), "preset", True),
            glyph,
            16,
        )
        btn.setToolTip(helptext)
        group.addButton(btn, code)
        grid.addWidget(btn, n // 2, n % 2)
    grid.setColumnStretch(0, 1)
    grid.setColumnStretch(1, 1)
    v.insertLayout(1, grid)

    def refresh(i):
        item = group.button(i)
        if item:
            item.setChecked(True)
        else:
            group.setExclusive(False)
            for b in group.buttons():
                b.setChecked(False)
            group.setExclusive(True)

    s.mode.currentIndexChanged.connect(refresh)


def sidebar(s, ui, body):
    frame, nav = panel("rail", (7, 10, 7, 10), 5)
    frame.setFixedWidth(84)
    entries = [
        ("Picture", "sliders-horizontal"),
        ("Enhance", "sparkles"),
        ("Record", "video"),
        ("Broadcast", "radio"),
        ("Output", "tv-minimal"),
        ("Delays", "activity"),
        ("System", "settings"),
    ]
    s.navigation = QButtonGroup(s)
    for idx, (title, glyph) in enumerate(entries):
        b = QToolButton()
        b.setText(title)
        b.setCheckable(True)
        b.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
        decorate(b, glyph, 21)
        b.setFixedSize(70, 58)
        b.setToolTip(s.page.itemText(idx))
        b.clicked.connect(lambda checked, idx=idx: s.page.setCurrentIndex(idx))
        if idx == 6:
            nav.addStretch()
        nav.addWidget(b)
        s.navigation.addButton(b, idx)

    def select(idx):
        s.navigation.button(idx).setChecked(True)
        s.panel_title.setText(s.page.itemText(idx))
        s.panel_reset.setVisible(idx == 0)

    s.page.currentIndexChanged.connect(select)
    select(0)
    body.addWidget(frame)


def build(s, ui):
    load_font()
    root = QWidget()
    root.setObjectName("root")
    s.setCentralWidget(root)
    s.setAcceptDrops(True)
    layout = QVBoxLayout(root)
    layout.setSpacing(0)
    layout.setContentsMargins(0, 0, 0, 0)
    head, top = panel("head", (20, 12, 19, 12), 9, True)
    layout.addWidget(head)
    badge = ui.label()
    badge.setPixmap(
        QPixmap(str(ROOT / "Drift.png")).scaledToWidth(35, Qt.SmoothTransformation)
    )
    top.addWidget(badge)
    top.addWidget(ui.label("DRIFT", "word"))
    top.addWidget(ui.label("4.0", "tag"))
    top.addSpacing(16)
    top.addWidget(line(True))
    top.addSpacing(10)
    live = decorate(
        ui.btn(" Monitor", lambda: s.page.setCurrentIndex(0), "nav", True),
        "monitor-play",
    )
    live.setChecked(True)
    live.clicked.connect(lambda: live.setChecked(True))
    top.addWidget(live)
    top.addWidget(decorate(ui.btn(" Clip editor", s.open_editor, "nav"), "scissors"))
    top.addWidget(decorate(ui.btn(" Recordings", s.clips, "nav"), "folder-open"))
    top.addStretch()
    s.air = ui.label("", "val")
    s.air.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    top.addWidget(s.air, 2)
    s.air.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
    s.help = decorate(ui.btn(" Help", lambda: guide(s, ui), "quiet"), "circle-help")
    top.addWidget(s.help)
    top.addWidget(line(True))
    top.addSpacing(4)
    s.file = decorate(ui.btn(" Open clip", s.clip), "file-video")
    top.addWidget(s.file)
    s.stopbutton = decorate(
        ui.btn(" Stop feed", lambda: s.stop(), "record"), "circle-stop"
    )
    top.addWidget(s.stopbutton)
    s.stopbutton.hide()
    s.setup = decorate(ui.btn(" USB setup", lambda: s.usb(False)), "cable")
    s.usbflag = ui.label("Checking OTG", "sub")
    s.cast_btn = ui.btn("Screen Cast", s.cast_dialog)
    s.cast_btn.setParent(s)
    s.cast_btn.hide()
    s.cast_settings = s.read(
        "cast", dict(wifi=False, clean=True, host="192.168.4.1", port=47800)
    )
    s.go = decorate(
        ui.btn(
            " Connect goggles",
            lambda: s.stop() if s.pipe or s.retry else choose(s, ui),
            "go",
        ),
        "plug",
        18,
        "d",
    )
    s.demo = decorate(
        ui.btn(" Try demo", lambda: s.start("demo"), "demo"), "circle-play", 18, "p"
    )
    body = QHBoxLayout()
    body.setSpacing(0)
    layout.addLayout(body, 1)
    mid = QHBoxLayout()
    mid.setSpacing(14)
    mid.setContentsMargins(16, 14, 14, 8)
    body.addLayout(mid, 1)
    a = QVBoxLayout()
    a.setSpacing(11)
    mid.addLayout(a, 1)
    monitor, monitor_layout = panel("shell", (1, 1, 1, 1))
    a.addWidget(monitor, 1)
    strip, row = panel("", (13, 8, 11, 8), 7, True)
    monitor_layout.addWidget(strip)
    s.source = ui.label("STANDBY", "pill")
    s.state = ui.label("", "sub")
    s.state.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    row.addWidget(s.source)
    row.addWidget(s.state, 1)
    s.original = decorate(ui.btn(" Original", s.bypass, "small", True), "eye", 16)
    s.original.setToolTip(
        "Bypass processing on all outputs. The watermark stays active."
    )
    s.split = decorate(
        ui.btn(" Compare", s.compare, "small", True), "square-split-horizontal", 16
    )
    s.split.setToolTip(
        "View the original on the left and processed picture on the right. Only this monitor changes."
    )
    pop = decorate(ui.btn("", s.popout, "small"), "picture-in-picture-2", 17)
    pop.setToolTip("Open a separate monitor")
    pop.setAccessibleName("Pop out monitor")
    for child in (s.original, s.split, line(True), pop):
        row.addWidget(child)
    s.preview = ui.Screen()
    monitor_layout.addWidget(s.preview, 1)
    welcome(s, ui)
    s.preview.setMinimumHeight(206)
    strip, row = panel("", (14, 9, 14, 9), 10, True)
    monitor_layout.addWidget(strip)
    s.info = ui.label("No incoming video", "sub")
    s.info.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    s.engine = ui.label("", "sub")
    s.timertext = ui.label("", "val")
    row.addWidget(s.info, 1)
    row.addWidget(s.timertext)
    row.addWidget(s.engine)
    s.recbtn = ui.btn("●  Record", s.record, "record", True)
    s.recbtn.setEnabled(False)
    s.repbtn = ui.btn("Arm replay", s.replay_now)
    s.repbtn.setToolTip("Start a 30-second rolling buffer. Press Replay to watch it.")
    s.span = ui.combo(["5 s", "10 s", "15 s", "30 s"])
    s.span.setCurrentIndex(3)
    s.span.setToolTip("Replay length")
    s.span.setMinimumWidth(74)
    s.screen = ui.combo()
    s.screen.setMinimumWidth(119)
    s.screens()
    QApplication.instance().screenAdded.connect(s.screens)
    QApplication.instance().screenRemoved.connect(s.screens)
    s.showtv = decorate(ui.btn(" Fullscreen", s.project), "maximize", 15)
    s.hold = decorate(ui.btn(" Standby", s.standby, "small", True), "pause", 15)
    s.hold.setToolTip(
        "Show the standby card on spectator outputs. Recording continues."
    )
    s.tabs = QTabWidget()
    s.tabs.setFixedWidth(346)
    inspector, side = panel("shell", (1, 1, 1, 7))
    mid.addWidget(inspector)
    strip, row = panel("", (16, 11, 13, 11), 6, True)
    side.addWidget(strip)
    s.panel_title = ui.label("", "h2")
    row.addWidget(s.panel_title)
    row.addStretch()
    s.panel_reset = decorate(ui.btn(" Reset", s.reset, "small"), "rotate-ccw", 14)
    row.addWidget(s.panel_reset)
    side.addWidget(line())
    side.addWidget(s.tabs, 1)
    s.page = ui.combo()
    s.page.setParent(s)
    s.page.hide()
    s.picture()
    s.outputs()
    s.system()
    s.build3(ui, a)
    modes(s, ui)
    sidebar(s, ui, body)
    s.speed.setToolTip("Replay speed")
    s.speed.setFixedWidth(100)
    s.span.setFixedWidth(88)
    s.speed.setMinimumWidth(82)
    s.saver.setToolTip("Save up to 30 seconds from the replay buffer")
    toolbar, tools = panel("shell", (11, 10, 11, 10), 7, True)
    a.addWidget(toolbar)
    transport, buttons = panel("", space=7, h=True)
    for b in [s.recbtn, s.repbtn, s.span, s.speed, s.saver]:
        buttons.addWidget(b)
    display, out = panel("", space=7, h=True)
    out.addStretch()
    out.addWidget(s.screen)
    out.addWidget(s.showtv)
    tools.addWidget(transport)
    tools.addWidget(display, 1)
    s.video_toolbar = tools
    # The extra controls remain reachable on smaller screens via the header.
    header = monitor_layout.itemAt(0).widget().layout()
    header.insertWidget(2, s.hold)
    labels = ["LINK RATE", "OUTPUT FPS", "PROCESS", "CORRECTION", "CPU", "GPU"]
    colours = ["#56c5ed", "#6cebc1", "#ffb976", "#ab9aff", "#65bfee", "#72ddca"]
    tips = [
        "Incoming video link, including packet headers",
        "Different frames displayed per second",
        "Processing delay. See Delays for a breakdown.",
        "Percentage of available stabilization crop in use",
        "System processor use",
        "Busiest GPU engine on this computer",
    ]
    s.meters = [ui.Meter(n, c) for n, c in zip(labels, colours)]
    s.meter_panel, bar = panel("", space=7, h=True)
    a.addWidget(s.meter_panel)
    for meter in s.meters:
        bar.addWidget(meter)
    for i, (meter, tip) in enumerate(zip(s.meters, tips)):
        bar.setStretch(i, 1)
        meter.setToolTip(tip)
    foot, low = panel("", (19, 4, 18, 10), 9, True)
    layout.addWidget(foot)
    seal = ui.label()
    seal.setPixmap(icon("info", "p").pixmap(15, 15))
    low.addWidget(seal)
    s.note = ui.label("For spectators only. Fly using your goggles.", "sub")
    s.note.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    low.addWidget(s.note, 1)
    low.addWidget(ui.label("Made by Oded Terner", "sub"))
    responsive(s)


def responsive(s):
    if not hasattr(s, "meter_panel"):
        return
    compact = s.width() < 1240
    s.video_toolbar.setDirection(
        QHBoxLayout.TopToBottom if compact else QHBoxLayout.LeftToRight
    )
    s.meter_panel.setVisible(s.height() > (645 if compact else 599))


def drop_file(event):
    urls = event.mimeData().urls()
    if len(urls) == 1 and urls[0].isLocalFile():
        p = Path(urls[0].toLocalFile())
        if p.is_file() and p.suffix.lower() in {".mp4", ".mov", ".m4v", ".avi", ".mkv"}:
            return str(p)
