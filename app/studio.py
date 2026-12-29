"""DRIFT Studio tools. Only the user can open microphones, cameras or network connections."""

import json, queue, shutil, sys, time
from pathlib import Path
from urllib.parse import urlsplit
import numpy as np
import cv2 as cv
from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QShortcut, QKeySequence, QPixmap, QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QVBoxLayout,
    QDialogButtonBox,
    QFormLayout,
    QKeySequenceEdit,
    QLineEdit,
    QLabel,
    QMessageBox,
    QProgressBar,
)
import media, remote, broadcast as bc
from video import clock

FX = [
    "ahead",
    "exposure",
    "white",
    "deblock",
    "props",
    "blur",
    "vertical",
    "liveai",
    "clarity",
    "aimode",
]
FXLABELS = {
    "exposure": ("Auto exposure", "Exposure"),
    "white": ("Auto white balance", "White balance"),
    "deblock": ("Reduce block artifacts", "Deblock"),
    "props": ("Auto crop dark props", "Prop crop"),
    "vertical": ("Motion crop 9:16", "Vertical"),
    "liveai": ("Live AI", "AI enhancement"),
}
TRACK = [
    "Future tracking",
    "Motion tracking",
    "Stabilize + zoom",
    "Lens",
    "Noise reduction",
    "Sharpening",
    "Colour grade",
    "3D LUT",
    "Exposure",
    "White balance",
    "Deblock",
    "Prop crop",
    "Motion blur",
    "Vertical",
    "AI enhancement",
    "Watermark",
    "Transition",
    "Preview setup",
]


class Studio:
    def build3(self, ui, a):
        self.ui = ui
        self.dual = self.remote = self.bcam = self.encoder = self.cutjob = (
            self.last_clip
        ) = self.editor = None
        self.mic = media.Mic()
        self.scanjob = None
        self.recent = 0
        self.aside = False
        self.intro_end = 0
        self.intro_frame = None
        self.previous = None
        self.blend = 0
        self.transition_from = None
        self.program_key = ""
        self.uicost = {}
        self.last_b = 0
        self.overload = 0
        self.last_tune = 0
        self.finishing = []
        self.bench = None
        self.detach_view = ui.Screen(True)
        self.detach_view.setCursor(Qt.ArrowCursor)
        self.detach_view.resize(800, 450)
        self.speed = ui.combo(["1×", "0.75×", "0.5×", "0.25×"])
        self.saver = ui.btn("Save 30 s", lambda: self.save_highlight(False))
        self.saver.setEnabled(False)
        self.mode = ui.combo(
            [
                "Studio mode…",
                "Performance",
                "Cinematic",
                "Broadcast",
                "Smooth TV",
                "Direct",
                "Strong",
            ]
        )
        self.mode.activated.connect(self.mode_changed)
        self.mode.setMinimumContentsLength(12)
        v = self.tab("Enhance")
        self.cap(v, "PROCESSING SIZE")
        self.listbox(v, "worksize", ["Auto", "720p", "1080p", "540p", "Native"])
        self.text(
            v,
            "Auto works at the TV link size or up to 1080p locally. Native keeps 4K and requires more processing.",
        )
        self.cap(v, "FRAME PACING")
        self.listbox(v, "cliprate", ["30 fps clip limit", "60 fps clip limit"])
        self.text(
            v,
            "Applies on the next Open clip. Uses an even fraction of the file rate when possible. Lower rates stay native.",
        )
        self.box(v, "paced", "Pace live video at 30 fps", True)
        self.text(
            v,
            "Holds about two live frames (~67 ms) to absorb bursts. Turn off for minimum delay or higher frame rates.",
        )
        self.prep_job = None
        self.prepare_btn = ui.btn("Prepare smooth copy", self.prepare_clip)
        v.addWidget(self.prepare_btn)
        self.prep_note = self.text(
            v,
            "For hard-to-decode files. Saves a separate MP4 up to 720p / 30 fps in your recordings and opens it when idle.",
        )
        self.cap(v, "SUPER RESOLUTION")
        self.box(v, "liveai", "Live AI", False)
        self.listbox(v, "aimode", ["Auto", "Restore", "Fast", "Detail"])
        self.slider(v, "clarity", "Detail strength", 55)
        self.ainote = self.text(v, "")
        v.addWidget(ui.btn("Inspect AI detail", self.inspect_detail))
        self.text(
            v,
            "Auto restores detail at the output size. Fast and Detail upscale 2× up to 1080p input. Larger sources use Restore. Detail can be slow.",
        )
        self.cap(v, "STABILIZATION")
        self.slider(v, "ahead", "Look-ahead", 0, 0, 500)
        self.text(
            v,
            "Uses future frames for smoother motion. Requires smoothing and zoom. Actual buffer appears in Delays.",
        )
        self.slider(v, "blur", "Motion blur", 0)
        for k in ("props", "deblock", "exposure", "white", "vertical"):
            self.box(v, k, FXLABELS[k][0], False)
        self.text(
            v,
            "Prop crop trims dark corners and can miss props or crop shadows. Check the framing in Compare.",
        )
        self.cap(v, "SUSTAINED PERFORMANCE")
        self.box(v, "tune", "Auto optimize for 30 fps", False)
        self.tunenote = self.text(
            v,
            "If processing exceeds 33 ms repeatedly, disable the most expensive optional filter first. Buffer time is excluded.",
        )
        v.addStretch()
        v = self.tab("Recording")
        self.cap(v, "FLIGHT RECORDING")
        self.box(v, "autorec", "Auto record on first live video", False)
        self.box(v, "dual", "Also save original picture", False)
        self.box(v, "dated", "Use folders by date", True)
        self.text(
            v,
            "Recording follows the drone through replays and camera changes. The second file saves the input without DRIFT effects.",
        )
        self.cap(v, "ENCODING")
        self.listbox(v, "codec", ["H.264", "H.265"])
        self.listbox(v, "backend", ["Auto", "CPU", "NVENC", "QSV", "AMF"])
        self.listbox(v, "fps", ["30 fps", "60 fps", "25 fps", "50 fps", "24 fps"])
        self.slider(v, "rate", "Bitrate per file", 24, 2, 120)
        self.encinfo = self.text(
            v,
            "Auto checks hardware first and falls back to CPU. Changes apply to the next recording.",
        )
        self.disk = self.text(v, "Checking storage…")
        ui.row(
            v, ui.btn("Save to…", self.choose_dir), ui.btn("Open folder", self.clips)
        )
        self.cap(v, "MICROPHONE")
        self.miclist = ui.combo()
        self.miclist.addItem("Default microphone", None)
        v.addWidget(self.miclist)
        self.micbtn = ui.btn("Enable mic", self.mic_on, toggle=True)
        ui.row(v, self.micbtn, ui.btn("Find devices", self.scan))
        self.slider(v, "gain", "Mic level", 100, 0, 200)
        self.vu = QProgressBar()
        self.vu.setRange(0, 100)
        self.vu.setMaximumHeight(9)
        self.vu.setTextVisible(False)
        v.addWidget(self.vu)
        self.micinfo = self.text(
            v,
            "Off. Enable before recording or streaming. Replays can use the active microphone.",
        )
        v.addStretch()
        v = self.tab("Broadcast")
        self.cap(v, "CAMERA B   /   WEBCAM")
        self.camlist = ui.combo()
        self.camlist.setPlaceholderText("Find devices first")
        v.addWidget(self.camlist)
        self.bcbtn = ui.btn("Start camera", self.camera_b, toggle=True)
        ui.row(v, self.bcbtn, ui.btn("Find devices", self.scan))
        self.camstatus = self.text(
            v, "Switch the spectator outputs. Drone capture continues."
        )
        self.cap(v, "ON AIR")
        self.listbox(
            v, "transition", ["Cut", "Fade 250 ms", "Fade 500 ms", "Fade 1000 ms"]
        )
        self.btake = ui.btn("Camera B", lambda: self.take(True))
        self.btake.setEnabled(False)
        ui.row(
            v,
            ui.btn("Drone", lambda: self.take(False)),
            self.btake,
            ui.btn("Intro", self.intro),
        )
        self.text(
            v,
            "Intro plays your Output logo or name for 3 seconds and returns to the selected source.",
        )
        self.cap(v, "LIVE STREAM")
        self.streambtn = ui.btn("Set up live stream…", self.stream, toggle=True)
        v.addWidget(self.streambtn)
        self.streaminfo = self.text(
            v,
            "YouTube, Twitch or custom RTMP(S). Uses Output resolution, H.264 and 30 fps.",
        )
        self.cap(v, "PHONE REMOTE")
        self.rembtn = ui.btn("Start remote", self.remote_on, toggle=True)
        ui.row(v, self.rembtn, ui.btn("QR code", self.remote_qr))
        self.remoteurl = QLineEdit()
        self.remoteurl.setReadOnly(True)
        v.addWidget(self.remoteurl)
        self.text(
            v,
            "Uses the adapter under Output. Only use on a trusted private network. Anyone with the link can control playback and recording. Stop to revoke.",
        )
        v.addStretch()
        v = self.tab("Delay meter")
        self.cap(v, "FRAME RATES")
        self.ratepanel = self.text(v, "Waiting for frames")
        self.cap(v, "LIVE PATH   /   MILLISECONDS")
        self.delaytotal = ui.label("Waiting for frames", "good", True)
        v.addWidget(self.delaytotal)
        self.text(
            v,
            "Rolling processing costs per frame. Shared controls use one pass. Radio, USB decode, TV and internet delays are outside this measurement.",
        )
        self.testbtn = ui.btn("Estimate filter costs", self.test_filters)
        ui.row(v, self.testbtn, ui.btn("Copy stats", self.diagnostics))
        self.timing = {}
        for k in ["Look-ahead buffer", "Presentation wait"] + TRACK:
            x = ui.label("—", "val")
            self.timing[k] = x
            ui.row(v, ui.label(k), None, x)
        self.text(
            v,
            "Stabilize includes roll, follow and dynamic zoom. Colour grade includes look, contrast and saturation. Inactive stages add 0 ms.",
        )
        self.cap(v, "PARALLEL WORK   /   MS")
        self.asyncnote = self.text(v, "")
        self.text(
            v,
            "These run separately. No fixed live buffer for recording, saving replays, microphone, streaming, remote control or editing. Heavy workloads can reduce fps.",
        )
        self.text(
            v,
            "Cuts add 0 ms of buffering. Fades blend in place for the selected duration. Replay shows past frames, then jumps back to live.",
        )
        v.addStretch()
        self.tabs.tabBar().hide()
        for i in [0, 3, 4, 5, 1, 6, 2]:
            self.page.addItem(self.tabs.tabText(i), i)
        self.page.currentIndexChanged.connect(
            lambda i: self.tabs.setCurrentIndex(self.page.itemData(i))
        )
        self.page.setCurrentIndex(0)

    def setup_keys(self):
        self.actions = [
            "Fullscreen",
            "Leave fullscreen",
            "Record",
            "Replay",
            "Recenter",
            "Save 30 s",
            "Open editor",
            "Standby",
            "Drone",
            "Camera B",
            "Intro",
        ]
        for key, fn in [
            ("Ctrl+S", self.saver.click),
            ("Ctrl+E", self.open_editor),
            ("Ctrl+B", self.hold.click),
            ("Ctrl+1", lambda: self.take(False)),
            ("Ctrl+2", self.btake.click),
            ("Ctrl+I", self.intro),
        ]:
            self.shortcuts.append(QShortcut(QKeySequence(key), self, activated=fn))
        self.defaults = [s.key().toString() for s in self.shortcuts]
        for s, key in zip(self.shortcuts, self.read("hotkeys", self.defaults)):
            s.setKey(QKeySequence(key))

    def hotkeys(self):
        d = QDialog(self)
        d.setWindowTitle("DRIFT  /  Keyboard shortcuts")
        v = QFormLayout(d)
        inputs = []
        for name, s in zip(self.actions, self.shortcuts):
            x = QKeySequenceEdit(s.key())
            x.setMaximumSequenceLength(1)
            x.setClearButtonEnabled(True)
            v.addRow(name, x)
            inputs.append(x)
        v.addRow(
            self.ui.btn(
                "Restore defaults",
                lambda: [
                    x.setKeySequence(QKeySequence(k))
                    for x, k in zip(inputs, self.defaults)
                ],
            )
        )
        b = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        b.accepted.connect(d.accept)
        b.rejected.connect(d.reject)
        v.addRow(b)
        if not d.exec():
            return
        keys = [x.keySequence().toString() for x in inputs]
        used = [k for k in keys if k]
        if len(set(used)) != len(used):
            self.message("Duplicate shortcut. No keys changed.")
            return
        for s, k in zip(self.shortcuts, keys):
            s.setKey(QKeySequence(k))
        self.cfg.setValue("hotkeys", json.dumps(keys))

    def theme(self):
        key = self.value("theme")
        if getattr(self, "skin", None) == key:
            return
        self.skin = key
        self.ui.design.theme(self, key == "Light")

    def mode_changed(self, i):
        if not i:
            return
        self.apply_preset(
            [
                "",
                "Freestyle",
                "Cinematic",
                "Live events",
                "Balanced",
                "Balanced",
                "Balanced",
            ][i]
        )
        opts = dict(
            ahead=[0, 0, 280, 150, 150, 0, 240][i],
            paced=i in (2, 3, 4, 6),
            white=i == 3,
            exposure=i in (2, 3),
            deblock=False,
            noise=0,
            blur=0,
            props=False,
            vertical=False,
            liveai=False,
            aimode="Auto",
            worksize="720p" if i in (1, 4, 6) else "Auto",
            lens="Off",
            gpu=False,
            clarity=55,
        )
        if i == 4:
            opts.update(
                smooth=90, zoom=23, level=0, dynamic=False, sharp=0, adaptive=True
            )
        if i == 6:
            opts.update(
                smooth=100, zoom=32, level=0, dynamic=False, adaptive=True, sharp=0
            )
        if i == 5:
            opts.update(smooth=0, zoom=0, level=0, sharp=0)
        if i == 1:
            opts.update(sharp=0)
        self.loading = True
        try:
            for k, val in opts.items():
                self.assign(k, val)
            self.profile.setCurrentIndex(0)
        finally:
            self.loading = False
        self.sync()
        self.message(
            self.mode.currentText()
            + " applied • choose Enhance for size and AI controls."
        )

    def prepare_clip(self):
        if self.prep_job:
            self.prep_job.cancel = True
            return
        if self.pipe or self.retry:
            self.message("Stop the feed first, then choose the original clip.")
            self.prep_note.setText(
                "Stop the feed first. This prepares a file for playback."
            )
            return
        path = QFileDialog.getOpenFileName(
            self, "Choose original clip", "", "Clips (*.mp4 *.mov *.mkv *.avi *.m4v)"
        )[0]
        if not path:
            return
        self.prepare_btn.setText("Cancel preparation")
        self.prep_note.setText("Decoding clip…")
        self.prep_job = media.Cut().run(
            media.prepare_copy, path, self.folder, self.value("dated")
        )

    def inspect_detail(self):
        p = self.pipe
        proof = p.proof if p else None
        if not proof or not p.ai_info:
            self.message(
                "Enable Live AI on the current source and wait for a processed frame."
            )
            return
        before, after = proof
        d = QDialog(self)
        d.setWindowTitle("DRIFT  /  AI detail")
        v = QVBoxLayout(d)
        self.ui.row(
            v,
            self.ui.label("INPUT", "cap"),
            None,
            self.ui.label(p.ai_info + "   /   ENHANCED", "cap"),
        )
        pictures = []
        for a in (before, after):
            h, w = a.shape[:2]
            scale = 2 if a is after and after.shape[1] > before.shape[1] else 1
            part = a[
                max(0, h // 2 - 72 * scale) : h // 2 + 72 * scale,
                max(0, w // 2 - 100 * scale) : w // 2 + 100 * scale,
            ]
            pictures.append(
                cv.resize(
                    part,
                    (400, 288),
                    interpolation=(
                        cv.INTER_CUBIC if part.shape[1] < 400 else cv.INTER_LINEAR
                    ),
                )
            )
        lab = QLabel()
        lab.setPixmap(QPixmap.fromImage(self.ui.qimage(np.hstack(pictures))))
        v.addWidget(lab)
        self.text(
            v,
            "Same frame and centre crop. The input is resized for comparison. Only the right side includes neural enhancement.",
        )
        v.addWidget(self.ui.btn("Close", d.accept))
        self.proofdialog = d
        d.show()

    def update_rates(self, p, elapsed, fps, rate):
        hub = self.lan.avc if self.lan else None
        nums = (
            self.preview.painted,
            self.tv.painted,
            hub.actual if hub else 0,
            hub.frames if hub else 0,
            self.lan.seq if hub else 0,
        )
        delta = [max(0, (a - b) / elapsed) for a, b in zip(nums, self.dropbase or nums)]
        self.outputrate = rate
        self.pace_hint = ""
        settled = self.dropbase is not None
        self.dropbase = nums
        self.tvinfo.setText(
            "H.264 with JPEG fallback • waiting for a viewer"
            if hub
            else "H.264 with automatic JPEG fallback."
        )
        lines = []
        if p:
            surface = self.tv if self.tv.isVisible() else self.preview
            if settled and surface.isVisible():
                self.outputrate = delta[int(self.tv.isVisible())]
            if p.local and p.target_rate:
                self.pace_hint = f"Target {p.target_rate:.2f} fps"
                if (
                    settled
                    and self.outputrate < p.target_rate * 0.86
                    and not self.hold.isChecked()
                    and not self.replay.playing
                ):
                    self.pace_hint = "Below target • try 540p in Enhance"
            elif self.value("paced"):
                self.pace_hint = "Paced • 30 fps"
            lines += [
                p.inshape + " → " + p.working + " working",
                f"{fps:.1f} in  /  {rate:.1f} scheduled",
            ]
            if p.local:
                lines.append(f"File target   {p.target_rate:.2f} fps")
            lines.append(f"Presentation wait   {p.player.queue_ms:.1f} ms")
            lines.append(f"Late slots   {p.player.stalls} this session")
            if surface.gaps:
                recent = np.array(surface.gaps)
                lines.append(
                    ("Fullscreen" if surface is self.tv else "Preview")
                    + " gaps · last "
                    + str(len(recent))
                )
                lines.append(
                    f"Median {np.median(recent):.1f} · worst {max(recent):.1f} ms"
                )
            lines.append(p.motion_status)
            if p.source == "cast" and p.client:
                lines.append(
                    f"Bridge drops {p.client.drops}  /  decode errors {p.client.errors}"
                )
            if p.decode_info:
                lines += [
                    p.decode_info
                    + ("  •  %.1f fps file" % p.source_rate if p.source_rate else "")
                ]
            lines.append(f"Convert + scale   {p.convert_ms+p.resize_ms:.1f} ms")
            if settled:
                lines += [
                    f"Preview   {delta[0]:.1f} fps  /  {self.preview.draw_ms:.1f} ms"
                ]
                if self.tv.isVisible():
                    lines += [
                        f"Fullscreen   {delta[1]:.1f} fps  /  {self.tv.draw_ms:.1f} ms"
                    ]
        if hub:
            text = []
            if hub.clients:
                text.append(
                    f"H.264   {delta[2]:.1f} fresh fps  /  {delta[3]:.1f} encoded"
                )
            if clock() < self.lan.jpeg_until:
                text.append(f"JPEG   {delta[4]:.1f} fps")
            if hub.clients:
                text.append(f"TV sender wait   {hub.queue_ms:.1f} ms")
            if hub.fault:
                text.append(hub.fault)
            if text:
                self.tvinfo.setText("\n".join(text))
                lines += text
        self.rates = "\n".join(lines) or "Waiting for frames"
        self.ratepanel.setText(self.rates)
        self.ainote.setText(
            (
                p.ai_info + "   •   " + self.shape
                if p and p.ai_info
                else (p.warning if p and p.warning else "AI off")
            )
        )

    def popout(self):
        self.detach_view.im = self.tv.im
        self.detach_view.show()
        self.detach_view.raise_()

    def open_editor(self, *_, path=None):
        from editor import Editor

        if not self.editor:
            self.editor = Editor(self)
        else:
            self.editor.refresh()
        if path:
            self.editor.load(path)
        self.editor.show()
        self.editor.raise_()
        self.editor.activateWindow()

    def scan(self):
        if self.scanjob:
            return

        def devices(job):
            try:
                cameras = media.cameras()
            except Exception:
                cameras = []
            try:
                microphones = media.microphones()
            except Exception:
                microphones = []
            return cameras, microphones

        self.camstatus.setText("Finding devices…")
        self.message("Finding cameras and microphones…")
        self.scanjob = media.Cut().run(devices)

    def mic_on(self, on):
        if on:
            try:
                self.mic.start(self.miclist.currentData())
            except Exception as e:
                self.micbtn.setChecked(False)
                self.micinfo.setText("Cannot open microphone • " + str(e))
                return
        else:
            self.mic.close()
        self.miclist.setEnabled(not on)
        self.micbtn.setText("Stop mic" if on else "Enable mic")
        self.micinfo.setText(
            f"On • device latency {self.mic.delay:.1f} ms" if on else "Microphone off"
        )

    def camera_b(self, on):
        if on:
            if self.camlist.currentIndex() < 0:
                self.bcbtn.setChecked(False)
                self.scan()
                return
            self.bcam = media.InputCamera(self.camlist.currentText())
            self.camstatus.setText("Opening camera…")
        else:
            if self.bcam:
                self.bcam.close()
            self.bcam = None
            self.aside = False
            self.btake.setEnabled(False)
            self.camstatus.setText("Camera off")
        self.bcbtn.setChecked(on)
        self.bcbtn.setText("Stop camera" if on else "Start camera")
        self.camlist.setEnabled(not on)

    def take(self, aside):
        if aside and not (self.bcam and self.bcam.frame is not None):
            return
        self.aside = aside
        self.intro_end = 0
        self.last_b = 0
        self.hold.setChecked(False)
        self.replay.playing = None

    def intro(self):
        self.hold.setChecked(False)
        self.replay.playing = None
        self.intro_end = clock() + 3
        self.recent = 0
        self.intro_frame = bc.slate(self.name(), self.logo, intro=True)

    def alternate(self, t):
        if t < self.intro_end:
            if t - self.recent >= 1 / 30:
                self.recent = t
                self.source.setText("INTRO")
                self.state.setText("Returning automatically")
                scale = 1 + 0.045 * (3 - self.intro_end + t) / 3
                im = cv.warpAffine(
                    self.intro_frame,
                    cv.getRotationMatrix2D((640, 360), 0, scale),
                    (1280, 720),
                )
                self.deliver(im)
            return True
        if self.aside and self.bcam and self.bcam.frame is not None:
            if self.bcam.last != self.last_b:
                self.last_b = self.bcam.last
                self.source.setText("CAMERA B")
                self.state.setText("ON AIR")
                self.deliver(self.bcam.frame)
            return True
        return False

    def blend_image(self, im):
        key = self.source.text()
        t = clock()
        if self.program_key != key:
            self.program_key = key
            self.transition_from = self.previous
            self.blend = t
        fade = self.value("transition")
        if fade != "Cut" and self.transition_from is not None:
            k = (t - self.blend) * 1000 / int(fade.split()[1])
            if k < 1:
                h, w = im.shape[:2]
                im = cv.addWeighted(bc.fit(self.transition_from, w, h), 1 - k, im, k, 0)
                self.uicost["Transition"] = (clock() - t) * 1000
            else:
                self.transition_from = None
        if self.transition_from is None or fade == "Cut":
            self.uicost.pop("Transition", None)
        self.previous = im
        return im

    def stream(self, on):
        self.streambtn.setChecked(False)
        if not on:
            if self.encoder:
                e = self.encoder
                self.encoder = None
                self.finish_async(e, "Stream stopped")
            self.quality.setEnabled(not (self.cam or self.lan))
            self.sync()
            self.streambtn.setText("Set up live stream…")
            self.streaminfo.setText("Streaming off")
            return
        d = QDialog(self)
        d.setWindowTitle("DRIFT  /  Live stream")
        d.setMinimumWidth(420)
        v = QVBoxLayout(d)
        v.addWidget(self.ui.label("BROADCAST DESTINATION", "cap"))
        which = self.ui.combo(["YouTube", "Twitch", "Custom RTMP(S)"])
        v.addWidget(which)
        server = QLineEdit()
        key = QLineEdit()
        key.setEchoMode(QLineEdit.Password)
        key.setPlaceholderText("Stream key • never saved")
        server.setPlaceholderText("rtmps://server/application")

        def platform(i):
            server.setText(
                ["rtmps://a.rtmps.youtube.com/live2", "rtmp://live.twitch.tv/app", ""][
                    i
                ]
            )

        platform(0)
        which.currentIndexChanged.connect(platform)
        v.addWidget(server)
        v.addWidget(key)
        self.text(
            v,
            "Confirm only when ready to send the programme and active mic to this server. RTMP is unencrypted. Local process tools can see the URL while streaming.",
        )
        buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
        buttons.addButton("Start sending", QDialogButtonBox.AcceptRole)
        buttons.accepted.connect(d.accept)
        buttons.rejected.connect(d.reject)
        v.addWidget(buttons)
        if not d.exec():
            key.clear()
            server.clear()
            return
        url = server.text().strip().rstrip("/")
        secret = key.text().strip().lstrip("/")
        key.clear()
        server.clear()
        try:
            target = urlsplit(url)
            if not (
                target.scheme in ("rtmp", "rtmps")
                and target.hostname
                and target.path
                and secret
            ) or any(c.isspace() for c in url + secret):
                raise ValueError()
        except ValueError:
            self.message("Set a valid RTMP(S) server and key.")
            return
        full = self.quality.currentIndex() == 1
        size = (1920, 1080) if full else (1280, 720)
        if self.value("vertical"):
            size = size[::-1]
        self.encoder = media.Encode(
            None,
            "H.264",
            self.value("backend"),
            6000 if full else 4500,
            30,
            self.active_mic(),
            url + "/" + secret,
            size,
        )
        self.quality.setEnabled(False)
        self.sync()
        self.streambtn.setChecked(True)
        self.streambtn.setText("Stop stream")
        self.streaminfo.setText("Starting sender…")
        self.laststand = 0

    def remote_on(self, on):
        if on:
            try:
                self.remote = remote.Remote(self.nic.currentText())
            except Exception:
                self.rembtn.setChecked(False)
                self.message("Choose a private adapter in Output.")
                return
            self.remoteurl.setText(self.remote.url)
        elif self.remote:
            self.remote.close()
            self.remote = None
            self.remoteurl.clear()
        self.rembtn.setText("Stop remote" if on else "Start remote")

    def remote_qr(self):
        if not self.remote:
            self.message("Start the remote first.")
            return
        code = cv.QRCodeEncoder_create().encode(self.remote.url)
        code = cv.copyMakeBorder(code, 4, 4, 4, 4, cv.BORDER_CONSTANT, value=255)
        code = cv.resize(code, None, fx=7, fy=7, interpolation=cv.INTER_NEAREST)
        d = QDialog(self)
        d.setWindowTitle("Private phone remote")
        v = QVBoxLayout(d)
        pic = QLabel()
        pic.setPixmap(
            QPixmap.fromImage(self.ui.qimage(cv.cvtColor(code, cv.COLOR_GRAY2BGR)))
        )
        v.addWidget(pic)
        self.text(v, "Scan on the same Wi-Fi. Keep this control link private.")
        d.exec()

    def active_mic(self):
        return self.mic if self.mic.stream is not None else None

    def save_highlight(self, edit=False):
        if self.cutjob:
            return
        with self.replay.lock:
            seq = list(self.replay.buf)
        if len(seq) < 2:
            self.message("Wait for replay frames • enable the buffer under System.")
            if self.editor:
                self.editor.status.setText("No replay buffered yet.")
            return
        try:
            path = media.new_path(self.folder, "Replay", self.value("dated"))
        except OSError as e:
            self.message(str(e))
            return
        self.edit_after = edit
        self.cutjob = media.Cut().run(
            media.save_replay,
            seq,
            path,
            self.mic.freeze() if self.active_mic() else None,
        )
        self.saver.setEnabled(False)
        self.message("Saving the last %.1f seconds…" % (seq[-1][0] - seq[0][0]))

    def record(self, on):
        if on:
            if self.rec:
                return
            try:

                def build(tag):
                    return media.Encode(
                        media.new_path(self.folder, tag, self.value("dated")),
                        self.value("codec"),
                        self.value("backend"),
                        self.value("rate") * 1000,
                        int(self.value("fps").split()[0]),
                        self.active_mic(),
                    )

                self.rstart = clock()
                self.rec = build("Drift")
                if self.value("dual"):
                    self.dual = build("Original")
                    if self.pipe:
                        self.pipe.raw_rec = self.dual
                self.recbtn.setChecked(True)
                self.message("Recording • " + self.rec.path.name)
            except Exception as e:
                self.record(False)
                self.recbtn.setChecked(False)
                self.message("Recording failed • " + str(e))
        elif self.rec:
            rec = self.rec
            self.rec = None
            if self.pipe:
                self.pipe.raw_rec = None
            self.recbtn.setChecked(False)
            self.recbtn.setText("●  Record")
            if self.dual:
                self.finish_async(self.dual, "Saved original")
                self.dual = None
            self.finish_async(rec, "Saved")

    def finish_async(self, e, name):
        def finish(job):
            err = e.finish()
            if err:
                raise RuntimeError(err)
            if e.path and not e.path.is_file():
                raise RuntimeError("No frames to save")
            return name + (" • " + str(e.path) if e.path else "")

        self.finishing.append(media.Cut().run(finish))

    def studio_tick(self, t):
        if self.remote:
            self.remote.state = (
                self.source.text()
                + ("  •  REC" if self.rec else "  •  Rec off")
                + ("  •  Mic on" if self.active_mic() else "")
            )
            try:
                command = self.remote.commands.get_nowait()
            except queue.Empty:
                pass
            else:
                {
                    "replay": self.repbtn.click,
                    "save": self.saver.click,
                    "record": self.recbtn.click,
                    "intro": self.intro,
                    "drone": lambda: self.take(False),
                    "cam": self.btake.click,
                    "center": self.recenter,
                    "hold": self.hold.click,
                }[command]()
        self.vu.setValue(round(100 * self.mic.level))
        if self.bcam:
            if self.bcam.error or (self.bcam.last and t - self.bcam.last > 3):
                msg = self.bcam.error or "Camera stalled"
                self.camera_b(False)
                self.camstatus.setText(msg)
            elif not self.btake.isEnabled() and self.bcam.frame is not None:
                self.btake.setEnabled(True)
                self.camstatus.setText("Camera B ready • tap Camera B to show it.")

    def slow_tick(self, t):
        if self.prep_job:
            job = self.prep_job
            if job.done:
                self.prepare_btn.setText("Prepare smooth copy")
                self.prep_job = None
                self.prep_note.setText(job.error or "Ready • " + job.result.name)
                self.message(job.error or "Saved " + str(job.result))
                if job.result and not (self.pipe or self.retry or self.job):
                    self.start(str(job.result))
            else:
                self.prep_note.setText(
                    f"Preparing   {job.percent:.0f}%   •   Original stays unchanged"
                )
        p = self.pipe
        self.motion_note.setText(
            p.motion_status if p else "Use Compare to check the correction."
        )
        if self.bench and self.bench.done:
            self.show_filter_test()
        if self.scanjob and self.scanjob.done:
            cams, mics = self.scanjob.result or ([], [])
            self.scanjob = None
            if not self.bcam:
                self.camlist.clear()
                self.camlist.addItems(cams)
                self.camlist.setCurrentIndex(0 if cams else -1)
            if not self.active_mic():
                self.miclist.clear()
                self.miclist.addItem("Default microphone", None)
                for i, name in mics:
                    self.miclist.addItem(f"{i}  •  {name}", i)
            self.camstatus.setText(f"{len(cams)} cameras  /  {len(mics)} mic inputs")
            self.message(self.camstatus.text())
        for job in self.finishing[:]:
            if job.done:
                self.finishing.remove(job)
                self.message(
                    ("Output issue • " + job.error) if job.error else job.result
                )
        self.saver.setEnabled(self.replay.duration() > 0.15 and not self.cutjob)
        if self.cutjob:
            j = self.cutjob
            status = f"Saving replay  {j.percent:.0f}%"
            self.saver.setText(f"{j.percent:.0f}%")
            if j.done:
                self.cutjob = None
                self.saver.setText("Save 30 s")
                status = j.error or "Replay saved • " + str(j.result)
                if not j.error:
                    self.last_clip = j.result
                    if self.edit_after:
                        self.open_editor(path=j.result)
                    elif self.editor:
                        self.editor.refresh()
                self.message(status)
            if self.editor and self.edit_after:
                self.editor.status.setText(status)
        if self.encoder:
            if self.encoder.error:
                err = self.encoder.error
                self.stream(False)
                self.streaminfo.setText(err)
            else:
                self.streaminfo.setText(
                    f"{self.encoder.encoder} • {self.encoder.frames} frames sent to encoder. Verify on the platform."
                )
        if self.dual and self.dual.error:
            if self.pipe:
                self.pipe.raw_rec = None
            self.finish_async(self.dual, "Original")
            self.dual = None
        if self.rec:
            self.encinfo.setText(
                f"{self.rec.encoder}  •  {self.rec.frames} frames"
                + ("  +  original" if self.dual else "")
            )
        else:
            self.encinfo.setText(
                "Auto checks hardware and falls back to CPU. Changes apply on the next recording."
            )
        if t - getattr(self, "diskstamp", -10) > 3:
            self.diskstamp = t
            try:
                loc = self.folder
                while not loc.exists() and loc.parent != loc:
                    loc = loc.parent
                free = shutil.disk_usage(loc).free
                count = 1 + int(bool(self.dual) if self.rec else self.value("dual"))
                mbps = self.rec.kbps / 1000 if self.rec else self.value("rate")
                mins = int(free * 8 / (1e6 * (mbps + 0.16) * count) / 60)
                self.disk.setText(
                    f"{free/1e9:.1f} GB free   /   about {mins//60} h {mins%60} min"
                )
                if free < 150 * 1024**2 and self.rec:
                    self.record(False)
                    self.message("Low disk space. Recording stopped.")
            except OSError:
                self.disk.setText("Storage unavailable")
        self.latencies(t)

    def latencies(self, t):
        p = self.pipe
        active = p and self.last and t - self.last < 1
        vals = dict(p.stats) if active else {}
        if active:
            vals.update(self.uicost)
            vals["Look-ahead buffer"] = p.buffered
            vals["Presentation wait"] = p.player.queue_ms

        def fmt(k):
            return f"{vals[k]:.2f} ms" if k in vals else ("0 ms" if active else "—")

        for k, x in self.timing.items():
            x.setText(fmt(k))
        for k, (name, tag) in FXLABELS.items():
            self.controls[k].setText(
                name + "   ·   " + (fmt(tag) if self.value(k) else "0 ms")
            )
        self.delaytotal.setText(
            f"{p.delay:.1f} ms  •  "
            + ("file processing" if p.local else "decoded to processed")
            if active
            else "Waiting for live frames or demo"
        )
        costs = [
            f"{key} submit   {e.elapsed:.2f} ms" if e else key + " off   0 ms"
            for key, e in [
                ("Recording", self.rec),
                ("Original", self.dual),
                ("Stream", self.encoder),
            ]
        ]
        costs += [f"Mic device   {self.mic.delay if self.active_mic() else 0:.1f} ms"]
        for name, worker in [
            ("Replay", self.replay),
            (
                "TV link",
                self.lan.avc if self.lan and self.lan.avc.clients else self.lan,
            ),
            ("Virtual camera", self.cam),
        ]:
            costs.append(
                name
                + "   "
                + (
                    f"{worker.cost:.1f} ms"
                    if worker and getattr(worker, "cost", None) is not None
                    else (
                        "—"
                        if worker and (name != "Replay" or self.value("buffer"))
                        else "0 ms"
                    )
                )
            )
        self.asyncnote.setText("\n".join(costs))
        for k, stage in [
            ("blur", "Motion blur"),
            ("sharp", "Sharpening"),
            ("noise", "Noise reduction"),
            ("lenspower", "Lens"),
        ]:
            self.readouts[k].setText(f"{self.value(k)}%  ·  " + fmt(stage))
        if self.value("tune") and active and t - self.last_tune > 4:
            self.overload = self.overload + 1 if sum(p.stats.values()) > 33.3 else 0
            if self.overload >= 5:
                options = [
                    ("liveai", "AI enhancement"),
                    ("deblock", "Deblock"),
                    ("noise", "Noise reduction"),
                    ("blur", "Motion blur"),
                    ("sharp", "Sharpening"),
                ]
                enabled = [
                    (vals.get(tag, 0), k, tag)
                    for k, tag in options
                    if self.value(k) and tag in vals
                ]
                if enabled:
                    _, k, tag = max(enabled)
                    self.assign(k, 0)
                    msg = "Auto optimize turned off " + tag
                    self.message(msg)
                    self.tunenote.setText(msg)
                self.last_tune = t
                self.overload = 0

    def end_studio(self):
        if self.prep_job:
            self.prep_job.cancel = True
            self.prep_job.work.join(3)
        if self.editor:
            self.editor.close()
        if self.remote:
            self.remote.close()
            self.remote = None
        if self.bcam:
            self.bcam.close()
            self.bcam = None
        if self.encoder:
            self.stream(False)
        self.detach_view.close()
        if self.bench:
            self.bench.work.join()
        for job in self.finishing:
            job.work.join()
        self.mic.close()

    def test_filters(self):
        if self.bench:
            return
        import video, vision

        # Use an independent path. The measurement never changes the live settings.
        source = getattr(self, "benchframe", None)
        config = dict(self.settings)
        config.update(
            smooth=60,
            zoom=18,
            level=15,
            noise=12,
            sharp=12,
            original=False,
            contrast=4,
            exposure=True,
            white=True,
            props=True,
            blur=12,
            deblock=True,
            vertical=False,
            liveai=True,
            ahead=100,
        )
        if config["lens"] == "Off":
            config.update(lens="O3 Normal", lenspower=65)

        def test(job):
            from statistics import median

            im = source if source is not None else next(video.demo())
            h, w = im.shape[:2]
            samples = {}
            st = video.Stabilizer()
            fx = vision.FX()
            future = vision.Future()
            for i in range(11):
                t = 100 + i / 30
                cost = vision.Costs()
                moving = np.roll(im, i * 2, 1)
                slot = future.feed(t, moving, config, cost)
                if slot is None:
                    continue
                ts, moving, offset = slot
                frame = st.apply(moving, config, ts, offset, cost)
                fx.filters(frame, config, cost)
                then = clock()
                vision.portrait(frame)
                cost.mark("Vertical", then)
                if i >= 5:
                    for name, ms in cost.snapshot().items():
                        if name == "AI enhancement" and fx.error:
                            continue
                        samples.setdefault(name, []).append(ms)
            return (
                f"{w} × {h}  •  {st.backend}",
                {k: median(values) for k, values in samples.items()},
                fx.error,
            )

        self.bench = media.Cut().run(test)
        self.testbtn.setEnabled(False)
        self.testbtn.setText("Measuring…")

    def show_filter_test(self):
        job = self.bench
        self.bench = None
        self.testbtn.setEnabled(True)
        self.testbtn.setText("Estimate filter costs")
        if job.error:
            self.message("Test unavailable • " + job.error)
            return
        name, stats, warning = job.result
        d = QDialog(self)
        d.setWindowTitle("DRIFT   /   Filter test")
        d.setMinimumWidth(380)
        v = QVBoxLayout(d)
        v.addWidget(self.ui.label(name, "good"))
        self.text(
            v,
            "Median ms per frame on one shifted test image. Full-width AI and centre crop are timed separately. Actual costs depend on settings and load.",
        )
        for k in TRACK:
            if k in stats:
                self.ui.row(
                    v,
                    self.ui.label(k),
                    None,
                    self.ui.label("%.2f ms" % stats[k], "val"),
                )
        self.text(
            v,
            "Look-ahead adds the selected 0–500 ms plus tracking. Effects that share a pass share its cost. A 30 fps frame has 33.3 ms to process.",
        )
        if warning:
            self.text(v, warning)
        if "3D LUT" not in stats:
            self.text(v, "Load a .cube file to measure LUT processing.")
        v.addWidget(self.ui.btn("Close", d.accept))
        self.testdialog = d
        d.show()

    def diagnostics(self):
        p = self.pipe
        text = [
            "DRIFT 4.0   /   Session diagnostics",
            f"Platform   {sys.platform}    OpenCV {cv.__version__}",
            self.usbflag.text(),
            "Input   " + self.source.text(),
            "Processed   " + (self.shape if p else "—"),
            self.engine.text(),
            self.info.text(),
            self.rates,
            "Processing size    "
            + self.value("worksize")
            + "   /   TV target    "
            + self.quality.currentText(),
            self.delaytotal.text(),
        ]
        if p:
            text.extend(
                [
                    f"Input frames   {p.count}    Processed frames   {p.sent}    Scheduled   {p.player.presented}    Rate-converted away   {p.conversion_skips}"
                ]
                + [k + "   " + l.text() for k, l in self.timing.items()]
            )
        text.extend(
            [
                self.asyncnote.text(),
                self.disk.text(),
                self.encinfo.text(),
                self.gpunote.text(),
                self.bufnote.text(),
            ]
        )
        QApplication.clipboard().setText("\n".join(text))
        self.message("Session diagnostics copied • no stream keys or private links.")
