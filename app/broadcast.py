"""Local programme outputs. Network serving starts only on a selected private IPv4 address."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from collections import deque
import pacing
import secrets, ipaddress, socket, queue, threading, math, time
from PIL import Image
import numpy as np
import cv2 as cv
from video import clock, put_latest


def fit(im, w, h):
    H, W = im.shape[:2]
    if (h, w) == (H, W):
        return im
    r = min(w / W, h / H)
    a = max(1, round(W * r))
    b = max(1, round(H * r))
    small = cv.resize(im, (a, b))
    if (w, h) == (a, b):
        return small
    out = np.zeros((h, w, 3), np.uint8)
    x = (w - a) // 2
    y = (h - b) // 2
    out[y : y + b, x : x + a] = small
    return out


def load_badge(path):
    with Image.open(path) as img:
        if img.width * img.height > 16000000:
            raise ValueError("Use a logo under 16 MP.")
        img.thumbnail((1200, 600))
        return cv.cvtColor(np.asarray(img.convert("RGBA")), cv.COLOR_RGBA2BGRA)


class Watermark:
    def __init__(self):
        self.key = None

    def add(self, im, brand, logo, corner, power):
        if not power:
            return im
        h, w = im.shape[:2]
        pad = max(5, int(min(w, h) * 0.04))
        key = (brand, id(logo), w, h, power)
        if key != self.key:
            self.key = key
            if logo is None:
                text = brand or "DRIFT"
                k = max(0.36, w / 1960)
                size = cv.getTextSize(text, cv.FONT_HERSHEY_DUPLEX, k, 1)[0]
                k *= min(1, w * 0.25 / max(1, size[0]))
                W, H = cv.getTextSize(text, cv.FONT_HERSHEY_DUPLEX, k, 1)[0]
                s = np.zeros((2 * H + 12, W + 22, 4), np.uint8)
                s[:] = (14, 14, 14, 152)
                cv.putText(
                    s,
                    text,
                    (10, H + 4 + H // 3),
                    cv.FONT_HERSHEY_DUPLEX,
                    k,
                    (245, 245, 245, 255),
                    max(1, round(k * 1.6)),
                    cv.LINE_AA,
                )
            else:
                r = min(0.17 * w / logo.shape[1], 0.105 * h / logo.shape[0])
                s = cv.resize(
                    logo,
                    (
                        max(1, round(logo.shape[1] * r)),
                        max(1, round(logo.shape[0] * r)),
                    ),
                    interpolation=cv.INTER_AREA,
                )
            self.alpha = s[:, :, 3:4].astype(np.float32) * (power / 25500)
            self.rgb = s[:, :, :3] * self.alpha
        H, W = self.rgb.shape[:2]
        if H + 2 * pad >= h or W + 2 * pad >= w:
            return im
        x = pad if "left" in corner else w - pad - W
        y = pad if "Top" in corner else h - pad - H
        im = im.copy()
        part = im[y : y + H, x : x + W]
        part[:] = part * (1 - self.alpha) + self.rgb
        return im


def slate(brand, logo=None, lost=False, intro=False):
    im = np.zeros((720, 1280, 3), np.uint8)
    im[:] = (23, 21, 18)
    for i in range(-720, 1280, 60):
        cv.line(im, (i, 0), (i + 720, 720), (30, 28, 25))

    def center(t, y, size, color):
        f = cv.FONT_HERSHEY_DUPLEX
        k = min(size, 1100 / max(1, cv.getTextSize(t, f, 1, 2)[0][0]))
        width = cv.getTextSize(t, f, k, 2)[0][0]
        cv.putText(im, t, ((1280 - width) // 2, y), f, k, color, 2, cv.LINE_AA)

    if logo is not None:
        k = min(520 / logo.shape[1], 145 / logo.shape[0])
        s = cv.resize(logo, None, fx=k, fy=k, interpolation=cv.INTER_AREA)
        h, w = s.shape[:2]
        x = 640 - w // 2
        y = 318 - h // 2
        a = s[:, :, 3:4] / 255
        im[y : y + h, x : x + w] = s[:, :, :3] * a + im[y : y + h, x : x + w] * (1 - a)
    else:
        center(brand or "DRIFT", 343, 2.45, (248, 245, 240))
    cv.line(im, (590, 401), (690, 401), (193, 235, 108), 5)
    center(
        (
            "SIGNAL LOST    /    RECONNECTING"
            if lost
            else ("FPV    /    LIVE" if intro else "STANDBY    /    FPV LIVE")
        ),
        470,
        0.78,
        (206, 199, 190),
    )
    return im


def thread(fn, *args):
    t = threading.Thread(target=fn, args=args, daemon=True)
    t.start()
    return t


class Replay:
    def __init__(self, limit=160 * 1024**2):
        self.limit = limit
        self.buf = deque()
        self.used = 0
        self.q = queue.Queue(5)
        self.grid = pacing.Grid(60)
        self.lock = threading.Lock()
        self.last = -1.0
        self.stop = threading.Event()
        self.worker = thread(self.encode)
        self.speed = 1.0
        self.playing = None
        self.pos = 0
        self.error = ""

    def push(self, t, im):
        if not self.grid.accepts(t, 0.004):
            return
        self.last = t
        put_latest(self.q, (t, im))

    def encode(self):
        while not self.stop.is_set():
            try:
                t, im = self.q.get(timeout=0.12)
            except queue.Empty:
                continue
            try:
                stamp = clock()
                h, w = im.shape[:2]
                r = min(1.0, 1280 / w, 720 / h)
                if r < 1:
                    im = cv.resize(im, None, fx=r, fy=r)
                ok, data = cv.imencode(".jpg", im, [cv.IMWRITE_JPEG_QUALITY, 83])
                self.cost = (clock() - stamp) * 1000
                if ok:
                    self.append(t, data)
            except Exception as e:
                self.error = str(e)

    def append(self, t, data):
        with self.lock:
            self.buf.append((t, data))
            self.used += data.nbytes
            while self.buf and (t - self.buf[0][0] > 30 or self.used > self.limit):
                self.used -= self.buf.popleft()[1].nbytes

    def duration(self):
        with self.lock:
            return self.buf[-1][0] - self.buf[0][0] if self.buf else 0

    def play(self, seconds):
        with self.lock:
            if not self.buf:
                return
            last = self.buf[-1][0]
            self.playing = [v for v in self.buf if last - v[0] <= seconds]
        self.start = clock()
        self.pos = 0

    def next(self, t):
        if not self.playing:
            return
        seq = self.playing
        target = (t - self.start) * self.speed + seq[0][0]
        if target > seq[-1][0] + 0.05:
            self.playing = None
            return
        if self.pos >= len(seq) or target < seq[self.pos][0]:
            return
        while self.pos < len(seq) - 1 and seq[self.pos + 1][0] <= target:
            self.pos += 1
        frame = cv.imdecode(seq[self.pos][1], cv.IMREAD_COLOR)
        self.pos += 1
        if frame is None:
            return
        cv.rectangle(frame, (16, 16), (117, 45), (27, 26, 24), -1)
        cv.putText(
            frame,
            "REPLAY",
            (28, 37),
            cv.FONT_HERSHEY_DUPLEX,
            0.6,
            (58, 150, 254),
            1,
            cv.LINE_AA,
        )
        return frame

    def close(self):
        self.stop.set()
        self.worker.join(0.5)
        self.playing = None
        with self.lock:
            self.buf.clear()
            self.used = 0


def private(addr):
    return any(
        ipaddress.ip_address(addr) in ipaddress.ip_network(n)
        for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
    ) and not addr.startswith("192.168.60.")


def networks():
    import usb_windows

    try:
        ips = [
            ip
            for a in usb_windows.interfaces()
            if a.up
            for ip, prefix, dad in a.ipv4
            if dad == 4
        ]
    except Exception:
        try:
            ips = socket.gethostbyname_ex(socket.gethostname())[2]
        except Exception:
            ips = []
    return sorted({ip for ip in ips if private(ip)})


from tvlink import PAGE, VideoLink


class Viewer(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def response(self, typ, data=None):
        self.send_response(200)
        self.send_header("Content-Type", typ)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        if data is not None:
            self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if data is not None:
            self.wfile.write(data)

    def do_GET(self):
        owner = self.server.owner
        path = self.path.split("?")[0]
        if path == owner.path:
            return self.response("text/html; charset=utf-8", PAGE)
        if path not in (
            owner.path + "/stream",
            owner.path + "/frame",
            owner.path + "/live.mp4",
        ):
            return self.send_error(404)
        if not owner.slots.acquire(False):
            return self.send_error(503)
        jpeg = not path.endswith("/live.mp4")
        try:
            self.connection.settimeout(3)
            self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            if not jpeg:
                return owner.avc.serve(self)
            owner.jpeg_until = clock() + 2
            owner.need_jpeg.set()
            single = path.endswith("/frame")
            if not single:
                self.response("multipart/x-mixed-replace; boundary=drift")
            prev = -1
            while not owner.stop.is_set():
                owner.jpeg_until = clock() + 2
                with owner.cond:
                    owner.cond.wait_for(
                        lambda: owner.seq != prev or owner.stop.is_set(), timeout=1
                    )
                    data = owner.data
                    prev = owner.seq
                if owner.stop.is_set():
                    return
                if not data:
                    continue
                if single:
                    return self.response("image/jpeg", data)
                self.wfile.write(
                    b"--drift\r\nContent-Type: image/jpeg\r\nContent-Length: "
                    + str(len(data)).encode()
                    + b"\r\n\r\n"
                    + data
                    + b"\r\n"
                )
        except (TimeoutError, ConnectionError, OSError):
            pass
        finally:
            owner.slots.release()


class Lan:
    def __init__(self, address, quality="720p"):
        if address != "127.0.0.1" and not private(address):
            raise ValueError("Select your home network.")
        self.stop = threading.Event()
        self.q = queue.Queue(1)
        self.cond = threading.Condition()
        self.slots = threading.BoundedSemaphore(4)
        self.data = b""
        self.seq = 0
        self.last = -1
        self.width = 1920 if quality == "1080p" else 1280
        self.jpeg_until = 0
        self.need_jpeg = threading.Event()
        self.avc = VideoLink(self)
        self.path = "/" + secrets.token_urlsafe(12)
        self.server = ThreadingHTTPServer((address, 0), Viewer)
        self.server.owner = self
        self.error = ""
        self.url = f"http://{address}:{self.server.server_port}" + self.path
        self.host = thread(self.server.serve_forever, 0.05)
        self.worker = thread(self.run)

    def push(self, im):
        now = clock()
        self.avc.submit(now, im)
        if now >= self.last:
            self.last = max(now + 0.004, self.last + 1 / 30)
            if now < self.jpeg_until:
                put_latest(self.q, im)

    def run(self):
        while not self.stop.is_set():
            try:
                im = self.q.get(timeout=0.085)
            except queue.Empty:
                if not self.need_jpeg.is_set() or self.avc.latest is None:
                    continue
                im = self.avc.latest
            self.need_jpeg.clear()
            if clock() > self.jpeg_until:
                continue
            try:
                stamp = clock()
                h, w = im.shape[:2]
                r = min(1.0, self.width / w, self.width * 9 / (16 * h))
                if r < 1:
                    im = cv.resize(im, None, fx=r, fy=r)
                ok, data = cv.imencode(".jpg", im, [cv.IMWRITE_JPEG_QUALITY, 82])
                self.cost = (clock() - stamp) * 1000
                if ok:
                    with self.cond:
                        self.data = data.tobytes()
                        self.seq += 1
                        self.cond.notify_all()
            except Exception as ex:
                self.error = str(ex)
                return

    def close(self):
        self.stop.set()
        with self.cond:
            self.cond.notify_all()
        self.avc.close()
        self.server.shutdown()
        self.server.server_close()
        self.worker.join(0.5)


class Webcam:
    def __init__(self, quality="720p"):
        self.w = 1920 if quality == "1080p" else 1280
        self.h = self.w * 9 // 16
        self.stop = threading.Event()
        self.error = ""
        self.info = "Starting…"
        self.frame = None
        self.worker = thread(self.run)

    def push(self, im):
        self.frame = im

    def run(self):
        try:
            import pyvirtualcam as cam

            with cam.Camera(
                width=self.w, height=self.h, fps=30, fmt=cam.PixelFormat.BGR
            ) as device:
                self.info = device.device
                last = None
                while not self.stop.is_set():
                    frame = self.frame
                    if frame is None:
                        self.stop.wait(0.02)
                        continue
                    stamp = clock()
                    if frame is not last:
                        target = fit(frame, self.w, self.h)
                        last = frame
                    device.send(target)
                    self.cost = (clock() - stamp) * 1000
                    device.sleep_until_next_frame()
        except Exception as e:
            self.error = str(e) or type(e).__name__

    def close(self):
        self.stop.set()
        self.worker.join(1)
