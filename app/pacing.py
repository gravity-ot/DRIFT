"""Presentation clocks for pre-rendered clips and a bounded spectator feed."""

from collections import deque
import queue, time

clock = time.perf_counter


def output_rate(rate, ceiling=30):
    # Keep an exact divisor for 50 / 59.94 / 60 / 100 / 119.88 / 120 fps.
    if rate <= ceiling + 0.01:
        return rate
    for n in (60, 50, 48, 30, 25, 24):
        if n <= ceiling and abs(rate / round(rate / n) - n) < 0.11 and rate / n >= 1:
            return rate / round(rate / n)
    return ceiling


class Grid:
    """Select source frames on a time grid BEFORE expensive colour conversion."""

    def __init__(self, rate):
        self.step = 1 / rate
        self.due = None

    def accepts(self, t, tolerance):
        if self.due is None or abs(t - self.due) > 1:
            self.due = t
        if t < self.due - tolerance - 1e-6:
            return False
        self.due += max(1, round((t - self.due) / self.step) + 1) * self.step
        return True


def send(q, item, stop):
    while not stop.is_set():
        try:
            q.put(item, timeout=0.05)
            return True
        except queue.Full:
            pass
    return False


class Playout:
    """GUI thread only. Avoid scheduling pictures on decoder completion time."""

    def __init__(self, local):
        self.local = local
        self.held = None
        self.last = None
        self.due = None
        self.prev_pts = None
        self.step = 1 / 30
        self.queue_ms = 0.0
        self.stalls = 0
        self.presented = 0
        self.intervals = deque(maxlen=120)
        self.warm = None
        self.dropped = 0
        self.origin = None

    def get(self, q, now, done, rate, paced):
        if self.local:
            packet, stamp = self.file(q, now, done, rate)
        elif paced:
            packet, stamp = self.live(q, now)
        else:
            self.due = self.held = None
            packet = q.get_nowait()
            while not q.empty():
                packet = q.get_nowait()
            stamp = packet[0]
        ts, raw, out, ready = packet
        self.queue_ms = max(0, (now - ready) * 1000)
        if self.last is not None:
            self.intervals.append(now - self.last)
        self.last = now
        self.presented += 1
        return stamp, raw, out

    def file(self, q, now, done, rate):
        # Decode and process in advance. Never drop a frame on a temporary
        # stall, and do not run several presentation ticks back to back.
        if self.held is None:
            if self.due is None:
                if q.empty():
                    raise queue.Empty
                if self.warm is None:
                    self.warm = now
                if (
                    q.qsize() < min(4, q.maxsize)
                    and not done
                    and now - self.warm < 0.25
                ):
                    raise queue.Empty
            self.held = q.get_nowait()
            pts = self.held[0]
            self.step = 1 / max(1, rate)
            if self.due is None:
                self.due = now
                self.origin = now - pts
            else:
                gap = pts - self.prev_pts
                if gap <= 0 or gap > 2:
                    gap = self.step
                # Tolerate fractional timestamps on millisecond container clocks.
                self.due += gap
                if self.last is not None:
                    self.due = max(self.due, self.last + 0.76 * gap)
            self.prev_pts = pts
        if now < self.due - 0.0004:
            raise queue.Empty
        late = now - self.due
        if late > self.step * 0.50:
            self.stalls += 1
            self.due = now
        packet, self.held = self.held, None
        return packet, self.due

    def live(self, q, now):
        # A small per-feed queue isolates USB bursts and processing variance.
        # The limit applies to completed frames, independent of look-ahead.
        dt = 1 / 30
        if self.due is None or now - self.due > 0.25:
            if q.empty():
                raise queue.Empty
            if self.warm is None:
                self.warm = now
            if now - self.warm < 0.065 and q.qsize() < q.maxsize:
                raise queue.Empty
            self.due = now
            self.warm = None
        if now < self.due - 0.0004:
            raise queue.Empty
        packet = q.get_nowait()
        if now - self.due > dt * 0.5:
            self.stalls += 1
            self.due = now
        # Oldest on a steady 30 Hz input. When faster, advance to the most
        # recent frame no newer than the two-slot reserve.
        target = self.due - 0.066
        while True:
            with q.mutex:
                advance = q.queue and (
                    q.queue[0][3] <= target + 0.006 or now - packet[3] > 0.111
                )
            if not advance:
                break
            try:
                packet = q.get_nowait()
            except queue.Empty:
                break
            self.dropped += 1
        stamp = self.due
        self.due += dt
        return packet, stamp
