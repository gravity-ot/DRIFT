"""Non-destructive replay and recording editor."""

from PySide6.QtCore import Qt, QTimer, QRect
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QVBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QDoubleSpinBox,
    QComboBox,
    QFileDialog,
    QMessageBox,
    QCheckBox,
    QWidget,
    QProgressBar,
    QSizePolicy,
    QFrame,
)
from PySide6.QtGui import (
    QImage,
    QPixmap,
    QPainter,
    QColor,
    QPen,
    QKeySequence,
    QShortcut,
)
import av, queue, time, threading
from pathlib import Path
import cv2 as cv
import media, vision, broadcast, pacing
from video import clock, put_latest


def button(t, f, kind=""):
    b = QPushButton(t)
    b.clicked.connect(f)
    b.setObjectName(kind)
    import design

    icons = {
        "Browse…": "folder-open",
        "Last replay": "rewind",
        "Refresh": "refresh-cw",
        "Export": "download",
    }
    if t in icons:
        design.decorate(b, icons[t], 16, "d" if kind == "go" else None)
    b.setCursor(Qt.PointingHandCursor)
    return b


def info(t, style="sub"):
    w = QLabel(t)
    w.setTextFormat(Qt.PlainText)
    w.setObjectName(style)
    w.setWordWrap(True)
    return w


def row(v, *items):
    h = QHBoxLayout()
    v.addLayout(h)
    for i in items:
        if i is None:
            h.addStretch()
        else:
            h.addWidget(i)
    return h


def tc(sec):
    ms = max(0, round(sec * 1000))
    return f"{ms//60000:02d}:{ms//1000%60:02d}.{ms%1000:03d}"


class Timeline(QWidget):
    def __init__(self, editor):
        super().__init__()
        self.e = editor
        self.setFixedHeight(62)
        self.drag = None
        self.setCursor(Qt.PointingHandCursor)

    def paintEvent(self, _):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#22272e"))
        f = (self.width() - 14) / max(0.01, self.e.length)
        a = 7 + int(f * self.e.begin.value())
        b = 7 + int(f * self.e.end.value())
        p.fillRect(a, 5, b - a, 51, QColor("#1a5249"))
        p.setPen(QPen(QColor("#a4aab4"), 1))
        for k in range(41):
            x = 7 + round(k * (self.width() - 14) / 40)
            p.drawLine(x, 25, x, 36 if k % 5 else 43)
        p.setPen(QPen(QColor("#69eac3"), 3))
        for x in (a, b):
            p.drawLine(x, 4, x, 56)
            p.drawLine(x - 3, 5, x + 3, 5)
        p.setPen(QPen(QColor("#f8fbff"), 2))
        x = int(f * self.e.pos) + 7
        p.drawLine(x, 0, x, 61)
        p.end()

    def mousePressEvent(self, event):
        if not self.e.path:
            return
        x = event.position().x()
        k = (self.width() - 14) / self.e.length
        self.drag = next(
            (a for a in (self.e.begin, self.e.end) if abs(7 + a.value() * k - x) < 10),
            None,
        )
        self.mouseMoveEvent(event)

    def mouseMoveEvent(self, event):
        if not self.e.path:
            return
        t = self.e.length * max(
            0, min(1, (event.position().x() - 7) / (self.width() - 14))
        )
        if self.drag:
            self.drag.setValue(t)
        else:
            self.e.seek(t)

    def mouseReleaseEvent(self, event):
        self.drag = None


class Playback:
    def __init__(self, path, ts, end, speed, volume, audio, vertical, play, ai="Off"):
        self.frames = queue.Queue(5)
        self.playout = pacing.Playout(True)
        self.rate = 30
        self.sound_start = None
        self.stop = threading.Event()
        self.done = False
        self.problem = ""
        self.audio_error = ""
        self.ai_ms = None
        self.sound = None
        self.thread = broadcast.thread(
            self.read, path, ts, end, speed, volume, audio, vertical, play, ai
        )

    def audio(self, path, ts, end, speed, volume):
        try:
            import sounddevice as sd

            with sd.RawOutputStream(
                samplerate=48000, channels=2, dtype="int16"
            ) as stream:
                if self.stop.is_set():
                    return
                p = self.sound = media.spawn(
                    [
                        "-ss",
                        ts,
                        "-t",
                        end - ts,
                        "-i",
                        path,
                        "-vn",
                        "-af",
                        media.afilter(speed, volume),
                        "-ar",
                        48000,
                        "-ac",
                        2,
                        "-f",
                        "s16le",
                        "pipe:1",
                    ],
                    stdout=media.sp.PIPE,
                    stderr=media.sp.DEVNULL,
                )
                while not self.stop.is_set():
                    b = p.stdout.read(4096)
                    if not b:
                        break
                    stream.write(b)
        except Exception as e:
            if not self.stop.is_set():
                self.audio_error = "Audio preview unavailable • " + str(e)[:120]
        finally:
            if self.sound and self.sound.poll() is None:
                self.sound.kill()
                self.sound.wait()

    def read(self, path, ts, end, speed, volume, audio, vertical, play, ai):
        try:
            with av.open(str(path)) as f:
                v = f.streams.video[0]
                if play:
                    v.thread_type = "AUTO"
                    v.thread_count = 4
                origin = float((v.start_time or 0) * v.time_base)
                step = 1 / float(v.average_rate or 30)
                self.rate = pacing.output_rate(speed / step, 60)
                grid = pacing.Grid(self.rate)
                f.seek(int((origin + max(0, ts - step)) * 1e6), backward=True)
                base = None
                last = None
                for frame in f.decode(v):
                    if self.stop.is_set():
                        return
                    at = (frame.time or 0) - origin
                    if at + step * 0.55 < ts:
                        last = frame
                        continue
                    if play and at >= end:
                        break
                    if base is None:
                        base = at
                        if play and audio and volume:
                            self.sound_start = (path, ts, end, speed, volume)
                    if play and not grid.accepts(
                        (at - base) / speed, 0.45 * step / speed
                    ):
                        continue
                    if play and max(frame.width, frame.height) > 1280:
                        import video

                        img = video.scaled_bgr(
                            frame,
                            video.work_size(
                                frame.width, frame.height, {"worksize": "720p"}
                            ),
                        )
                    else:
                        img = frame.to_ndarray(format="bgr24")
                    if vertical:
                        img = vision.portrait(img)
                    if ai != "Off":
                        t = clock()
                        img = vision.upsample(img, ai)
                        self.ai_ms = (clock() - t) * 1000
                    if not pacing.send(
                        self.frames, ((at - base) / speed, at, img, clock()), self.stop
                    ):
                        return
                    last = None
                    if not play:
                        return
                if last is not None and not play:
                    img = last.to_ndarray(format="bgr24")
                    put_latest(
                        self.frames,
                        (0, ts, vision.portrait(img) if vertical else img, clock()),
                    )
        except Exception as e:
            self.problem = str(e)
        finally:
            self.done = True

    def close(self):
        self.stop.set()


class Editor(QDialog):
    def __init__(self, main):
        super().__init__(main, Qt.Window)
        self.main = main
        self.length = 1.0
        self.path = None
        self.setWindowTitle("DRIFT 4.0   /   Clip editor")
        self.resize(min(1140, main.width()), min(749, main.height()))
        self.job = None
        self.pos = 0.0
        self.playing = False
        self.reader = None
        self.lock = False
        self.audio = False
        self.framesec = 1 / 30
        v = QVBoxLayout(self)
        v.setContentsMargins(18, 16, 18, 14)
        v.setSpacing(12)
        self.files = QComboBox()
        self.files.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.files.activated.connect(self.select)
        head = row(
            v,
            info("Clip editor", "title"),
            self.files,
            button("Browse…", self.browse),
            button("Last replay", self.open_replay),
            button("Refresh", self.refresh),
        )
        head.setStretch(1, 1)
        h = QHBoxLayout()
        v.addLayout(h, 1)
        left = QVBoxLayout()
        h.addLayout(left, 1)
        self.preview = QLabel("Open a clip or save a replay to edit.")
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.preview.setMinimumSize(260, 177)
        self.preview.setStyleSheet(
            "background:#091116;color:#aabac4;border-radius:10px"
        )
        left.addWidget(self.preview, 1)
        self.time = info("00:00.000", "good")
        self.total = info("")
        self.go = button("Play", self.toggle, "go")
        row(
            left,
            self.go,
            button("−1 frame", lambda: self.seek(self.pos - self.framesec)),
            button("+1 frame", lambda: self.seek(self.pos + self.framesec)),
            None,
            self.time,
            self.total,
        )
        self.timeline = Timeline(self)
        left.addWidget(self.timeline)
        self.begin = QDoubleSpinBox()
        self.end = QDoubleSpinBox()
        for w in (self.begin, self.end):
            w.setDecimals(3)
            w.setSingleStep(0.1)
            w.setSuffix(" s")
            w.valueChanged.connect(self.change_trim)
        self.end.setValue(1)
        row(
            left,
            button("Set in", lambda: self.begin.setValue(self.pos)),
            self.begin,
            None,
            button("Set out", lambda: self.end.setValue(self.pos + self.framesec)),
            self.end,
            button("Reset trim", self.reset),
        )
        panel = QFrame()
        panel.setObjectName("box")
        panel.setFixedWidth(296)
        h.addWidget(panel)
        side = QVBoxLayout(panel)
        side.setSpacing(8)
        side.setContentsMargins(15, 14, 15, 14)
        self.description = info("No clip selected")
        side.addWidget(self.description)
        side.addWidget(info("PLAYBACK  /  EXPORT", "cap"))
        self.speed = QDoubleSpinBox()
        self.speed.setRange(0.25, 4)
        self.speed.setValue(1.0)
        self.speed.setSingleStep(0.25)
        self.speed.setSuffix(" ×")
        row(side, info("Speed"), None, self.speed)
        self.vol = QSlider(Qt.Horizontal)
        self.vol.setRange(0, 200)
        self.vol.setValue(100)
        self.level = info("100%", "val")
        row(side, info("Volume"), None, self.level)
        side.addWidget(self.vol)
        self.vertical = QCheckBox("Centre crop to 9:16")
        side.addWidget(self.vertical)
        self.ai = QComboBox()
        self.ai.addItems(["Off", "Restore", "Fast", "Detail"])
        side.addWidget(info("EDITOR AI  /  DETAIL", "cap"))
        side.addWidget(self.ai)
        side.addWidget(
            info(
                "Restore keeps the source size. Fast and Detail double up to 1080p. Larger sources use Restore."
            )
        )
        self.test = button("Preview AI on this frame", self.sample)
        side.addWidget(self.test)
        self.aimsg = info("Disabled • 0 ms/frame")
        side.addWidget(self.aimsg)
        self.duration = info("")
        side.addWidget(self.duration)
        side.addStretch()
        self.details = info(
            "Editor changes add 0 ms to the live buffer. Export shares PC resources."
        )
        side.addWidget(self.details)
        self.progress = QProgressBar()
        self.progress.setMaximum(100)
        side.addWidget(self.progress)
        self.save = button("Export new MP4", self.export, "go")
        side.addWidget(self.save)
        self.status = info("Drag the mint ends to trim. Use Space to play or pause.")
        v.addWidget(self.status)
        self.speed.valueChanged.connect(self.changed)
        self.vol.valueChanged.connect(self.changed)
        self.vertical.toggled.connect(self.changed)
        self.ai.currentIndexChanged.connect(self.changed)
        self.key = QShortcut(QKeySequence("Space"), self, activated=self.toggle)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.start(3)
        self.request = QTimer(self)
        self.request.setSingleShot(True)
        self.request.timeout.connect(lambda: self.read(False))
        self.refresh()
        self.vol.setEnabled(False)
        self.changed()

    def refresh(self):
        self.files.clear()
        self.files.addItem("Choose a saved clip or replay…", "")
        if self.main.folder.is_dir():
            try:
                busy = {
                    writer.path for writer in (self.main.rec, self.main.dual) if writer
                }
                files = sorted(
                    (
                        x
                        for x in self.main.folder.glob("**/*.mp4")
                        if ".part." not in x.name and x not in busy
                    ),
                    key=lambda p: p.stat().st_mtime,
                    reverse=True,
                )
                for f in files[:300]:
                    self.files.addItem(f.name, str(f))
            except Exception:
                pass
        if self.path:
            self.files.setCurrentIndex(max(0, self.files.findData(str(self.path))))

    def open_replay(self):
        if self.main.replay.duration() > 0.2:
            self.main.save_highlight(True)
        elif self.main.last_clip and self.main.last_clip.exists():
            self.load(self.main.last_clip)
        else:
            self.status.setText(
                "No replay buffered yet. Choose an earlier replay from the list."
            )

    def select(self, i):
        if self.files.itemData(i):
            self.load(self.files.itemData(i))

    def browse(self):
        path = QFileDialog.getOpenFileName(
            self,
            "Open recording",
            str(self.main.folder),
            "Clips (*.mp4 *.avi *.mov *.mkv *.m4v)",
        )[0]
        if path:
            self.load(Path(path))

    def load(self, path):
        if self.job:
            return
        self.pause()
        try:
            length, w, h, fps, self.audio = media.inspect_clip(path)
        except Exception as e:
            self.status.setText(str(e))
            return
        self.path = Path(path)
        self.length = length
        self.framesec = 1 / fps
        i = self.files.findData(str(path))
        if i < 0:
            self.files.addItem(self.path.name, str(path))
            i = self.files.count() - 1
        self.files.setCurrentIndex(i)
        self.description.setText(
            f"{w} × {h}    /    {fps:.2f} fps    /    "
            + ("Audio" if self.audio else "Silent")
        )
        self.vol.setEnabled(self.audio)
        self.total.setText("/ " + tc(length))
        self.reset()
        self.status.setText("Source stays unchanged. Export creates a new MP4.")

    def reset(self):
        if not self.path:
            return
        self.lock = True
        for w in (self.begin, self.end):
            w.setRange(0, self.length)
        self.begin.setValue(0)
        self.end.setValue(self.length)
        self.lock = False
        self.seek(0)
        self.changed()

    def change_trim(self, *_):
        if self.lock or not self.path:
            return
        self.lock = True
        step = min(self.length, max(0.04, self.framesec))
        if self.sender() == self.begin:
            self.begin.setValue(min(self.begin.value(), self.end.value() - step))
            self.seek(self.begin.value())
        else:
            self.end.setValue(max(self.end.value(), self.begin.value() + step))
            self.seek(self.end.value() - self.framesec)
        self.lock = False
        self.duration.setText(
            "Final duration   "
            + tc((self.end.value() - self.begin.value()) / self.speed.value())
        )

    def changed(self, *_):
        if self.lock:
            return
        self.level.setText(f"{self.vol.value()}%" if self.audio else "No audio")
        self.duration.setText(
            "Final duration   "
            + tc((self.end.value() - self.begin.value()) / self.speed.value())
        )
        self.test.setEnabled(self.path is not None and self.ai.currentIndex() > 0)
        self.aimsg.setText(
            "0 ms live • measure on a frame"
            if self.ai.currentIndex() > 0
            else "Disabled • 0 ms/frame"
        )
        if self.path:
            playing = self.playing
            self.pause()
            self.read(playing)

    def seek(self, t):
        if not self.path:
            return
        self.pause()
        self.pos = max(0, min(t, max(0, self.length - self.framesec)))
        self.timeline.update()
        self.time.setText(tc(self.pos))
        self.request.start(55)

    def pause(self):
        if self.reader:
            self.reader.close()
            self.reader = None
        self.request.stop()
        self.go.setText("Play")
        self.playing = False

    def toggle(self):
        if self.playing:
            self.pause()
        else:
            if (
                self.pos < self.begin.value()
                or self.pos >= self.end.value() - self.framesec * 1.1
            ):
                self.pos = self.begin.value()
            self.read(True)

    def sample(self):
        self.pause()
        self.aimsg.setText("Measuring this frame…")
        self.read(False, self.ai.currentText())

    def read(self, play, ai="Off"):
        if not self.path:
            return
        self.pause()
        self.playing = play
        self.reader = Playback(
            self.path,
            self.pos,
            self.end.value(),
            self.speed.value(),
            self.vol.value(),
            self.audio,
            self.vertical.isChecked(),
            play,
            ai,
        )
        if play:
            self.go.setText("Pause")

    def tick(self):
        r = self.reader
        if r:
            try:
                _, t, img = r.playout.get(r.frames, clock(), r.done, r.rate, False)
                if r.sound_start:
                    broadcast.thread(r.audio, *r.sound_start)
                    r.sound_start = None
                self.pos = t
                self.timeline.update()
                self.time.setText(tc(t))
                h, w = img.shape[:2]
                image = QImage(
                    img.data, w, h, img.strides[0], QImage.Format_BGR888
                ).copy()
                self.preview.setPixmap(
                    QPixmap.fromImage(image).scaled(
                        self.preview.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation
                    )
                )
                if r.ai_ms:
                    self.aimsg.setText(f"{r.ai_ms:.1f} ms for this frame  /  {w} × {h}")
            except queue.Empty:
                pass
            if r.audio_error:
                self.status.setText(r.audio_error)
            if r.done and r.frames.empty() and r.playout.held is None:
                if r.problem:
                    self.status.setText(r.problem)
                    self.aimsg.setText("Preview unavailable")
                self.pause()
        j = self.job
        if j:
            self.progress.setValue(round(j.percent))
            if j.ai_ms:
                self.aimsg.setText(f"AI average  {j.ai_ms:.1f} ms/frame")
            if j.done:
                self.status.setText(
                    j.error or f"Saved {j.result}  •  {j.seconds:.1f} seconds"
                )
                self.job = None
                self.save.setText("Export new MP4")
                self.refresh()
                if self.path:
                    self.files.setCurrentIndex(
                        max(0, self.files.findData(str(self.path)))
                    )

    def export(self):
        if self.job:
            self.job.cancel = True
            self.save.setText("Stopping…")
            return
        if not self.path:
            self.status.setText("Open a clip first.")
            return
        self.pause()
        name = media.new_path(self.path.parent, self.path.stem + "-edit", False)
        dst = QFileDialog.getSaveFileName(
            self, "Save new video", str(name), "Video (*.mp4)"
        )[0]
        if not dst:
            return
        dst = Path(dst).with_suffix(".mp4")
        if dst.exists():
            self.status.setText("Choose a new filename. Nothing was overwritten.")
            return
        m = self.main
        self.job = media.Cut().run(
            media.export,
            self.path,
            dst,
            self.begin.value(),
            self.end.value(),
            self.speed.value(),
            self.vol.value(),
            self.ai.currentText(),
            self.vertical.isChecked(),
            m.value("codec"),
            m.value("backend"),
            1000 * m.value("rate"),
        )
        self.save.setText("Cancel export")
        self.status.setText("Exporting current selection…")

    def reject(self):
        self.close()

    def closeEvent(self, e):
        if self.job:
            self.status.setText("Finish or cancel the export before closing.")
            e.ignore()
            return
        self.pause()
        e.accept()
