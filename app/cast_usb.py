"""Windows data transport for the dedicated TinkerGlass Screen Cast video interface.
Only requests the video interface. No driver changes, device configuration or control channel.
"""

import ctypes as ct
import sys, uuid
from ctypes import c_ubyte as U8, c_uint32 as U32, c_void_p as Ptr, byref as ref

VIDEO_GUID = "FB3E79DB-1002-4C4B-8308-ED6AE1D27E4A"


class PipeInfo(ct.Structure):
    _fields_ = [
        ("kind", U32),
        ("number", U8),
        ("packet", ct.c_uint16),
        ("interval", U8),
    ]


def apis(lib, name, result, *args):
    func = getattr(lib, name)
    func.argtypes = args
    func.restype = result
    return func


def devices():
    cfg = ct.WinDLL("cfgmgr32.dll", use_last_error=True)
    size = apis(cfg, "CM_Get_Device_Interface_List_SizeW", U32, Ptr, Ptr, Ptr, U32)
    paths = apis(cfg, "CM_Get_Device_Interface_ListW", U32, Ptr, Ptr, Ptr, U32, U32)
    guid = (U8 * 16).from_buffer_copy(uuid.UUID(VIDEO_GUID).bytes_le)
    for _ in range(2):
        count = U32()
        if size(ref(count), guid, None, 0) or count.value < 2:
            return []
        buf = ct.create_unicode_buffer(count.value)
        if paths(guid, None, buf, count.value, 0) == 0:
            return [
                p
                for p in buf[:].split(chr(0))
                if "vid_2ca3&pid_0020&mi_09#" in p.lower()
            ]
    return []


class VideoUSB:
    def __init__(self):
        if sys.platform != "win32":
            raise RuntimeError(
                "TinkerGlass USB requires Windows. Choose Wi-Fi instead."
            )
        paths = devices()
        if len(paths) > 1:
            raise RuntimeError("Connect one pair of Goggles 3.")
        if not paths:
            raise RuntimeError(
                "TinkerGlass video interface unavailable. Use TinkerGlass USB mode with a data cable, or choose Screen Cast via Wi-Fi."
            )
        k = ct.WinDLL("kernel32.dll", use_last_error=True)
        wu = ct.WinDLL("winusb.dll", use_last_error=True)

        def bind(name, *args):
            return apis(wu, "WinUsb_" + name, ct.c_int, Ptr, *args)

        create = apis(k, "CreateFileW", Ptr, ct.c_wchar_p, U32, U32, Ptr, U32, U32, Ptr)
        self._close = apis(k, "CloseHandle", ct.c_int, Ptr)
        self._free = bind("Free")
        self._read = bind("ReadPipe", U8, Ptr, U32, Ptr, Ptr)
        self._write = bind("WritePipe", U8, Ptr, U32, Ptr, Ptr)
        self.handle = Ptr()
        self.f = create(paths[0], 0xC0000000, 3, None, 3, 0x40000000, None)
        if not self.f or self.f == Ptr(-1).value:
            raise RuntimeError(
                "Cannot open USB video. Close PC Display and the browser viewer, then try again."
            )
        try:
            self.check(bind("Initialize", Ptr)(self.f, ref(self.handle)))
            desc = (U8 * 9)()
            self.check(bind("QueryInterfaceSettings", U8, Ptr)(self.handle, 0, desc))
            if desc[2] != 9 or tuple(desc[5:8]) != (0xFF, 0x54, 3):
                raise RuntimeError("Connected USB interface is not TinkerGlass video.")
            query = bind("QueryPipe", U8, U8, Ptr)
            policy = bind("SetPipePolicy", U8, U32, U32, Ptr)
            pipe = {}
            for index in range(desc[4]):
                info = PipeInfo()
                self.check(query(self.handle, 0, index, ref(info)))
                if info.kind == 2:
                    pipe[bool(info.number & 128)] = info.number
                    timeout = U32(450)
                    self.check(policy(self.handle, info.number, 3, 4, ref(timeout)))
            if len(pipe) != 2:
                raise RuntimeError("TinkerGlass video pipes unavailable.")
            self.tx, self.rx = pipe[False], pipe[True]
            self.buf = ct.create_string_buffer(65536)
        except Exception:
            self.close()
            raise

    def check(self, result):
        if not result:
            raise ct.WinError(ct.get_last_error())

    def sendall(self, data):
        sent = U32()
        src = ct.create_string_buffer(data)
        self.check(self._write(self.handle, self.tx, src, len(data), ref(sent), None))
        if sent.value != len(data):
            raise OSError("Incomplete Screen Cast request.")

    def recv(self, n):
        got = U32()
        ok = self._read(self.handle, self.rx, self.buf, len(self.buf), ref(got), None)
        if not ok and ct.get_last_error() in (121, 1460):
            raise TimeoutError()
        self.check(ok)
        if not got.value:
            raise TimeoutError()
        return self.buf.raw[: got.value]

    def close(self):
        if self.handle.value:
            self._free(self.handle)
            self.handle = Ptr()
        if self.f:
            self._close(self.f)
            self.f = None
