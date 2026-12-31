"""Local screen and touch interface to the selected MuMu Android instance."""
from contextlib import AbstractContextManager
import ctypes as ct
import json
from pathlib import Path
import subprocess
import time

import cv2
import numpy as np


HOME = Path(r"C:\Program Files\Netease\MuMu")
SERIAL = "127.0.0.1:16416"
PACKAGE = "com.tencent.tmgp.supercell.clashroyale"
INSTANCE = 1


class Device(AbstractContextManager):
    def __init__(self):
        self.handle = 0
        self.buffer = np.empty((1280, 720, 4), np.uint8)

    def focused(self):
        command = [HOME / 'nx_main/adb.exe', '-s', SERIAL, 'shell',
                   'dumpsys window | grep mCurrentFocus']
        raw = subprocess.check_output(command, timeout=3)
        return (PACKAGE + '/').encode() in raw

    def __enter__(self):
        result = subprocess.check_output([HOME / 'nx_main/MuMuManager.exe', 'info',
                                          '-v', 'all'], timeout=8)
        inst = json.loads(result)[str(INSTANCE)]
        if (not inst["is_android_started"] or
                f'{inst["adb_host_ip"]}:{inst["adb_port"]}' != SERIAL or not self.focused()):
            raise RuntimeError("Unexpected instance or app")
        I = ct.c_int
        P = ct.POINTER(I)
        self.dll = ct.CDLL(str(HOME / 'nx_main/sdk/external_renderer_ipc.dll'))

        def bind(name, *args):
            func = getattr(self.dll, 'nemu_' + name)
            func.argtypes = list(args)
            func.restype = I
            return func

        connect = bind('connect', ct.c_wchar_p, I)
        self._disconnect = bind('disconnect', I)
        self._capture = bind('capture_display', I, I, I, P, P, ct.c_void_p)
        self._down = bind('input_event_touch_down', I, I, I, I)
        self._up = bind('input_event_touch_up', I, I)
        self.handle = connect(str(HOME), INSTANCE)
        if self.handle <= 0:
            raise RuntimeError("MuMu connection failed")
        return self

    def __exit__(self, *args):
        if self.handle > 0:
            self._disconnect(self.handle)
            self.handle = 0

    def screen(self):
        w, h = ct.c_int(), ct.c_int()
        a = self.buffer
        status = self._capture(self.handle, 0, a.nbytes, ct.byref(w), ct.byref(h), a.ctypes.data)
        if status or (w.value, h.value) != (720, 1280):
            raise RuntimeError(f"Bad capture {status} ({w.value}x{h.value})")
        # Only the pixel buffer is bottom-up. Touch coordinates start at the top.
        return cv2.flip(cv2.cvtColor(a, cv2.COLOR_RGBA2BGR), 0)

    def _gesture(self, points):
        try:
            for x, y, duration in points:
                if self._down(self.handle, 0, int(x), int(y)):
                    raise RuntimeError("Touch failed")
                time.sleep(duration)
        finally:
            if self._up(self.handle, 0):
                raise RuntimeError("Touch release failed")

    def press_battle(self):
        self._gesture([(362, 977, .06)])

    def deploy(self, start, target):
        # Only drag from the hand into the play area. No taps on result screens.
        x, y = start
        tx, ty = target
        if not (100 <= x <= 677 and 1000 <= y <= 1200 and
                38 <= tx <= 682 and 145 <= ty <= 996 and ty < y - 45):
            raise ValueError(f"Out of bounds: {start} -> {target}")
        self._gesture([(x, y, .039)] + [
            (round(x + (tx-x)*k/5), round(y + (ty-y)*k/5), .018 if k < 5 else .035)
            for k in range(1, 6)])
