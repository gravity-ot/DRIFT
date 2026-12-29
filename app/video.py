"""Local FPV processing. BGR uint8 frames. No telemetry is sent to the aircraft."""

import math, time, threading, queue, os, sys
from pathlib import Path
import cv2 as cv
import av
import numpy as np
from PIL import Image, ImageFilter
from dji_goggles_bridge import GogglesClient, ConnectionConfig

cv.setNumThreads(4)
clock = time.perf_counter


def read_cube(path):
    if Path(path).stat().st_size > 24000000:
        raise ValueError("LUT is too large")
    n = 0
    table = []
    with open(path, encoding="utf-8-sig") as f:
        for line in f:
            v = line.split("#")[0].strip().split()
            if not v or v[0] == "TITLE":
                continue
            if v[0] == "LUT_3D_SIZE":
                n = int(v[1])
                if not 2 <= n <= 65:
                    raise ValueError("Choose a 2–65 point 3D LUT.")
            elif v[0] in ("DOMAIN_MIN", "DOMAIN_MAX"):
                if list(map(float, v[1:])) != [float(v[0] == "DOMAIN_MAX")] * 3:
                    raise ValueError(
                        "Only standard RGB domains (0 to 1) are supported."
                    )
            else:
                if len(v) != 3 or not n or len(table) >= n**3 * 3:
                    raise ValueError("Expected a .cube 3D LUT.")
                table.extend(map(float, v))
    if not n or len(table) != 3 * n**3 or not np.isfinite(table).all():
        raise ValueError("Invalid LUT data.")
    return ImageFilter.Color3DLUT(n, table)


import optics, vision, pacing

LOOKS = {
    "Neutral": ([1, 1, 1], [0, 0, 0]),
    "Amber dusk": ([0.92, 1.01, 1.06], [2, 1, 4]),
    "Pacific": ([1.06, 1.04, 0.99], [3, 0, -3]),
    "Film fade": ([0.91, 0.92, 0.96], [14, 10, 7]),
    "Alpine": ([1.06, 1.02, 1.01], [-1, 1, 2]),
}


class Stabilizer:
    def __init__(self):
        self.prev = None
        self.shift = np.zeros(3)
        self.lens_key = None
        self.grade_key = None
        self.last = 0
        self.track = "Off"

    def reset_path(self):
        self.shift[:] = 0
        self.bank = 0.0
        self.trim = 0.0
        self.lost_for = 0.0
        self.zoom = 1.0
        self.prev = None
        self.phase = 0
        self.velocity = np.zeros(3)
        self.tracker = vision.Motion()

    def horizon(self, g):
        # Robust consensus near the centre. Avoid using isolated diagonal objects.
        h, w = g.shape
        edges = cv.Canny(g, 52, 138)
        lines = cv.HoughLinesP(
            edges,
            1,
            np.pi / 360,
            max(20, w // 14),
            minLineLength=w * 0.2,
            maxLineGap=12,
        )
        if lines is None:
            return
        slopes = []
        weights = []
        for x, y, X, Y in lines[:, 0, :][:90]:
            angle = math.atan2(float(Y - y), float(X - x))
            mid = (y + Y) / (2 * h)
            if abs(angle) < 0.34 and 0.16 < mid < 0.84:
                slopes.append(angle)
                weights.append((X - x) * (1 - abs(mid - 0.5)))
        if len(slopes) < 2:
            return
        votes = np.array(
            [
                sum(v for a, v in zip(slopes, weights) if abs(a - b) < 0.032)
                for b in slopes
            ]
        )
        i = votes.argmax()
        if votes[i] > max(0.45 * w, 0.48 * sum(weights)):
            return slopes[i]

    def estimate(self, im, s, dt):
        h, w = im.shape[:2]
        delayed = self.future is not None
        if (
            dt > 0.32
            or self.center != s["center"]
            or getattr(self, "delayed", None) != delayed
        ):
            self.reset_path()
        self.delayed = delayed
        self.center = s["center"]
        if delayed:
            offset, g, d = self.future
        else:
            g, d = self.tracker.step(im)
        if self.prev is None or self.prev.shape != g.shape:
            self.track = "Acquiring"
        elif d is None:
            # A missed flow on the ground or sky is not evidence of a cut.
            # Carry the transform through isolated misses, then softly relax.
            fade = max(0.0, min(dt, self.lost_for + dt - 0.08))
            self.lost_for += dt
            self.shift *= math.exp(-fade / 0.32)
            self.velocity *= math.exp(-dt / 0.12)
            self.bank *= math.exp(-fade / 0.62)
            self.track = "Low detail"
        else:
            self.lost_for = 0.0
            # Only sustained motion should weaken the filter. A vibration can
            # have a very high single-frame angular velocity in either direction.
            blend = 1 - math.exp(-dt / 0.095)
            self.velocity += (d / dt - self.velocity) * blend
            speed = max(
                float(np.linalg.norm(self.velocity[:2])) / w,
                abs(self.velocity[2]) * 0.5,
            )
            # With no look-ahead, integrate a causal correction here.
            # Future uses a separate damped pose at the source timestamp.
            gain = 1 / (1 + (speed / 0.72) ** 2) if s["adaptive"] else 1.0
            power = s["smooth"] * 0.01
            tau = (0.012 + 0.845 * power**2.5) * gain
            if power and not delayed:
                a = self.shift[2] - d[2]
                co, si = math.cos(a), math.sin(a)
                self.shift[0] -= co * d[0] - si * d[1]
                self.shift[1] -= si * d[0] + co * d[1]
                self.shift[2] = a
                margin = 1 - 1 / (1 + 0.01 * s["zoom"])
                limits = np.array([0.5 * w, 0.5 * h, 0.89 * min(h / w, w / h)]) * margin
                pressure = np.maximum(0, np.abs(self.shift) / limits - 0.42)
                relaxation = (1 + 14 * pressure**2) / max(0.006, tau)
                relaxation[2] *= 0.8
                self.shift *= np.exp(-dt * relaxation)
            elif not power:
                self.shift.fill(0)
            self.track = "Following" if gain < 0.42 else "Locked"
            if s["level"]:
                self.bank = (self.bank + d[2]) * math.exp(
                    -dt / (5 if speed < 1.3 else 0.15)
                )
                if self.phase % 6 == 0:
                    measured = self.horizon(g)
                    if measured is not None and abs(measured - self.bank) < 0.23:
                        self.trim = 0.15 * (measured - self.bank)
                adjust = self.trim * (1 - math.exp(-dt / 0.13))
                self.trim -= adjust
                self.bank += adjust
                self.bank = float(np.clip(self.bank, -0.34, 0.34))
            else:
                self.bank = self.trim = 0.0
        if delayed:
            self.shift[:] = offset * min(1, s["smooth"] / 55)
        self.phase += 1
        self.prev = g
        limit = 1 + s["zoom"] / 100
        t = self.shift
        # Blend the high frequency roll correction with the estimated full roll.
        mix = s["level"] / 100
        a = t[2] * (1 - mix) - self.bank * mix
        if s["dynamic"]:
            # Rate-limit magnification *before* constraining the transform.
            # Clipping against this frame's available crop avoids edge flashes.
            if self.phase <= 1:
                self.zoom = 1 + 0.35 * (limit - 1)
            available = min(limit, self.zoom + min(0.009, 0.23 * dt))
        else:
            available = limit
        cap = min(0.23, (available - 1) * min(h / w, w / h) * 0.95)
        a = float(np.clip(a, -cap, cap))
        t[2] = np.clip(t[2], -cap, cap)
        co = math.cos(a)
        si = math.sin(a)
        rot = np.array([[co, -si], [si, co]])
        half = np.array([w, h]) * 0.5
        ext = np.abs(rot.T) @ half
        space = np.maximum(0, half - ext / available - 1)
        local = np.clip(rot.T @ t[:2], -space, space)
        t[:2] = rot @ local
        required = float(np.max(ext / np.maximum(1, half - np.abs(local) - 0.8)))
        if s["dynamic"]:
            self.zoom = min(
                available,
                max(
                    required,
                    1 + 0.30 * (limit - 1),
                    1 + (self.zoom - 1) * math.exp(-dt / 0.90),
                ),
            )
        else:
            self.zoom = limit
        M = cv.getRotationMatrix2D(tuple(half), -math.degrees(a), self.zoom)
        self.correction = 100 * min(1, max(0, (required - 1) / max(0.001, limit - 1)))
        M[:, 2] += self.zoom * t[:2]
        self.status = f"{self.track}   •   {self.zoom*math.hypot(*t[:2]):.1f} px shift   /   {math.degrees(a):+.1f}° roll"
        if self.correction >= 98:
            self.status += "   •   Crop limit"
        return M

    def apply(self, im, s, now, future=None, cost=None):
        self.correction = 0
        self.status = "Stabilization off • choose Strong to enable"
        self.future = future
        cost = cost or vision.Costs()
        start = clock()
        h, w = im.shape[:2]
        dt = max(0.004, now - self.last)
        self.last = now
        if not hasattr(self, "zoom"):
            self.reset_path()
            self.center = 0
            self.backend = "CPU"
            self.gpu_fault = False
            self.use = False
        self.warning = ""
        if s["original"]:
            self.track = "Original"
            self.reset_path()
            self.backend = "Bypass"
            return im
        lens = s["lens"]
        amt = s["lenspower"]
        key = w, h, lens, amt, id(s["cal"])
        if key != self.lens_key:
            self.reset_path()
            self.maps = (
                optics.maps(lens, s["cal"], w, h, amt)
                if amt and lens != "Off"
                else None
            )
            self.lens_key = key
            self.dev_maps = None
        if amt and lens != "Off" and self.maps is None:
            self.warning = "Lens skipped · aspect mismatch"
        if (s["smooth"] or s["level"]) and s["zoom"]:
            M = self.estimate(im, s, dt)
            cost.mark("Motion tracking", start)
        else:
            self.reset_path()
            self.track = "Off"
            M = None
        if self.use != s["gpu"]:
            self.use = s["gpu"]
            self.gpu_fault = False
            self.dev_maps = None
            try:
                cv.ocl.setUseOpenCL(self.use)
            except cv.error:
                self.gpu_fault = True
        gpu = False
        has_pass = self.maps is not None or M is not None or s["noise"] or s["sharp"]
        if has_pass and self.use and not self.gpu_fault:
            try:
                gpu = cv.ocl.useOpenCL() and bool(
                    cv.ocl.Device_getDefault().type() & cv.ocl.Device_TYPE_GPU
                )
            except (cv.error, AttributeError):
                self.gpu_fault = True

        def transforms(dev):
            def stamp(key, t):
                if dev:
                    cv.ocl.finish()
                return cost.mark(key, t)

            t = clock()
            x = cv.UMat(im) if dev else im
            if self.maps is not None:
                if dev and self.dev_maps is None:
                    self.dev_maps = tuple(cv.UMat(m) for m in self.maps)
                x = cv.remap(
                    x,
                    *(self.dev_maps if dev else self.maps),
                    cv.INTER_LINEAR,
                    borderMode=cv.BORDER_REFLECT_101,
                )
                t = stamp("Lens", t)
            if M is not None:
                x = cv.warpAffine(x, M, (w, h), borderMode=cv.BORDER_REFLECT_101)
                t = stamp("Stabilize + zoom", t)
            if s["noise"]:
                x = cv.bilateralFilter(x, 5, 4 + s["noise"] * 0.55, 2.5)
                t = stamp("Noise reduction", t)
            if s["sharp"]:
                k = s["sharp"] * 0.012
                x = cv.addWeighted(x, 1 + k, cv.GaussianBlur(x, (5, 5), 1.1), -k, 0)
                t = stamp("Sharpening", t)
            return x.get() if dev else x

        if gpu:
            try:
                im = transforms(True)
                self.backend = "OpenCL"
            except (cv.error, RuntimeError):
                gpu = False
                self.gpu_fault = True
        if not has_pass:
            self.backend = "CPU"
        elif not gpu:
            im = transforms(False)
            self.backend = "CPU fallback" if self.use else "CPU"
        t = clock()
        grade = s["contrast"], s["sat"], s["look"]
        if grade != self.grade_key:
            scale, bias = LOOKS[grade[2]]
            contrast = 1 + grade[0] * 0.01
            sat = 1 + grade[1] * 0.01
            A = np.eye(3) * sat + (1 - sat) * np.tile([0.0722, 0.7152, 0.2126], (3, 1))
            self.mat = np.column_stack(
                (np.diag(scale) @ A * contrast, 128 * (1 - contrast) + np.array(bias))
            ).astype("float32")
            self.grade_key = grade
        if grade != (0, 0, "Neutral"):
            im = cv.transform(im, self.mat)
            t = cost.mark("Colour grade", t)
        if s["lut"] is not None:
            im = cv.cvtColor(
                np.asarray(
                    Image.fromarray(cv.cvtColor(im, cv.COLOR_BGR2RGB)).filter(s["lut"])
                ),
                cv.COLOR_RGB2BGR,
            )
            cost.mark("3D LUT", t)
        return im


def demo():
    # A deterministic focus and motion chart, with an intentional pan and shake.
    rng = np.random.default_rng(19)
    h, w = 900, 1800
    a = np.empty((h, w, 3), np.uint8)
    for i in range(3):
        a[:, :, i] = np.interp(
            np.arange(h),
            [0, 330, 480, 900],
            [[134, 206, 220, 60], [76, 167, 192, 40], [32, 241, 250, 30]][i],
        )[:, None]
    cv.circle(a, (1190, 334), 88, (171, 251, 255), -1, cv.LINE_AA)
    for j, col in enumerate(
        [(155, 136, 159), (130, 99, 105), (95, 82, 62), (72, 64, 38)]
    ):
        xp = np.arange(0, w + 140, 140)
        heights = rng.uniform(230 + j * 73, 425 + j * 52, len(xp))
        x = np.arange(w)
        y = (
            np.interp(x, xp, heights)
            + np.interp(
                x,
                np.arange(0, w + 20, 20),
                rng.uniform(-19, 19, len(np.arange(0, w + 20, 20))),
            )
            + rng.normal(0, 3, w)
        )
        cv.fillPoly(
            a,
            [np.vstack((np.column_stack([x, y]), [w, h], [0, h])).astype("int32")],
            col,
        )
    for i in range(520):
        x = int(rng.integers(w))
        y = int(rng.integers(592, 900))
        r = int((y - 465) * rng.uniform(0.06, 0.36))
        cv.fillPoly(
            a, [np.array([[x - r // 4, y], [x, y - r], [x + r // 4, y]])], (58, 53, 26)
        )
    cv.fillPoly(
        a, [np.array([[882, 528], [918, 528], [1560, 900], [180, 900]])], (59, 63, 66)
    )
    for z in np.geomspace(0.035, 1, 12):
        y = int(528 + 372 * z)
        for sign in [-1, 1]:
            x = int(900 + sign * (16 + 558 * z))
            cv.line(
                a,
                (x, y),
                (x + int(sign * 100 * z), y + int(65 * z)),
                (100, 230, 252),
                max(1, int(11 * z)),
            )
    for i in range(4):
        r = round(290 * 0.62**i)
        cv.rectangle(
            a,
            (900 - r, 532 - r),
            (900 + r, 532 + r // 2),
            (152, 238, 178),
            max(3, r // 22),
            cv.LINE_AA,
        )
    k = 0
    while True:
        ox = int(260 + 165 * math.sin(k / 76) + rng.normal() * 5)
        oy = int(90 + 17 * math.sin(k / 42) + rng.normal() * 3)
        yield a[oy : oy + 720, ox : ox + 1280].copy()
        k += 1


def put_latest(q, x):
    try:
        q.put_nowait(x)
    except queue.Full:
        try:
            q.get_nowait()
        except queue.Empty:
            pass
        q.put_nowait(x)


def scaled_bgr(frame, work):
    """Downsample eligible 4:2:0 planes before conversion. Other formats use swscale."""
    w, h = work
    if (
        frame.format.name in ("yuv420p", "nv12")
        and frame.colorspace in (2, 5, 6)
        and frame.color_range in (0, 1)
        and not (w % 2 or h % 2)
        and all(p.line_size > 0 for p in frame.planes)
    ):
        try:
            buf = np.empty((h * 3 // 2, w), dtype=np.uint8)
            dst = buf.ravel()
            start = 0
            for index, plane in enumerate(frame.planes):
                arr = np.frombuffer(
                    plane, dtype=np.uint8, count=plane.height * plane.line_size
                ).reshape(plane.height, -1)
                channels = 2 if index and frame.format.name == "nv12" else 1
                W, H = (w // 2, h // 2) if index else (w, h)
                im = arr[:, : plane.width * channels].reshape(
                    plane.height, plane.width, channels
                )
                size = W * H * channels
                target = dst[start : start + size].reshape(H, W, channels)
                cv.resize(im, (W, H), dst=target, interpolation=cv.INTER_AREA)
                start += size
            return cv.cvtColor(
                buf,
                (
                    cv.COLOR_YUV2BGR_I420
                    if frame.format.name == "yuv420p"
                    else cv.COLOR_YUV2BGR_NV12
                ),
            )
        except (cv.error, TypeError, ValueError, BufferError):
            pass
    return frame.to_ndarray(format="bgr24", width=w, height=h, interpolation="BILINEAR")


def work_size(w, h, s):
    requested = s.get("worksize", "Auto")
    bound = {
        "Auto": s.get("tv_limit", 1920),
        "720p": 1280,
        "1080p": 1920,
        "540p": 960,
        "Native": 0,
    }.get(requested, 1920)
    if not bound:
        return w, h
    ratio = min(1.0, bound / max(w, h), bound * 0.5625 / min(w, h))
    if ratio >= 1:
        return w, h
    return (max(2, round(w * ratio / 2) * 2), max(2, round(h * ratio / 2) * 2))


def passthrough(s):
    return s["original"] or not (
        (s["zoom"] and (s["smooth"] or s["level"]))
        or (s["lens"] != "Off" and s["lenspower"])
        or s["look"] != "Neutral"
        or s.get("lut") is not None
        or any(
            s.get(k)
            for k in (
                "sharp",
                "noise",
                "contrast",
                "sat",
                "liveai",
                "white",
                "exposure",
                "vertical",
                "blur",
                "props",
                "deblock",
            )
        )
    )


class Pipeline:
    def __init__(self, source, settings, config=None):
        self.source = source
        self.config = config or (
            ConnectionConfig(model="v2", transport="usb")
            if source == "v2"
            else ConnectionConfig(transport="udp")
        )
        self.settings = settings
        self.local = source not in ("demo", "usb", "cast", "v2")
        self.cast_options = settings.get("cast")
        self.motion_status = "Acquiring picture…"
        self.player = pacing.Playout(self.local)
        self.raw = queue.Queue(3 if self.local or settings.get("paced") else 1)
        self.view = queue.Queue(6)
        self.render_done = False
        self.target_rate = 0
        self.decoded = 0
        self.conversion_skips = 0
        self.stop = threading.Event()
        self.reader = threading.Thread(target=self.capture, daemon=True)
        self.worker = threading.Thread(target=self.process, daemon=True)
        self.error = ""
        self.zoom = 1.0
        self.raw_rec = None
        self.correction = 0
        self.delay = 0
        self.stats = {}
        self.buffered = 0
        self.now = None
        self.backend = "CPU"
        self.warning = ""
        self.count = self.sent = self.nbytes = 0
        self.last = 0
        self.track = "Waiting"
        self.client = None
        self.inshape = ""
        self.decode_info = ""
        self.source_rate = 0.0
        self.convert_ms = 0.0
        self.resize_ms = 0.0
        self.ai_info = ""
        self.proof = None
        self.working = ""
        self.direct = False

    def start(self):
        self.worker.start()
        self.reader.start()

    def close(self):
        self.stop.set()
        if self.client:
            self.client.close()
        self.reader.join(timeout=1)
        self.worker.join(timeout=1)

    def take(self, t):
        try:
            return self.player.get(
                self.view,
                t,
                self.render_done,
                self.target_rate or 30,
                self.settings.get("paced", False),
            )
        except queue.Empty:
            if self.render_done and self.view.empty() and self.player.held is None:
                if t - (self.player.last or 0) >= self.player.step:
                    self.error = "Playback finished."
            raise

    def publish(self, ts, im, out, started):
        now = clock()
        self.now = now
        self.delay = 1000 * (now - started if self.local else now - ts)
        packet = (ts, im, out, now)
        if self.local:
            if not pacing.send(self.view, packet, self.stop):
                return
        else:
            put_latest(self.view, packet)
        self.sent += 1

    def push(self, im, source_dims=None, pts=None):
        self.count += 1
        self.last = clock()
        h, w = im.shape[:2]
        self.inshape = "%d × %d" % (source_dims or (w, h))
        backup = self.raw_rec
        if backup and (not source_dims or source_dims == (w, h)):
            backup.push(
                self.last if pts is None else pts + (self.player.origin or 0), im
            )
        stamp = clock()
        size = work_size(w, h, self.settings)
        if size != (w, h):
            im = cv.resize(im, size, interpolation=cv.INTER_LINEAR)
        self.resize_ms = 0.90 * self.resize_ms + 0.1 * (clock() - stamp) * 1000
        self.working = "%d × %d" % size
        if pts is not None:
            pacing.send(self.raw, (pts, im), self.stop)
        else:
            input_stamp = (
                self.client.capture_time(self.last)
                if self.source == "cast"
                else self.last
            )
            put_latest(self.raw, (input_stamp, im))

    def file_frames(self, hw):
        kwargs = {}
        if hw:
            from av.codec.hwaccel import HWAccel

            kwargs["hwaccel"] = HWAccel("d3d11va", allow_software_fallback=True)
        with av.open(self.source, **kwargs) as f:
            stream = f.streams.video[0]
            hardware = stream.codec_context.is_hwaccel
            if not hardware:
                stream.thread_type = "AUTO"
                stream.thread_count = min(6, max(2, (os.cpu_count() or 4) // 2))
            self.decode_info = (
                stream.codec_context.name
                + "  /  "
                + ("D3D11VA" if hardware else f"CPU ×{stream.thread_count}")
            )
            self.source_rate = float(stream.average_rate or 30)
            step = 1 / self.source_rate
            anchor = clock()
            first = prev = None
            limit = 60 if self.settings.get("cliprate", "").startswith("60") else 30
            self.target_rate = pacing.output_rate(self.source_rate, limit)
            grid = pacing.Grid(self.target_rate)
            for i, frame in enumerate(f.decode(stream)):
                if self.stop.is_set():
                    return
                self.decoded += 1
                pts = (
                    frame.time
                    if frame.time is not None
                    else (prev + step if prev is not None else 0)
                )
                if first is None:
                    first = pts
                    bound = max(work_size(frame.width, frame.height, self.settings))
                    if bound > 2000 or self.settings.get("liveai"):
                        self.raw.maxsize = 2
                        self.view.maxsize = 3
                if prev is not None and pts <= prev:
                    pts = prev + step
                prev = pts
                stamp_pts = anchor + pts - first
                keep = (
                    grid.accepts(stamp_pts, 0.45 * step)
                    if self.target_rate < self.source_rate - 0.01
                    else True
                )
                if not keep and not self.raw_rec:
                    self.conversion_skips += 1
                    continue
                size = (frame.width, frame.height)
                work = size if self.raw_rec else work_size(*size, self.settings)
                stamp = clock()
                if size != work:
                    # Scale from the decoder's YUV planes before materialising BGR.
                    a = scaled_bgr(frame, work)
                else:
                    a = frame.to_ndarray(format="bgr24")
                self.convert_ms = (
                    0.90 * self.convert_ms + 0.1 * (clock() - stamp) * 1000
                )
                if keep:
                    self.push(a, size, stamp_pts)
                else:
                    backup = self.raw_rec
                    if backup and size == (a.shape[1], a.shape[0]):
                        backup.push(stamp_pts + (self.player.origin or 0), a)
            pacing.send(self.raw, None, self.stop)

    def capture(self):
        try:
            if self.source in ("usb", "v2"):
                with GogglesClient(self.config) as c:
                    self.client = c
                    if self.stop.is_set():
                        return
                    self.decode_info = "H.264  /  low delay"
                    for im in c.frames():
                        if self.stop.is_set():
                            return
                        self.nbytes = c.stats.get("received_bytes", 0)
                        self.push(im)
                if not self.stop.is_set():
                    self.error = "USB stream ended."
            elif self.source == "cast":
                import cast

                self.client = c = cast.Receiver(self.cast_options, self.stop)
                for im in c.frames():
                    if self.stop.is_set():
                        return
                    self.decode_info = c.info
                    self.nbytes = c.nbytes
                    self.push(im)
            elif self.source == "demo":
                start = clock()
                for k, im in enumerate(demo()):
                    if self.stop.wait(max(0, start + k / 50 - clock())):
                        return
                    self.push(im)
            else:
                hardware = sys.platform == "win32" and self.settings.get(
                    "hwdecode", True
                )
                try:
                    self.file_frames(hardware)
                except Exception:
                    if not hardware or self.count or self.stop.is_set():
                        raise
                    self.file_frames(False)
        except Exception as e:
            if not self.stop.is_set():
                self.error = str(e) or type(e).__name__

    def process(self):
        st = Stabilizer()
        fx = vision.FX()
        future = vision.Future()
        cost = vision.Costs()
        try:
            while not self.stop.is_set():
                try:
                    item = self.raw.get(timeout=0.08)
                except queue.Empty:
                    continue
                settings = self.settings
                if item is None:
                    for ts, im, offset in future.drain(settings, cost):
                        if self.stop.is_set():
                            return
                        started = clock()
                        out = fx.filters(
                            st.apply(im, settings, ts, offset, cost), settings, cost
                        )
                        self.publish(ts, im, out, started)
                    self.render_done = True
                    return
                ts, im = item
                started = clock()
                direct = passthrough(settings)
                if direct:
                    if not self.direct:
                        st = Stabilizer()
                        fx = vision.FX()
                        future = vision.Future()
                        cost = vision.Costs()
                    self.proof = None
                    self.direct = True
                    self.buffered = 0
                    self.stats = {}
                    self.backend = "Direct"
                    self.motion_status = "Stabilization off • choose Strong to enable"
                    self.track = "Off"
                    self.correction = 0
                    self.zoom = 1
                    self.warning = ""
                    self.ai_info = ""
                    self.publish(ts, im, im, started)
                    continue
                self.direct = False
                latest = ts
                slot = future.feed(ts, im, settings, cost)
                if slot is None:
                    continue
                ts, im, offset = slot
                self.buffered = (latest - ts) * 1000
                out = st.apply(im, settings, ts, offset, cost)
                out = fx.filters(out, settings, cost)
                self.ai_info = fx.ai_info
                self.proof = (fx.before, out) if fx.ai_info else None
                self.stats = cost.snapshot()
                self.now = clock()

                self.track = st.track
                self.motion_status = st.status
                self.correction = st.correction
                self.zoom = st.zoom
                self.backend = st.backend
                self.warning = st.warning or fx.error
                self.publish(ts, im, out, started)
        except Exception as e:
            self.error = str(e) or type(e).__name__
