"""Luồng đọc đồng hồ liên tục, tự nối lại khi mất kết nối."""
from __future__ import annotations

import threading
import time
from collections import deque
from typing import Optional

from .dtsu666 import DtsuClient, ModbusError, SerialTransport, SimTransport, Snapshot
from .session import SessionRecorder
from .settings import Settings


def list_ports() -> list[tuple[str, str]]:
    try:
        from serial.tools import list_ports
        return [(p.device, p.description or "") for p in sorted(list_ports.comports(), key=lambda p: p.device)]
    except Exception:
        return []


def friendly_error(e: Exception) -> str:
    text = str(e)
    low = text.lower()
    if any(k in low for k in ("filenotfound", "no such file", "cannot find the file", "cannot find the path")):
        return "Không tìm thấy cổng COM, kiểm tra cáp USB-RS485 và driver."
    if "could not open port" in low or "permissionerror" in low or "access is denied" in low \
            or "permission denied" in low or "resource busy" in low:
        if "could not open port" in low or "resource busy" in low:
            return "Không mở được cổng COM (đang bị phần mềm khác dùng, hoặc đã rút cáp)."
        return "Mất cổng COM giữa chừng (cáp USB-RS485 bị rút hoặc cổng bị phần mềm khác chiếm), đang thử nối lại…"
    if any(k in low for k in ("clearcommerror", "readfile failed", "writefile failed", "read failed",
                              "write failed", "device reports readiness", "input/output error",
                              "does not recognize the command", "device which does not exist")):
        return "Mất cổng COM giữa chừng (cáp USB-RS485 bị rút hoặc nhiễu), đang thử nối lại…"
    return text or e.__class__.__name__


class MeterWorker(threading.Thread):
    POLL_S = 1.0

    def __init__(self, settings: Settings):
        super().__init__(name="meter-worker", daemon=True)
        self.s = settings
        self.stop_event = threading.Event()
        self.lock = threading.Lock()
        self.status = "connecting"          # connecting | ok | lost
        self.error = ""
        self.latest: Optional[Snapshot] = None
        self.history: deque[Snapshot] = deque(maxlen=30000)
        self.ct_ratio = 0.0
        self.pt_ratio = 1.0
        self.recorder: Optional[SessionRecorder] = None
        self._client: Optional[DtsuClient] = None
        self._fails = 0

    # --- điều khiển từ giao diện
    def set_recorder(self, rec: Optional[SessionRecorder]) -> None:
        with self.lock:
            self.recorder = rec

    def stop(self) -> None:
        self.stop_event.set()

    def snapshot_history(self) -> list[Snapshot]:
        with self.lock:
            return list(self.history)

    # --- nội bộ
    def _connect(self) -> None:
        s = self.s
        if s.demo:
            transport = SimTransport()
        else:
            if not s.port:
                raise ModbusError("Chưa chọn cổng COM")
            transport = SerialTransport(s.port, s.baud, s.parity)
        client = DtsuClient(transport, s.address, s.scale_secondary, s.swap_words, scale_energy=s.scale_energy)
        try:
            client.read_ratios()
            if not s.swap_words:
                client.detect_word_order()
        except Exception:
            client.close()
            raise
        self._client = client
        with self.lock:
            self.ct_ratio, self.pt_ratio = client.ct_ratio, client.pt_ratio

    def _drop(self) -> None:
        if self._client is not None:
            self._client.close()
            self._client = None

    def run(self) -> None:
        while not self.stop_event.is_set():
            started = time.monotonic()
            if self._client is None:
                try:
                    self._connect()
                    self._fails = 0
                except Exception as e:      # noqa: BLE001 - hiện lỗi cho người dùng
                    with self.lock:
                        self.status, self.error = "connecting" if self.latest is None else "lost", friendly_error(e)
                    self.stop_event.wait(3.0)
                    continue
            try:
                snap = self._client.read()
            except Exception as e:      # noqa: BLE001 - lỗi lạ của driver cũng chỉ tính là mất kết nối, không để luồng chết
                self._fails += 1
                with self.lock:
                    self.error = friendly_error(e)
                if self._fails >= 3:
                    self._drop()
                    with self.lock:
                        self.status = "lost"
            else:
                self._fails = 0
                with self.lock:
                    self.status, self.error = "ok", ""
                    self.latest = snap
                    self.history.append(snap)
                    rec = self.recorder
                if rec is not None:
                    try:
                        rec.add(snap)
                    except Exception as e:      # noqa: BLE001 - đĩa đầy, thư mục bị khóa...
                        with self.lock:
                            self.error = f"Không ghi được file: {e}"
            self.stop_event.wait(max(0.05, self.POLL_S - (time.monotonic() - started)))
        self._drop()
