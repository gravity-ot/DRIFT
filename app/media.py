"""Capture, timed local and RTMP encoders, and non-destructive export."""

import os, sys, subprocess as sp, time, threading, datetime, queue, math, re, shutil
from collections import deque
from pathlib import Path
from fractions import Fraction
import numpy as np
import cv2 as cv
import av
import vision
from broadcast import fit, thread
from video import clock, put_latest

ROOT = Path(__file__).resolve().parent.parent
WIN = sys.platform == "win32"
FF = str(ROOT / "tools/ffmpeg.exe") if WIN else "ffmpeg"
FLAGS = getattr(sp, "CREATE_NO_WINDOW", 0)


def spawn(args, **kw):
    return sp.Popen(
        [FF, "-nostdin", "-hide_banner", "-loglevel", "error", *map(str, args)],
        creationflags=FLAGS,
        **kw,
    )


def new_path(folder, tag, dated=True):
    t = datetime.datetime.now()
    target = Path(folder) / (t.strftime("%Y-%m-%d") if dated else "")
    target.mkdir(parents=True, exist_ok=True)
    return target / (tag + "-" + t.strftime("%Y%m%d-%H%M%S-%f") + ".mp4")


def cameras():
    if not WIN:
        return []
    p = sp.run(
        [FF, "-hide_banner", "-list_devices", "true", "-f", "dshow", "-i", "dummy"],
        capture_output=True,
        timeout=9,
        creationflags=FLAGS,
    )
    return re.findall(r'"(.+?)"\s+\(video\)', p.stderr.decode(errors="replace"))


def microphones():
    import sounddevice as sd

    return [
        (i, d["name"])
        for i, d in enumerate(sd.query_devices())
        if d["max_input_channels"] > 0
    ]


class Mic:
    def __init__(self):
        self.buf = deque(maxlen=1800)
        self.mutex = threading.Lock()
        self.stream = None
        self.level = 0.0
        self.gain = 1.0
        self.delay = 0.0
        self.started = 0.0

    def start(self, device=None):
        import sounddevice as sd

        self.close()
        stream = sd.RawInputStream(
            samplerate=48000,
            channels=1,
            dtype="int16",
            blocksize=960,
            device=device,
            callback=self.callback,
        )
        stream.start()
        self.stream = stream
        self.delay = 1000 * stream.latency
        self.started = clock()

    def callback(self, data, n, timing, status):
        self.append(clock(), bytes(data))

    def append(self, now, data):
        samples = np.frombuffer(data, dtype=np.int16)
        self.level = min(
            1.0, float(np.max(np.abs(samples.astype("float32")))) * self.gain / 32768
        )
        with self.mutex:
            self.buf.append((now, data))

    def samples(self, end, n):
        # Copy contiguous PCM backwards from the sample closest to the frame end.
        r = np.zeros(n, np.int16)
        with self.mutex:
            items = list(self.buf)
        if not items:
            return r
        pos = n - min(n, max(0, round((end - items[-1][0]) * 48000)))
        for t, data in reversed(items):
            if pos <= 0:
                break
            if t - 0.02 >= end:
                continue
            vals = np.frombuffer(data, dtype=np.int16)
            skip = max(0, round((t - end) * 48000))
            if skip >= len(vals):
                continue
            use = min(pos, len(vals) - skip)
            r[pos - use : pos] = vals[len(vals) - skip - use : len(vals) - skip]
            pos -= use
        return np.clip(r.astype("float32") * self.gain, -32768, 32767).astype("int16")

    def freeze(self):
        result = Mic()
        with self.mutex:
            result.buf = deque(self.buf)
        result.gain = self.gain
        return result

    def close(self):
        if self.stream is not None:
            self.stream.stop()
            self.stream.close()
            self.stream = None
        self.level = 0
        with self.mutex:
            self.buf.clear()


def encname(codec, backend):
    h = codec == "H.265"
    if backend == "CPU":
        return "libx265" if h else "libx264"
    return ("hevc" if h else "h264") + "_" + backend.lower()


def codecargs(enc, rate, fps):
    args = ["-c:v", enc, "-b:v", f"{rate}k", "-pix_fmt", "yuv420p", "-g", str(2 * fps)]
    if enc == "libx264":
        args += ["-preset", "veryfast", "-threads", "4"]
    if enc == "libx265":
        args += [
            "-preset",
            "ultrafast",
            "-x265-params",
            "pools=3:frame-threads=2:log-level=error",
        ]
    if "265" in enc or "hevc" in enc:
        args += ["-tag:v", "hvc1"]
    return args


def choose(codec, backend, w, h, fps):
    if backend == "CPU":
        return encname(codec, "CPU")
    for name in (["NVENC", "QSV", "AMF"] if backend == "Auto" else [backend]):
        enc = encname(codec, name)
        try:
            p = spawn(
                [
                    "-f",
                    "lavfi",
                    "-i",
                    f"color=s={w}x{h}:r={fps}",
                    "-frames:v",
                    "2",
                    "-pix_fmt",
                    "yuv420p",
                    "-c:v",
                    enc,
                    "-f",
                    "null",
                    "-",
                ],
                stdout=sp.DEVNULL,
                stderr=sp.DEVNULL,
            )
            try:
                if p.wait(5) == 0:
                    return enc
            except sp.TimeoutExpired:
                p.kill()
                p.wait()
        except OSError:
            pass
    return encname(codec, "CPU")


def muxframe(stream, arr, index, audio=False):
    if audio:
        f = av.AudioFrame.from_ndarray(arr.reshape(1, -1), format="s16", layout="mono")
        f.pts = index
        f.sample_rate = 48000
    else:
        f = av.VideoFrame.from_ndarray(arr, format=stream.pix_fmt)
        f.pts = index
    return stream.encode(f)


class Encode:
    """One local MP4 or a single explicit streaming session."""

    def __init__(self, path, codec, backend, kbps, fps, mic=None, url=None, size=None):
        self.path = path
        self.codec = codec
        self.backend = backend
        self.kbps = kbps
        self.fps = fps
        self.mic = mic
        self.url = url
        self.size = size
        self.done = threading.Event()
        self.q = queue.Queue(4)
        self.error = ""
        self.encoder = "Starting"
        self.process = None
        self.frames = 0
        self.elapsed = 0.0
        self.count = 0
        self.work = thread(self.run)

    def push(self, ts, im):
        if not self.done.is_set():
            put_latest(self.q, (ts, im))

    def run(self):
        try:
            self.write()
        except Exception as ex:
            self.error = (
                "Stream stopped. Check server, stream key and network."
                if self.url
                else str(ex) or "Recording failed."
            )
        finally:
            if self.process and self.process.poll() is None:
                self.process.kill()
                self.process.wait()

    def write(self):
        while True:
            try:
                t0, first = self.q.get(timeout=0.15)
                break
            except queue.Empty:
                if self.done.is_set():
                    return
        w, h = self.size or (first.shape[1] // 2 * 2, first.shape[0] // 2 * 2)
        fps = self.fps
        audio = bool(self.mic or self.url)
        self.encoder = choose(self.codec, self.backend, w, h, fps)
        args = (
            ["-f", "nut", "-probesize", "64", "-analyzeduration", "0"]
            if audio
            else ["-f", "rawvideo", "-s", f"{w}x{h}", "-pix_fmt", "yuv420p", "-r", fps]
        )
        args += ["-i", "pipe:0", *codecargs(self.encoder, self.kbps, fps)]
        if self.encoder == "libx264":
            args[args.index("veryfast")] = "ultrafast"
            args[args.index("-threads") + 1] = "3"

        if audio:
            args += ["-c:a", "aac", "-b:a", "128k"]
        if self.url:
            args += [
                "-maxrate",
                f"{self.kbps}k",
                "-bufsize",
                f"{2*self.kbps}k",
                "-bf",
                "0",
            ]
            if self.encoder == "libx264":
                args += ["-tune", "zerolatency"]
            args += ["-f", "flv", "-flvflags", "no_duration_filesize", self.url]
        else:
            args += ["-movflags", "+faststart", "-n", self.path]
        self.process = p = spawn(
            args, stdin=sp.PIPE, stderr=sp.DEVNULL, stdout=sp.DEVNULL
        )
        count = 0
        block = 48000 // fps
        from contextlib import nullcontext

        with av.open(p.stdin, "w", format="nut") if audio else nullcontext() as mux:
            if audio:
                vs = mux.add_stream("rawvideo", rate=fps)
                vs.width = w
                vs.height = h
                vs.pix_fmt = "yuv420p"
                aud = mux.add_stream("pcm_s16le", rate=48000)
                aud.layout = "mono"
            current = first
            ts = t0
            while True:
                started = clock()
                newidx = max(0, round((ts - t0) * fps))
                if newidx - count > fps * 3 and self.url:
                    raise RuntimeError("Network encoder too slow")
                if newidx >= count:
                    frame = cv.cvtColor(fit(current, w, h), cv.COLOR_BGR2YUV_I420)
                    batch = count
                    while count <= newidx:
                        if not audio:
                            p.stdin.write(memoryview(frame))
                        else:
                            mux.mux(muxframe(vs, frame, count))
                            vals = (
                                self.mic.samples(t0 + count / fps, block)
                                if self.mic
                                else np.zeros(block, np.int16)
                            )
                            mux.mux(muxframe(aud, vals, count * block, True))
                        count += 1
                    self.frames = count
                    self.elapsed = (clock() - started) * 1000 / max(1, count - batch)
                while True:
                    try:
                        ts, current = self.q.get(timeout=0.045)
                        break
                    except queue.Empty:
                        if self.done.is_set():
                            current = None
                            break
                        if p.poll() is not None:
                            raise RuntimeError("Encoder exited")
                        if self.url and clock() - ts > 0.045:
                            ts = clock()
                            break
                if current is None:
                    break
            if audio:
                mux.mux(vs.encode())
                mux.mux(aud.encode())
        p.stdin.close()
        if p.wait(15) != 0:
            raise RuntimeError(
                "Encoder failed. Check available space or select CPU H.264."
            )

    def finish(self):
        self.done.set()
        self.work.join(15)
        if self.work.is_alive():
            if self.process:
                self.process.kill()
            self.work.join(3)
            return "Encoder timed out. Check the output file."
        return self.error


class Cut:
    """Asynchronous jobs for the clip editor and replay saver."""

    def __init__(self):
        self.percent = 0
        self.error = ""
        self.result = None
        self.done = False
        self.cancel = False
        self.ai_ms = None
        self.seconds = 0
        self.frames = 0

    def run(self, func, *args):
        def do():
            start = clock()
            try:
                self.result = func(self, *args)
            except Exception as e:
                self.error = str(e)[:360]
            self.seconds = clock() - start
            self.done = True

        self.work = thread(do)
        return self


def save_replay(job, seq, path, mic):
    first = cv.imdecode(seq[0][1], 1)
    if first is None:
        raise ValueError("Cannot decode this replay.")
    h, w = first.shape[:2]
    w = w // 2 * 2
    h = h // 2 * 2
    t0 = seq[0][0]
    span = seq[-1][0] - t0
    measured = (len(seq) - 1) / span if span > 0 else 30
    fps = min((24, 25, 30, 50, 60), key=lambda r: abs(r - measured))
    block = 48000 // fps
    length = max(1, round(span * fps) + 1)
    tmp = path.with_suffix(".part.mp4")
    p = spawn(
        [
            "-f",
            "nut",
            "-i",
            "pipe:0",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-preset",
            "veryfast",
            "-crf",
            "17",
            "-threads",
            "3",
            "-c:a",
            "aac",
            "-movflags",
            "+faststart",
            "-n",
            tmp,
        ],
        stdin=sp.PIPE,
        stderr=sp.DEVNULL,
    )
    try:
        with av.open(p.stdin, "w", format="nut") as mux:
            stream = mux.add_stream("rawvideo", rate=fps)
            stream.width = w
            stream.height = h
            stream.pix_fmt = "bgr24"
            if mic is not None:
                aud = mux.add_stream("pcm_s16le", rate=48000)
                aud.layout = "mono"
            pos = 0
            for k in range(length):
                if job.cancel:
                    raise RuntimeError("Cancelled")
                ts = t0 + k / fps
                while pos < len(seq) - 1 and (seq[pos][0] + seq[pos + 1][0]) / 2 <= ts:
                    pos += 1
                img = fit(cv.imdecode(seq[pos][1], 1), w, h)
                mux.mux(muxframe(stream, img, k))
                if mic is not None:
                    mux.mux(muxframe(aud, mic.samples(ts, block), k * block, True))
                job.percent = 100 * (k + 1) / length
        p.stdin.close()
        if p.wait(15):
            raise RuntimeError("Could not save replay")
        tmp.rename(path)
        return path
    finally:
        if p.poll() is None:
            p.kill()
            p.wait()
        tmp.unlink(missing_ok=True)


def inspect_clip(path):
    with av.open(str(path)) as f:
        v = f.streams.video[0]
        length = float(
            v.duration * v.time_base if v.duration else (f.duration or 0) / 1e6
        )
        if length <= 0:
            raise ValueError("Video duration unavailable.")
        return (
            length,
            v.width,
            v.height,
            float(v.average_rate or 30),
            bool(f.streams.audio),
        )


def tempo(speed):
    params = []
    while speed < 0.5:
        params.append("atempo=0.5")
        speed *= 2
    while speed > 2:
        params.append("atempo=2")
        speed /= 2
    return ",".join(params + [f"atempo={speed:.6g}"])


def afilter(speed, volume):
    return f"volume={volume/100:.4f}," + tempo(speed)


def export(
    job, path, dest, start, end, speed, volume, ai, vertical, codec, backend, rate
):
    length, W, H, fps, audio = inspect_clip(path)
    if not 0 <= start < end <= length + 0.01:
        raise ValueError("Invalid in/out points")
    if Path(dest).exists():
        raise ValueError("Choose a new filename. The original is protected.")
    fps = max(1, min(60, round(fps)))
    duration = (end - start) / speed
    use_audio = audio and volume > 0
    filt = []
    w = W // 2 * 2
    h = H // 2 * 2
    if vertical:
        w = min(w, round(h * 9 / 16 / 2) * 2)
        h = min(h, round(w * 16 / 9 / 2) * 2)
    filt.append(f"crop={w}:{h}")
    filt += ["setpts=(PTS-STARTPTS)/" + str(speed), f"fps={fps}"]
    sel = ["-ss", start, "-t", end - start, "-noautorotate", "-i", path]
    tmp = Path(dest).with_suffix(".part.mp4")
    if tmp.exists():
        raise ValueError("Temporary filename already exists.")
    dec = enc = None
    try:
        if ai != "Off":
            factor = vision.scale_for(w, h, ai)
            engine = choose(codec, backend, w * factor, h * factor, fps)
            args = [
                "-f",
                "rawvideo",
                "-pix_fmt",
                "bgr24",
                "-s",
                f"{factor*w}x{factor*h}",
                "-r",
                fps,
                "-i",
                "pipe:0",
            ]
            if use_audio:
                args += sel
            dec = spawn(
                sel
                + [
                    "-vf",
                    ",".join(filt),
                    "-an",
                    "-pix_fmt",
                    "bgr24",
                    "-f",
                    "rawvideo",
                    "pipe:1",
                ],
                stdout=sp.PIPE,
                stderr=sp.DEVNULL,
            )
        else:
            engine = choose(codec, backend, w, h, fps)
            args = sel + ["-vf", ",".join(filt)]
        args += ["-map", "0:v:0"]
        if use_audio:
            args += [
                "-map",
                ("0" if ai == "Off" else "1") + ":a:0",
                "-af",
                afilter(speed, volume) + ",apad",
                "-c:a",
                "aac",
                "-b:a",
                "160k",
            ]
        else:
            args += ["-an"]
        args += codecargs(engine, rate, fps) + [
            "-t",
            duration,
            "-movflags",
            "+faststart",
            "-n",
            tmp,
        ]
        if dec is not None:
            enc = spawn(args, stdin=sp.PIPE, stderr=sp.DEVNULL)
            while not job.cancel:
                data = dec.stdout.read(w * h * 3)
                if not data:
                    break
                if len(data) != w * h * 3:
                    raise ValueError("Incomplete video frame")
                t = clock()
                up = vision.upsample(np.frombuffer(data, np.uint8).reshape(h, w, 3), ai)
                job.frames += 1
                job.ai_ms = (
                    (job.ai_ms or 0) * (job.frames - 1) + (clock() - t) * 1000
                ) / job.frames
                enc.stdin.write(memoryview(up))
                job.percent = min(99, 100 * job.frames / fps / duration)
            enc.stdin.close()
            if not job.cancel and dec.wait(12) != 0:
                raise RuntimeError("Source video decode failed")
        else:
            enc = spawn(
                ["-progress", "pipe:1", *args], stdout=sp.PIPE, stderr=sp.DEVNULL
            )
            for line in enc.stdout:
                if job.cancel:
                    break
                if line.startswith(b"out_time_us="):
                    try:
                        job.percent = min(
                            99, float(line.split(b"=")[1]) / 1e4 / duration
                        )
                    except ValueError:
                        pass
        if job.cancel:
            raise RuntimeError("Export cancelled")
        if enc.wait(30) or not tmp.exists() or not tmp.stat().st_size:
            raise RuntimeError("Export failed. Try CPU H.264 and verify disk space.")
        inspect_clip(tmp)
        tmp.rename(dest)
        job.percent = 100
        return Path(dest)
    finally:
        for proc in [enc, dec]:
            if proc and proc.poll() is None:
                proc.kill()
                proc.wait()
        tmp.unlink(missing_ok=True)


class InputCamera:
    def __init__(self, name):
        self.name = name
        self.error = ""
        self.frame = None
        self.last = 0
        self.p = None
        self.end = False
        self.worker = thread(self.run)

    def run(self):
        try:
            p = self.p = spawn(
                [
                    "-f",
                    "dshow",
                    "-i",
                    "video=" + self.name,
                    "-an",
                    "-vf",
                    "scale=1280:720:force_original_aspect_ratio=decrease,pad=1280:720:(ow-iw)/2:(oh-ih)/2",
                    "-pix_fmt",
                    "bgr24",
                    "-f",
                    "rawvideo",
                    "pipe:1",
                ],
                stdout=sp.PIPE,
                stderr=sp.DEVNULL,
            )
            while not self.end:
                raw = p.stdout.read(1280 * 720 * 3)
                if len(raw) != 1280 * 720 * 3:
                    break
                self.frame = np.frombuffer(raw, np.uint8).reshape(720, 1280, 3)
                self.last = clock()
            if not self.end:
                self.error = "Camera unavailable. Close other camera apps and check camera permissions."
        except Exception as ex:
            self.error = str(ex)
        finally:
            if self.p and self.p.poll() is None:
                self.p.kill()
                self.p.wait()

    def close(self):
        self.end = True
        if self.p and self.p.poll() is None:
            self.p.kill()
        self.worker.join(0.7)


def prepare_copy(job, path, folder, dated):
    """Make a lightweight, constant-rate file when source decoding is the limit."""
    import pacing
    from video import work_size

    length, w, h, source, audio = inspect_clip(path)
    fps = Fraction(pacing.output_rate(source, 30)).limit_denominator(1001)
    w, h = work_size(w, h, {"worksize": "720p"})
    w, h = max(2, w // 2 * 2), max(2, h // 2 * 2)
    dest = new_path(folder, "Smooth", dated)
    tmp = dest.with_suffix(".part.mp4")
    args = [
        "-progress",
        "pipe:1",
        "-i",
        path,
        "-map",
        "0:v:0",
        "-map",
        "0:a:0?",
        "-vf",
        f"fps={fps},scale={w}:{h}:flags=lanczos,setsar=1",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "16",
        "-pix_fmt",
        "yuv420p",
        "-threads",
        "4",
        "-c:a",
        "aac",
        "-b:a",
        "160k",
        "-movflags",
        "+faststart",
        "-n",
        tmp,
    ]
    proc = None
    try:
        proc = spawn(args, stdout=sp.PIPE, stderr=sp.DEVNULL)
        for line in proc.stdout:
            if job.cancel:
                raise RuntimeError("Cancelled")
            if line.startswith(b"out_time_us="):
                value = line.split(b"=")[1].strip()
                if value.isdigit():
                    job.percent = min(99, int(value) / 1e4 / length)
        if job.cancel:
            raise RuntimeError("Cancelled")
        if proc.wait(30):
            raise RuntimeError(
                "Could not prepare clip. Check drive space and source file."
            )
        inspect_clip(tmp)
        tmp.rename(dest)
        job.percent = 100
        return dest
    finally:
        if proc and proc.poll() is None:
            proc.kill()
            proc.wait()
        tmp.unlink(missing_ok=True)
