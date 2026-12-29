"""Receive the TinkerGlass v0.4.0 Screen Cast v5 media protocol.
Implements the public record layout in mods/screencast/bridge/bridge.h.
Does not open a control session or modify the goggles.
"""

import ipaddress, secrets, socket, struct, threading, time
import cv2 as cv
import numpy as np
import av

VERSION = 5
LIMIT = 16 * 1024**2
NETS = tuple(
    ipaddress.ip_network(s)
    for s in (
        "192.168.0.0/16",
        "10.0.0.0/8",
        "172.16.0.0/12",
        "127.0.0.0/8",
        "169.254.0.0/16",
    )
)


def endpoint(host, port):
    try:
        addr = ipaddress.IPv4Address(host.strip())
        port = int(port)
        if not any(addr in n for n in NETS) or not 1 <= port <= 65535:
            raise ValueError()
    except (ValueError, TypeError):
        raise ValueError(
            "Enter the goggles’ private IPv4 address and port (normally 47800)."
        )
    return str(addr), port


def record(tag, data=b""):
    return struct.pack(">I4s", 4 + len(data), tag) + data


class Records:
    def __init__(self, wire, stop, nonce):
        self.wire, self.stop, self.nonce = wire, stop, nonce
        self.buffer = bytearray()
        self.total = 0
        self.synced = False
        self.stamp = time.monotonic()

    def fill(self, n):
        while len(self.buffer) < n:
            if self.stop.is_set():
                raise InterruptedError()
            if time.monotonic() - self.stamp > 9:
                raise RuntimeError(
                    "No video. Check the air unit and start Screen Cast again, then connect within 30 seconds."
                )
            try:
                part = self.wire.recv(65536)
            except TimeoutError:
                continue
            if not part:
                raise RuntimeError("Screen Cast disconnected.")
            self.total += len(part)
            self.buffer.extend(part)

    def next(self):
        if not self.synced:
            # Ignore any data left in the USB pipe from a previous viewer.
            marker = record(b"INFO", bytes(24))[:8]
            while True:
                self.fill(8)
                i = self.buffer.find(marker)
                if i < 0:
                    del self.buffer[:-7]
                    continue
                del self.buffer[:i]
                self.fill(32)
                version, echo = struct.unpack_from(">II", self.buffer, 8)
                if echo != self.nonce:
                    del self.buffer[:8]
                    continue
                if version != VERSION:
                    raise RuntimeError(
                        f"Screen Cast protocol {version} detected. This build supports v5."
                    )
                self.synced = True
                break
        self.fill(8)
        n, tag = struct.unpack_from(">I4s", self.buffer, 0)
        if not 4 <= n <= LIMIT:
            raise RuntimeError("Invalid Screen Cast record length.")
        self.fill(4 + n)
        body = bytes(self.buffer[8 : 4 + n])
        del self.buffer[: 4 + n]
        return tag, body


class Receiver:
    def __init__(self, options, stop=None):
        self.options = options
        self.stop = stop or threading.Event()
        self.info = "Screen Cast • connecting"
        self.nbytes = self.drops = self.errors = self.missing = 0
        self.width = self.height = 0
        self.device_ts = None
        self._wall_offset = None
        self._previous_ts = None
        self._previous_wall = None
        self.fps = 0
        self.transport = "Wi-Fi" if options["wifi"] else "USB"

    def close(self):
        self.stop.set()

    def connect(self):
        if self.options["wifi"]:
            addr = endpoint(
                self.options.get("host", "192.168.4.1"), self.options.get("port", 47800)
            )
            try:
                s = socket.create_connection(addr, timeout=2)
            except OSError as e:
                raise RuntimeError(
                    "Cannot reach Screen Cast. Join the same Wi-Fi and turn on Network before Screen Cast. Check the address."
                ) from e
            s.settimeout(0.35)
            s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            return s
        from cast_usb import VideoUSB

        return VideoUSB()

    def capture_time(self, now):
        # Map the source clock once. A burst of TCP or USB reads should not
        # appear to the motion estimator as a burst of camera movements.
        pts = self.device_ts
        if pts is None:
            return now
        if (
            self._previous_ts is None
            or not 0 < pts - self._previous_ts < 0.5
            or abs(now - pts - self._wall_offset) > 0.45
        ):
            self._wall_offset = now - pts
        else:
            self._wall_offset = min(now - pts, self._wall_offset + 0.00005)
        stamp = min(now, pts + self._wall_offset)
        if self._previous_wall is not None:
            stamp = min(now, max(self._previous_wall + 0.0001, stamp))
        self._previous_wall = stamp
        self._previous_ts = pts
        return stamp

    def frames(self):
        clean = self.options["clean"]
        fmt = 2 if clean else 1
        scale = (4 if self.options["wifi"] else 2) if clean else 0
        nonce = secrets.randbits(32)
        wire = self.connect()
        read = Records(wire, self.stop, nonce)
        last = None
        decoder = None
        if not clean:
            decoder = av.CodecContext.create("h264", "r")
            decoder.thread_count = 2
            decoder.thread_type = "SLICE"
        ping = time.monotonic()
        try:
            wire.sendall(
                record(
                    b"HELO",
                    struct.pack(">5I", VERSION, nonce, fmt, scale, 30 if clean else 0),
                )
            )
            while not self.stop.is_set():
                tag, body = read.next()
                self.nbytes = read.total
                if tag == b"INFO":
                    if len(body) != 24:
                        raise RuntimeError("Invalid Screen Cast header.")
                    v, e, w, h, f, kind = struct.unpack(">6I", body)
                    if (v, e, kind) != (VERSION, nonce, fmt) or not (
                        2 <= w <= 4096 and 2 <= h <= 2160 and not w % 2 and not h % 2
                    ):
                        raise RuntimeError("Unsupported Screen Cast stream.")
                    self.width, self.height, self.fps = w, h, f
                    self.info = f"Screen Cast {self.transport} • " + (
                        "NV12 clean" if clean else "H.264 + OSD"
                    )
                elif tag == b"DONE":
                    raise RuntimeError(
                        "Screen Cast ended • " + body[:180].decode("utf8", "replace")
                    )
                elif tag == b"STAT" and len(body) == 52:
                    self.drops += struct.unpack_from(">I", body, 20)[0]
                elif tag == b"FRAM":
                    if len(body) <= 12:
                        raise RuntimeError("Incomplete Screen Cast picture.")
                    pts, seq = struct.unpack_from(">QI", body)
                    if last is not None and seq != ((last + 1) & 0xFFFFFFFF):
                        self.missing += 1
                    last = seq
                    self.device_ts = pts / 1e6
                    data = memoryview(body)[12:]
                    if clean:
                        if len(data) != w * h * 3 // 2:
                            raise RuntimeError("Unexpected raw picture size.")
                        pixels = np.frombuffer(data, dtype=np.uint8).reshape(
                            h * 3 // 2, w
                        )
                        image = cv.cvtColor(pixels, cv.COLOR_YUV2BGR_NV12)
                        read.stamp = time.monotonic()
                        yield image
                    else:
                        try:
                            decoded = decoder.decode(av.Packet(data))
                        except av.error.InvalidDataError:
                            self.errors += 1
                            continue
                        for frame in decoded:
                            if frame.width > 4096 or frame.height > 2160:
                                raise RuntimeError("Unexpected H.264 size.")
                            read.stamp = time.monotonic()
                            yield frame.to_ndarray(format="bgr24")
                if time.monotonic() - ping > 2:
                    ping = time.monotonic()
                    wire.sendall(record(b"PING", struct.pack(">Q", int(ping * 1e6))))
        finally:
            if read.synced:
                try:
                    wire.sendall(record(b"QUIT"))
                except OSError:
                    pass
            wire.close()
