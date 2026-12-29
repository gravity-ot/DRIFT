"""Non-blocking system utilisation sampling on Windows."""

import threading, sys, ctypes as c
from ctypes import wintypes as w


class Value(c.Structure):
    _fields_ = [("status", w.DWORD), ("value", c.c_double)]


class Item(c.Structure):
    _fields_ = [("name", w.LPWSTR), ("v", Value)]


class Monitor:
    def __init__(self):
        self.cpu = self.gpu = None
        self.stop = threading.Event()
        if sys.platform == "win32":
            threading.Thread(target=self.sample, daemon=True).start()

    def sample(self):
        prev = None
        q = c.c_void_p()
        ctr = c.c_void_p()
        times = c.WinDLL("kernel32.dll").GetSystemTimes
        try:
            pdh = c.WinDLL("pdh.dll")
            handle = c.c_void_p
            pdh.PdhOpenQueryW.argtypes = [w.LPCWSTR, c.c_size_t, c.POINTER(handle)]
            pdh.PdhAddEnglishCounterW.argtypes = [
                handle,
                w.LPCWSTR,
                c.c_size_t,
                c.POINTER(handle),
            ]
            pdh.PdhCollectQueryData.argtypes = [handle]
            pdh.PdhGetFormattedCounterArrayW.argtypes = [
                handle,
                w.DWORD,
                c.POINTER(w.DWORD),
                c.POINTER(w.DWORD),
                handle,
            ]
            pdh.PdhCloseQuery.argtypes = [handle]
            if pdh.PdhOpenQueryW(None, 0, c.byref(q)) == 0:
                if (
                    pdh.PdhAddEnglishCounterW(
                        q, r"\GPU Engine(*)\Utilization Percentage", 0, c.byref(ctr)
                    )
                    == 0
                ):
                    pdh.PdhCollectQueryData(q)
        except Exception:
            ctr = c.c_void_p()
        while not self.stop.wait(1):
            t = [c.c_uint64() for _ in range(3)]
            if times(*[c.byref(x) for x in t]):
                idle, kernel, user = [x.value for x in t]
                total = kernel + user
                if prev and total > prev[1]:
                    self.cpu = max(
                        0, min(100, 100 * (1 - (idle - prev[0]) / (total - prev[1])))
                    )
                prev = (idle, total)
            if ctr.value:
                try:
                    pdh.PdhCollectQueryData(q)
                    n = w.DWORD()
                    count = w.DWORD()
                    pdh.PdhGetFormattedCounterArrayW(
                        ctr, 0x200, c.byref(n), c.byref(count), None
                    )
                    if not 0 < n.value < 16777216:
                        continue
                    arr = c.create_string_buffer(n.value)
                    ret = pdh.PdhGetFormattedCounterArrayW(
                        ctr, 0x200, c.byref(n), c.byref(count), arr
                    )
                    if ret or count.value * c.sizeof(Item) > len(arr):
                        continue
                    groups = {}
                    for x in (Item * count.value).from_buffer(arr):
                        if x.v.status > 1 or not x.name:
                            continue
                        key = x.name.partition("_luid_")[-1].split("_engtype_")[0]
                        groups[key] = groups.get(key, 0) + max(0, x.v.value)
                    self.gpu = min(100, max(groups.values())) if groups else None
                except Exception:
                    self.gpu = None
        if q.value:
            pdh.PdhCloseQuery(q)
