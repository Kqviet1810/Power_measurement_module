"""Quản lý nguồn Windows: giữ máy thức khi đang đo, cho ngủ khi xong.

Giữ thức dùng ES_SYSTEM_REQUIRED (không dùng ES_DISPLAY_REQUIRED) nên màn hình
vẫn được phép tắt, chỉ máy là không ngủ. Trên hệ điều hành khác các hàm này
không làm gì để còn chạy được test.
"""
from __future__ import annotations

import sys
import threading

IS_WIN = sys.platform.startswith("win")
ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001


class KeepAwake:
    """Chặn Windows vào chế độ ngủ cho tới khi gọi stop()."""

    def __init__(self) -> None:
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.active = False

    def start(self) -> None:
        if self.active:
            return
        self.active = True
        self._stop.clear()
        if IS_WIN:
            # Trạng thái thực thi tính theo luồng, nên giữ riêng một luồng sống suốt phiên đo.
            self._thread = threading.Thread(target=self._run, name="keep-awake", daemon=True)
            self._thread.start()

    def _run(self) -> None:
        import ctypes
        fn = ctypes.windll.kernel32.SetThreadExecutionState
        fn.argtypes = [ctypes.c_uint32]
        fn.restype = ctypes.c_uint32
        fn(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)
        while not self._stop.wait(30):
            fn(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)
        fn(ES_CONTINUOUS)

    def stop(self) -> None:
        if not self.active:
            return
        self.active = False
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2)
            self._thread = None


def idle_seconds() -> float | None:
    """Số giây kể từ lần bấm phím hoặc động chuột cuối. None nếu không đọc được."""
    if not IS_WIN:
        return None
    import ctypes
    from ctypes import wintypes

    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]

    info = LASTINPUTINFO()
    info.cbSize = ctypes.sizeof(info)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
        return None
    ticks = ctypes.windll.kernel32.GetTickCount() & 0xFFFFFFFF
    return ((ticks - info.dwTime) & 0xFFFFFFFF) / 1000.0


def sleep_now() -> bool:
    """Cho máy vào chế độ ngủ (sleep). Trả về False nếu không làm được."""
    if not IS_WIN:
        return False
    import ctypes
    try:
        return bool(ctypes.windll.powrprof.SetSuspendState(False, False, False))
    except Exception:
        return False


def on_battery() -> bool | None:
    """True nếu laptop đang chạy pin, False nếu cắm điện, None nếu không rõ."""
    if not IS_WIN:
        return None
    import ctypes

    class SYSTEM_POWER_STATUS(ctypes.Structure):
        _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte),
                    ("BatteryLifePercent", ctypes.c_ubyte), ("SystemStatusFlag", ctypes.c_ubyte),
                    ("BatteryLifeTime", ctypes.c_uint32), ("BatteryFullLifeTime", ctypes.c_uint32)]

    st = SYSTEM_POWER_STATUS()
    if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(st)):
        return None
    if st.ACLineStatus == 0:
        return True
    if st.ACLineStatus == 1:
        return False
    return None
