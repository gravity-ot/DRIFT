"""Time-aware image filters, neural upsampling and rolling cost measurements."""

from pathlib import Path
from collections import deque
import time, math, threading
import cv2 as cv
import numpy as np

clock = time.perf_counter
ROOT = Path(__file__).resolve().parent.parent
with np.load(ROOT / "models" / "DriftFast2x.npz") as archive:
    kernels, bias, output = [
        np.ascontiguousarray(archive[k]) for k in ("kernels", "bias", "output")
    ]
with np.load(ROOT / "models" / "DriftRestore.npz") as archive:
    restore_data = [
        np.ascontiguousarray(archive[k], dtype=np.float32) for k in ("w", "b", "v")
    ]
local = threading.local()
import ctypes as ct, sys, concurrent.futures

try:
    dll = ct.CDLL(
        str(ROOT / "app" / ("fast.dll" if sys.platform == "win32" else "fast.so"))
    )
    fast = dll.enhance31
    restore = dll.restore31
    fast.restype = None
    restore.restype = None
    restore.argtypes = fast.argtypes = (
        [ct.c_void_p] * 2 + [ct.c_int] * 4 + [ct.c_void_p] * 3 + [ct.c_float]
    )
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=4)
except (OSError, AttributeError):
    fast = restore = None


class Depth:
    def __init__(self, params, blobs):
        pass

    def getMemoryShapes(self, inputs):
        n, c, h, w = inputs[0]
        return [[n, c // 4, h * 2, w * 2]]

    def forward(self, inputs):
        n, c, h, w = inputs[0].shape
        return [
            inputs[0]
            .reshape(n, 2, 2, c // 4, h, w)
            .transpose(0, 3, 4, 1, 5, 2)
            .reshape(n, c // 4, 2 * h, 2 * w)
            .copy()
        ]


try:
    cv.dnn_registerLayer("DepthToSpace", Depth)
except (AttributeError, cv.error):
    pass


def detail(y):
    # Tiled inference bounds peak activation memory even for long 1080p jobs.
    if not hasattr(local, "net"):
        local.net = cv.dnn.readNetFromTensorflow(
            np.frombuffer((ROOT / "models/FSRCNN-small_x2.pb").read_bytes(), np.uint8)
        )
    h, w = y.shape
    output = np.empty((h * 2, w * 2), np.uint8)
    for j in range(0, h, 320):
        for i in range(0, w, 416):
            a = max(0, j - 12)
            b = max(0, i - 12)
            part = y[a : j + 332, b : i + 428]
            local.net.setInput(cv.dnn.blobFromImage(part, 1 / 255.0))
            tile = local.net.forward()[0, 0]
            dest = output[j * 2 : j * 2 + 640, i * 2 : i * 2 + 832]
            m, n = dest.shape
            dest[:] = np.clip(
                tile[(j - a) * 2 : (j - a) * 2 + m, (i - b) * 2 : (i - b) * 2 + n]
                * 255,
                0,
                255,
            ).astype("uint8")
    return output


def native_call(fn, y, base, model, amount):
    h, w = y.shape
    rows = np.linspace(1, h - 1, 5, dtype=int).tolist()
    jobs = [
        pool.submit(
            fn,
            y.ctypes.data,
            base.ctypes.data,
            w,
            h,
            lo,
            hi,
            *[p.ctypes.data for p in model],
            float(amount)
        )
        for lo, hi in zip(rows, rows[1:])
    ]
    for task in jobs:
        task.result()
    return base


def restore_frame(im, strength):
    h, w = im.shape[:2]
    y = cv.cvtColor(im, cv.COLOR_BGR2GRAY)
    if restore and w >= 10 and h >= 4:
        return native_call(restore, y, im.copy(order="C"), restore_data, strength)
    # Slow portable reference implementation. Bound memory on large frames.
    base = im.copy()
    W, B, V = restore_data
    for j in range(1, h - 1, 160):
        tile = y[j - 1 : min(h, j + 161)]
        correction = np.zeros_like(tile, dtype="float32")
        for k, b, v in zip(W, B, V):
            u = cv.filter2D(tile, cv.CV_32F, k.reshape(3, 3))
            correction += (np.maximum(0, u + b) - np.maximum(0, b - u)) * v
        a = np.clip(np.rint(correction[1:-1, 1:-1] * strength), -22, 22).astype(
            np.int16
        )
        base[j : j + len(a), 1:-1] = np.clip(
            im[j : j + len(a), 1:-1].astype("int16") + a[:, :, None], 0, 255
        )
    return base


def scale_for(w, h, quality):
    return 1 if quality == "Restore" or max(w, h) > 1920 or min(w, h) > 1080 else 2


def upsample(im, quality="Fast", strength=65):
    h, w = im.shape[:2]
    amount = max(0, min(100, strength)) * 0.01
    if scale_for(w, h, quality) == 1:
        return restore_frame(im, amount * 1.55)
    if quality == "Detail":
        ycc = cv.cvtColor(im, cv.COLOR_BGR2YCrCb)
        y = detail(ycc[:, :, 0])
        result = cv.resize(ycc, (2 * w, 2 * h), interpolation=cv.INTER_CUBIC)
        result[:, :, 0] = cv.addWeighted(
            y, 1 + amount, cv.GaussianBlur(y, (7, 7), 1.35), -amount, 0
        )
        return cv.cvtColor(result, cv.COLOR_YCrCb2BGR)
    y = cv.cvtColor(im, cv.COLOR_BGR2GRAY)
    if fast and h >= 4 and w >= 6:
        base = cv.resize(im, (w * 2, h * 2), interpolation=cv.INTER_CUBIC)
        return native_call(fast, y, base, (kernels, bias, output), amount)
    states = [
        cv.max(cv.filter2D(y, cv.CV_32F, k, delta=float(b)), 0)
        for k, b in zip(kernels, bias)
    ]
    features = cv.merge(states)
    residual = cv.transform(features, output)
    correction = (
        residual.reshape(h, w, 2, 2).transpose(0, 2, 1, 3).reshape(h * 2, w * 2)
    )
    edge = cv.filter2D(
        y,
        cv.CV_32F,
        np.array([[0, -0.25, 0], [-0.25, 1, -0.25], [0, -0.25, 0]], np.float32),
    )
    correction += cv.resize(
        np.clip(edge * amount, -13, 13), (2 * w, 2 * h), interpolation=cv.INTER_NEAREST
    )
    correction[0:2] = 0
    correction[-2:] = 0
    correction[:, 0:2] = 0
    correction[:, -2:] = 0
    residual8 = cv.convertScaleAbs(cv.max(cv.min(correction, 26), -26), beta=32)
    base = cv.resize(im, (w * 2, h * 2), interpolation=cv.INTER_CUBIC)
    return cv.addWeighted(base, 1, cv.cvtColor(residual8, cv.COLOR_GRAY2BGR), 1, -32)


class Costs:
    def __init__(self):
        self.stats = {}
        self.active = set()

    def mark(self, key, started):
        t = clock()
        ms = (t - started) * 1000
        self.stats[key] = self.stats.get(key, ms) * 0.86 + ms * 0.14
        self.active.add(key)
        return t

    def snapshot(self):
        vals = {k: self.stats[k] for k in self.active}
        self.active.clear()
        return vals


class Motion:
    """One global transform per input, carried across the optional delay line."""

    def __init__(self):
        self.old = None
        self.points = None
        self.age = 0
        self.hann = None
        self.roi = None

    def fallback(self, old, g, w, h):
        # A coherent translational peak can survive a frame with too few
        # corners. Reject weak, repeated patterns and large parallax shifts.
        H, W = g.shape
        if g.std() < 6 or old.std() < 6:
            return g, None
        if self.hann is None or self.hann.shape != g.shape:
            self.hann = cv.createHanningWindow((W, H), cv.CV_32F)
        (x, y), strength = cv.phaseCorrelate(
            old.astype(np.float32), g.astype(np.float32), self.hann
        )
        if strength > 0.46 and (x / W) ** 2 + (y / H) ** 2 < 0.055**2:
            return g, np.array([x * w / W, y * h / H, 0.0])
        return g, None

    def step(self, im):
        h, w = im.shape[:2]
        size = min(448, w)
        scaled = (size, max(16, round(h * size / w)))
        mini = cv.resize(im, scaled, interpolation=cv.INTER_LINEAR)
        g = cv.cvtColor(mini, cv.COLOR_BGR2GRAY)
        old, self.old = self.old, g
        if old is None or old.shape != g.shape:
            self.points = None
            return g, None
        # Prefer mid-frame features. HUD glyphs and the closest fast-moving
        # foreground should not dominate the estimate. Keep texture in each
        # part of the picture instead of spending the entire budget on grass.
        if self.roi is None or self.roi.shape != g.shape:
            H, W = g.shape
            self.roi = np.zeros_like(g)
            self.roi[
                round(0.115 * H) : round(0.87 * H), round(0.075 * W) : round(0.925 * W)
            ] = 255
            cv.circle(self.roi, (W // 2, H // 2), round(0.045 * H), 0, -1)
        p = self.points
        self.points = None
        if p is None or len(p) < 62 or self.age >= 4:
            p = cv.goodFeaturesToTrack(
                old, 205, 0.0045, max(5, int(size / 53)), mask=self.roi, blockSize=5
            )
            self.age = 0
            if p is not None and len(p) > 65:
                H, W = g.shape
                cells = (p[:, 0, 0] * (6 / W)).astype(int) + 6 * (
                    p[:, 0, 1] * (4 / H)
                ).astype(int)
                order = np.argsort(cells, kind="stable")
                group = cells[order]
                rownum = np.arange(len(p))
                starts = np.maximum.accumulate(
                    np.where(np.r_[True, group[1:] != group[:-1]], rownum, 0)
                )
                p = p[order[rownum - starts < 9]]
        if p is None or len(p) < 7:
            return self.fallback(old, g, w, h)
        options = dict(
            winSize=(19, 19),
            maxLevel=3,
            criteria=(cv.TERM_CRITERIA_COUNT | cv.TERM_CRITERIA_EPS, 18, 0.025),
        )
        q, ok, err = cv.calcOpticalFlowPyrLK(old, g, p, None, **options)
        good = (ok.ravel() == 1) & (err.ravel() < 38)
        if good.sum() < 7:
            return self.fallback(old, g, w, h)
        p, q = p[good], q[good]
        # When parallax is large, reject correspondences that do not map back
        # to the same feature. Avoid a second pass on static, easy pictures.
        if np.mean(err.ravel()[good]) > 6 or np.mean(np.abs(q - p)) > 3:
            back, valid, _ = cv.calcOpticalFlowPyrLK(g, old, q, None, **options)
            keep = (valid.ravel() == 1) & (((back - p) ** 2).sum(axis=(1, 2)) < 2.6**2)
            if keep.sum() >= 8:
                p, q = p[keep], q[keep]
        n = len(p)
        M, mask = cv.estimateAffinePartial2D(
            p,
            q,
            method=cv.RANSAC,
            ransacReprojThreshold=2.3,
            maxIters=220,
            confidence=0.99,
        )
        if M is None or mask.sum() < max(6, n * 0.26):
            return self.fallback(old, g, w, h)
        inliers = mask.ravel().astype(bool)
        extent = np.ptp(p[inliers, 0, :], axis=0)
        if np.linalg.norm(extent) < size * 0.135:
            return self.fallback(old, g, w, h)
        center = np.array(scaled) * 0.5
        diff = M[:, :2] @ center + M[:, 2] - center
        theta = math.atan2(M[1, 0], M[0, 0])
        if (
            abs(theta) > 0.25
            or diff @ diff > (size * 0.19) ** 2
            or not 0.84 < np.linalg.det(M[:, :2]) < 1.2
        ):
            return self.fallback(old, g, w, h)
        self.points = q[mask.ravel().astype(bool)]
        self.age += 1
        return g, np.array([diff[0] * w / size, diff[1] * h / scaled[1], theta])


class Future:
    """Fit a symmetric smooth path in coordinates relative to the displayed frame."""

    def __init__(self):
        self.frames = deque()
        self.history = deque()
        self.path = np.zeros(3)
        self.motion = Motion()
        self.prevtime = -1
        self.setting = None
        self.total = 0
        self.ready = False
        self.failures = 0
        self.last_off = None
        self.travel = np.zeros(3)
        self.velocity = np.zeros(3)

    def feed(self, ts, im, s, cost):
        ms = s.get("ahead", 0) if not s["original"] and s["zoom"] and s["smooth"] else 0
        if not ms:
            if self.setting is not None:
                self.__init__()
            return ts, im, None
        start = clock()
        setting = ms, im.shape[:2], s.get("center", 0)
        if setting != self.setting or ts - self.prevtime > 0.5:
            self.__init__()
            self.setting = setting
        dt = ms * 0.001
        interval = max(0.004, min(0.1, ts - self.prevtime))
        self.prevtime = ts
        g, d = self.motion.step(im)
        if d is not None:
            self.failures = 0
            c, sn = math.cos(d[2]), math.sin(d[2])
            x, y, a = self.path
            self.path = np.array(
                [c * x - sn * y + d[0], sn * x + c * y + d[1], a + d[2]]
            )
        else:
            self.failures += 1
        # Track a second, damped camera pose in advance. Average its
        # trajectory, so relaxing crop pressure cannot introduce a sudden
        # acceleration on the displayed picture.
        if d is not None:
            h, w = im.shape[:2]
            self.velocity += (d / interval - self.velocity) * (
                1 - math.exp(-interval / 0.13)
            )
            speed = max(
                np.linalg.norm(self.velocity[:2]) / w, abs(self.velocity[2]) * 0.5
            )
            gain = 1 / (1 + (speed / 0.88) ** 2) if s["adaptive"] else 1.0
            tau = (0.02 + 0.9 * (s["smooth"] * 0.01) ** 2.5) * gain
            a = self.travel[2] - d[2]
            c, sn = math.cos(a), math.sin(a)
            self.travel -= np.array([c * d[0] - sn * d[1], sn * d[0] + c * d[1], d[2]])
            margin = 1 - 1 / (1 + 0.01 * s["zoom"])
            capacity = np.array([0.5 * w, 0.5 * h, 0.80 * min(h / w, w / h)]) * margin
            pressure = np.maximum(0, np.abs(self.travel) / capacity - 0.34)
            self.travel *= np.exp(-interval * (1 + 14 * pressure**2) / max(0.01, tau))
            # Slow offsets get at most about half the crop each. Reserve
            # the rest for the instantaneous high-frequency component.
            pose = 0.78 * self.travel
        else:
            if self.failures > 2:
                self.travel *= math.exp(-interval / 0.25)
            self.velocity *= 0.82
            pose = 0.78 * self.travel
        self.frames.append((ts, im, self.path, g, d, self.failures, pose))
        self.total += im.nbytes
        budget = 265 * 1024**2
        # A small deadband prevents ordinary timing jitter from dropping every other frame.
        if (
            not self.ready
            and ts - self.frames[0][0] < dt - 0.0005
            and self.total + im.nbytes < budget
        ):
            cost.mark("Future tracking", start)
            return
        self.ready = True
        while len(self.frames) > 1 and (
            self.total > budget or ts - self.frames[1][0] > dt + max(0.018, interval)
        ):
            t, pic, path, _, _, _, skipped_pose = self.frames.popleft()
            self.history.append((t, path, skipped_pose))
            self.total -= pic.nbytes
        return self.output(ts, dt, s, cost, start)

    def drain(self, s, cost):
        if self.setting is None:
            return
        while self.frames:
            yield self.output(self.prevtime, self.setting[0] * 0.001, s, cost, clock())

    def output(self, ts, dt, s, cost, start):
        target, frame, path, g, delta, fails, pose = self.frames.popleft()
        self.total -= frame.nbytes
        radius = min(dt, max(0.015, ts - target))
        while self.history and self.history[0][0] < target - radius - 0.001:
            self.history.popleft()
        self.history.append((target, path, pose))
        points = list(self.history) + [(p[0], p[2], p[6]) for p in self.frames]
        # Compose each relative rigid transform before smoothing. Uncompensated
        # rotation otherwise turns a slow pan into a large translation error.
        delta_t = np.fromiter((t - target for t, v, _ in points), dtype=float)
        r = np.array([v for t, v, _ in points])
        angles = r[:, 2] - path[2]
        cos = np.cos(angles)
        sin = np.sin(angles)
        r[:, 0] += sin * path[1] - cos * path[0]
        r[:, 1] -= sin * path[0] + cos * path[1]
        r[:, 2] = angles
        poses = np.array([q for _, _, q in points])
        c0 = np.cos(poses[:, 2])
        s0 = np.sin(poses[:, 2])
        x = r[:, 0] * c0 - r[:, 1] * s0
        r[:, 1] = r[:, 0] * s0 + r[:, 1] * c0
        r[:, 0] = x
        r += poses
        sigma = max(0.011, radius * (0.36 + 0.28 * s["smooth"] / 100))
        weights = np.exp(-0.5 * (delta_t / sigma) ** 2)
        if len(points) > 2:
            # Account for irregular input cadence, including skipped frames.
            weights *= np.minimum(0.08, np.maximum(0.003, np.gradient(delta_t)))
        off = weights @ r / weights.sum()
        if fails and self.last_off is not None:
            # Keep isolated dropouts from yanking the picture to centre.
            off = 0.58 * self.last_off + 0.42 * off
        self.last_off = off.copy()
        cost.mark("Future tracking", start)
        return target, frame, (off, g, delta)


def portrait(im, center=0.5):
    h, w = im.shape[:2]
    cw = min(w, max(2, round(h * 9 / 16 / 2) * 2))
    ch = min(h, round(cw * 16 / 9 / 2) * 2)
    x = max(0, min(w - cw, int(w * center - cw / 2)))
    y = (h - ch) // 2
    return np.ascontiguousarray(im[y : y + ch, x : x + cw])


class FX:
    def __init__(self):
        self.gain = 1.0
        self.colour = np.ones(3)
        self.prev = None
        self.last = None
        self.center = 0.5
        self.crop = 0
        self.edge = np.zeros((4, 12))
        self.error = ""
        self.ai_info = ""

    def filters(self, im, s, cost):
        h, w = im.shape[:2]
        self.error = ""
        self.ai_info = ""
        if s["original"]:
            self.prev = None
            return im
        t = clock()
        if any(s.get(k) for k in ("white", "props", "vertical", "exposure")):
            small = cv.resize(im, (160, 90), interpolation=cv.INTER_LINEAR)
        if s.get("exposure"):
            lum = cv.cvtColor(small, cv.COLOR_BGR2GRAY)
            goal = np.clip(127 / (lum.mean() + 1), 0.70, 1.55)
            self.gain = 0.88 * self.gain + 0.12 * goal
            im = cv.convertScaleAbs(im, alpha=self.gain)
            t = cost.mark("Exposure", t)
        if s.get("white"):
            means = np.mean(small, axis=(0, 1)) + 1
            self.colour = self.colour * 0.94 + 0.06 * np.clip(
                means.mean() / means, 0.83, 1.2
            )
            im = cv.transform(im, np.diag(self.colour).astype("float32"))
            t = cost.mark("White balance", t)
        if s.get("deblock"):
            # Smooth block boundaries while preserving strong contours.
            soft = cv.bilateralFilter(im, 5, 21, 2.8)
            im = cv.addWeighted(im, 0.4, soft, 0.6, 0)
            t = cost.mark("Deblock", t)
        if s.get("props"):
            gray = cv.cvtColor(small, cv.COLOR_BGR2GRAY)
            corners = np.stack(
                [
                    gray[:12, :25],
                    gray[:12, -25:],
                    gray[::-1][:12, :25],
                    gray[::-1][:12, -25:],
                ]
            )
            centre = np.median(gray[16:72, 35:125])
            dark = (corners < min(75, centre * 0.54)).mean(axis=2)
            self.edge = 0.7 * self.edge + 0.3 * dark
            suspects = np.where((self.edge > 0.32) & (self.edge < 0.98))
            depth = (
                0 if not len(suspects[1]) else min(0.10, (max(suspects[1]) + 1) / 90)
            )
            self.crop = 0.84 * self.crop + 0.16 * depth
            dy = int(h * self.crop)
            dx = int(w * self.crop)
            if dy or dx:
                im = cv.resize(im[dy : h - dy, dx : w - dx], (w, h))
            t = cost.mark("Prop crop", t)
        if s.get("blur"):
            old = self.prev
            self.prev = im
            if old is not None and old.shape == im.shape:
                a = 0.0038 * s["blur"]
                im = cv.addWeighted(im, 1 - a, old, a, 0)
            t = cost.mark("Motion blur", t)
        else:
            self.prev = None
        if s.get("vertical"):
            if self.last is not None:
                diff = cv.absdiff(small, self.last)
                mass = np.maximum(diff.mean(axis=(0, 2)) - 13, 0)
                if mass.sum() > 65:
                    target = np.dot(mass, np.arange(160)) / mass.sum() / 160
                    self.center += np.clip(target - self.center, -0.13, 0.13) * 0.12
                else:
                    self.center += 0.035 * (0.5 - self.center)
            self.last = small
            im = portrait(im, self.center)
            t = cost.mark("Vertical", t)
        self.before = None
        if s.get("liveai"):
            self.before = im
            try:
                mode = s.get("aimode", "Fast")
                if mode == "Auto":
                    mode = (
                        "Restore"
                        if max(im.shape[:2]) >= s.get("ai_target", 3840)
                        else "Fast"
                    )
                self.ai_info = (
                    "Restore 1×"
                    if scale_for(im.shape[1], im.shape[0], mode) == 1
                    else mode + " 2×"
                )
                im = upsample(im, mode, s.get("clarity", 55))
            except Exception as e:
                self.ai_info = ""
                self.error = "AI skipped • " + str(e)[:80]
            t = cost.mark("AI enhancement", t)
        return im
