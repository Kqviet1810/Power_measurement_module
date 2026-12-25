"""Kiểm thử đường đi dự phòng OFFLINE: PC <-> USB-RS485 <-> DTSU666 (Modbus RTU).

Không có phần cứng nên dùng cổng nối tiếp ảo (pty, chỉ Linux/macOS): một "đồng hồ giả" viết
bằng Python đứng ở đầu kia, lớp truyền thật của app (SerialTransport / pyserial) đọc qua
cổng đó. Mỗi đồng hồ giả được gắn vào một symlink cố định để mô phỏng rút/cắm cáp
(symlink biến mất rồi trỏ sang pty mới, giống COM biến mất rồi hiện lại).

Test dài ~2 phút thật chỉ chạy khi đặt biến môi trường RUN_SLOW=1.
"""
from __future__ import annotations

import json
import math
import os
import select
import struct
import sys
import threading
import time
import tracemalloc
from collections import deque

import pytest

from app import dtsu666 as d
from app import worker
from app.reports import generate_reports
from app.session import SessionRecorder, read_csv
from app.settings import Settings

pytestmark = pytest.mark.skipif(not sys.platform.startswith(("linux", "darwin")),
                                reason="cần pty (os.openpty), chỉ có trên Linux/macOS")

serial = pytest.importorskip("serial")


# --------------------------------------------------------------------------- đồng hồ giả
class FakeMeter:
    """Slave Modbus RTU giả của CHINT DTSU666 đứng sau một cổng nối tiếp ảo.

    Núm điều khiển (đổi được lúc đang chạy):
      mode        "normal" | "silent" | "exception" | "echo" | "echo_silent" | "short"
      bad_crc     số phản hồi tiếp theo bị làm sai CRC (-1 = mãi mãi)
      swap_words  gửi float theo thứ tự word đảo
      nan_regs    tập địa chỉ thanh ghi bị thay bằng NaN
      ct          tỉ số CT đọc ở 0x0006
      power_fn    hàm giây-từ-lúc-bắt-đầu -> kW sơ cấp (tổng 3 pha)
    """

    def __init__(self, link: str, ct: int = 80, power_fn=None, kwh0: float = 1234.5, addr: int = 1):
        self.link = link
        self.addr = addr
        self.ct = ct
        self.mode = "normal"
        self.bad_crc = 0
        self.swap_words = False
        self.nan_regs: set[int] = set()
        self.power_fn = power_fn or (lambda el: 100.0)
        self.fixed_secondary_i: float | None = None     # ép dòng thứ cấp (A) nếu đặt
        self.kwh = kwh0
        self.t0 = self._last = time.time()
        self.requests = 0
        self.responses = 0
        self.exc_code = 2
        self._stop = threading.Event()
        self._thr: threading.Thread | None = None
        self._m = self._s = -1
        self.plug()

    # -- cắm/rút
    def plug(self) -> None:
        import tty
        self._m, self._s = os.openpty()
        tty.setraw(self._s)
        tmp = self.link + ".tmp"
        if os.path.lexists(tmp):
            os.remove(tmp)
        os.symlink(os.ttyname(self._s), tmp)
        os.replace(tmp, self.link)
        self._stop.clear()
        self._thr = threading.Thread(target=self._serve, daemon=True, name="fake-meter")
        self._thr.start()

    def unplug(self) -> None:
        self._stop.set()
        if self._thr:
            self._thr.join(2)
        for fd in (self._m, self._s):
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            os.remove(self.link)
        except OSError:
            pass

    close = unplug

    # -- nội dung thanh ghi
    def _regs(self) -> dict[int, float | int]:
        now = time.time()
        p = self.power_fn(now - self.t0)
        self.kwh += p * (now - self._last) / 3600.0
        self._last = now
        u, pf = 230.0, 0.96
        i_sec = [p * 1000 / (3 * u * pf) / self.ct] * 3
        if self.fixed_secondary_i is not None:
            i_sec = [self.fixed_secondary_i] * 3
        f: dict[int, float] = {}
        for k, reg in enumerate((0x2006, 0x2008, 0x200A)):
            f[reg] = u * 10
        for k, reg in enumerate((0x200C, 0x200E, 0x2010)):
            f[reg] = i_sec[k] * 1000
        f[0x2012] = p * 1000 / self.ct * 10
        for reg in (0x2014, 0x2016, 0x2018):
            f[reg] = p * 1000 / 3 / self.ct * 10
        f[d.REG_PF] = pf * 1000
        f[d.REG_FREQ] = 5000.0
        f[d.REG_ENERGY] = self.kwh
        return f

    def _read_regs(self, start: int, count: int) -> list[int]:
        mem: dict[int, int] = {0x0006: self.ct, 0x0007: 10}
        for reg, val in self._regs().items():
            hi, lo = (0x7FC0, 0x0000) if reg in self.nan_regs else d.float_to_regs(val)
            if self.swap_words:
                hi, lo = lo, hi
            mem[reg], mem[reg + 1] = hi, lo
        return [mem.get(start + i, 0) for i in range(count)]

    # -- vòng phục vụ
    def _serve(self) -> None:
        buf = b""
        m = self._m
        while not self._stop.is_set():
            try:
                r, _, _ = select.select([m], [], [], 0.05)
                if not r:
                    continue
                data = os.read(m, 256)
            except OSError:
                return
            if not data:
                continue
            buf += data
            while len(buf) >= 8:
                req, buf = buf[:8], buf[8:]
                try:
                    self._answer(req)
                except OSError:
                    return

    def _send(self, data: bytes) -> None:
        os.write(self._m, data)

    def _answer(self, req: bytes) -> None:
        if req[0] != self.addr or d.crc16(req[:-2]) != struct.unpack("<H", req[-2:])[0]:
            return
        self.requests += 1
        mode = self.mode
        if mode == "silent":
            return
        if mode in ("echo", "echo_silent"):
            self._send(req)
            if mode == "echo_silent":
                return
        _, fn, start, count = struct.unpack(">BBHH", req[:6])
        if mode == "exception":
            body = bytes([self.addr, fn | 0x80, self.exc_code])
        else:
            payload = struct.pack(f">{count}H", *self._read_regs(start, count))
            body = bytes([self.addr, fn, count * 2]) + payload
        frame = body + struct.pack("<H", d.crc16(body))
        if self.bad_crc != 0:
            if self.bad_crc > 0:
                self.bad_crc -= 1
            frame = frame[:-1] + bytes([frame[-1] ^ 0xFF])
        if mode == "short":
            frame = frame[: len(frame) // 2]
        self._send(frame)
        self.responses += 1


# --------------------------------------------------------------------------- fixture
@pytest.fixture
def meter(tmp_path):
    m = FakeMeter(str(tmp_path / "ttyFAKE0"))
    yield m
    m.close()


@pytest.fixture
def transport(meter):
    t = d.SerialTransport(meter.link, timeout=0.4)
    yield t
    t.close()


@pytest.fixture
def client(transport):
    c = d.DtsuClient(transport)
    c.read_ratios()
    return c


def wait_for(cond, timeout=10.0, step=0.05):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(step)
    return False


# --------------------------------------------------------------------------- 1. đọc bình thường
def test_normal_reads_many_times(meter, client):
    assert (client.ct_ratio, client.pt_ratio) == (80.0, 1.0)
    kwhs = []
    for _ in range(40):
        s = client.read()
        assert s.ua == pytest.approx(230.0, abs=0.2)
        assert s.hz == pytest.approx(50.0, abs=0.01)
        assert s.pf == pytest.approx(0.96, abs=0.001)
        assert s.p_kw == pytest.approx(100.0, rel=0.002)
        assert s.ia == pytest.approx(100000 / (3 * 230 * 0.96), rel=0.005)
        kwhs.append(s.kwh)
    assert kwhs == sorted(kwhs) and kwhs[-1] > kwhs[0]
    assert meter.requests == meter.responses


def test_ct_scaling_secondary_3_4A_gives_about_275A(meter, client):
    meter.fixed_secondary_i = 3.4
    s = client.read()
    assert s.ia == pytest.approx(3.4 * 80, abs=0.05)         # 272 A
    assert 270 <= s.ia <= 280 and 270 <= s.ib <= 280 and 270 <= s.ic <= 280
    # tắt nhân CT thì ra đúng giá trị thứ cấp
    c2 = d.DtsuClient(client.transport, scale_secondary=False)
    c2.read_ratios()
    assert c2.read().ia == pytest.approx(3.4, abs=0.001)


# --------------------------------------------------------------------------- 2. lỗi giao tiếp
def test_timeout_when_meter_silent(meter, transport):
    meter.mode = "silent"
    t0 = time.monotonic()
    with pytest.raises(d.ModbusTimeout):
        transport.read_registers(1, 0x0006, 2)
    assert 0.3 < time.monotonic() - t0 < 1.5       # đúng timeout, không treo
    meter.mode = "normal"
    assert transport.read_registers(1, 0x0006, 2)[0] == 80   # tự hồi phục, không cần mở lại cổng


def test_client_gives_up_after_retries_when_silent(meter, client):
    meter.mode = "silent"
    n0 = meter.requests
    t0 = time.monotonic()
    with pytest.raises(d.ModbusTimeout):
        client.read()
    assert time.monotonic() - t0 < 3 * 0.4 + 1.0
    assert meter.requests - n0 == client.retries + 1       # thử đúng 3 lần rồi bỏ


def test_bad_crc_once_then_retry_ok(meter, client):
    meter.bad_crc = 1
    s = client.read()
    assert s.p_kw == pytest.approx(100.0, rel=0.002)
    assert meter.bad_crc == 0


def test_bad_crc_forever_raises_crc_error(meter, client):
    meter.bad_crc = -1
    t0 = time.monotonic()
    with pytest.raises(d.ModbusError, match="CRC"):
        client.read()
    assert time.monotonic() - t0 < 2.0
    meter.bad_crc = 0
    assert client.read().p_kw == pytest.approx(100.0, rel=0.002)


def test_modbus_exception_code(meter, client):
    meter.mode = "exception"
    meter.exc_code = 2
    t0 = time.monotonic()
    with pytest.raises(d.ModbusError, match="mã 2") as ei:
        client.read()
    assert not isinstance(ei.value, d.ModbusTimeout)
    assert time.monotonic() - t0 < 2.0           # khung ngoại lệ 5 byte không bị chờ timeout
    meter.mode = "normal"
    assert client.read().ua == pytest.approx(230.0, abs=0.2)


def test_truncated_response_is_timeout_not_hang(meter, transport):
    meter.mode = "short"
    t0 = time.monotonic()
    with pytest.raises(d.ModbusTimeout):
        transport.read_registers(1, 0x2006, 20)
    assert time.monotonic() - t0 < 1.5


def test_wrong_slave_address_is_reported(tmp_path):
    m = FakeMeter(str(tmp_path / "ttyFAKE1"), addr=5)
    try:
        t = d.SerialTransport(m.link, timeout=0.3)
        c = d.DtsuClient(t, addr=1, retries=0)
        with pytest.raises(d.ModbusTimeout):      # đồng hồ địa chỉ 5 không trả lời địa chỉ 1
            c.read_ratios()
        t.close()
    finally:
        m.close()


# --------------------------------------------------------------------------- echo (module RS485 tự đảo chiều)
def test_echo_of_request_before_response(meter, client):
    meter.mode = "echo"
    for _ in range(10):
        s = client.read()
        assert s.ua == pytest.approx(230.0, abs=0.2)
        assert s.p_kw == pytest.approx(100.0, rel=0.002)


def test_echo_then_modbus_exception(meter, client):
    meter.mode = "echo"
    # ngoại lệ vẫn phải ra ModbusError "mã 2" chứ không phải lỗi CRC của khung echo
    meter.exc_code = 2
    meter.mode = "echo"
    orig = meter._answer

    def answer_exc(req):
        meter.mode = "exception"
        meter._send(req)           # echo
        orig(req)

    meter._answer = answer_exc
    with pytest.raises(d.ModbusError, match="mã 2"):
        client.read()


def test_echo_without_response_is_timeout(meter, transport):
    meter.mode = "echo_silent"
    with pytest.raises(d.ModbusTimeout):
        transport.read_registers(1, 0x0006, 2)


def test_echo_does_not_break_connect_in_worker(meter):
    meter.mode = "echo"
    w = worker.MeterWorker(Settings(port=meter.link))
    w.start()
    try:
        assert wait_for(lambda: w.status == "ok", 8)
        assert w.ct_ratio == 80
    finally:
        w.stop()
        w.join(3)


# --------------------------------------------------------------------------- word order, NaN
def test_swapped_word_order_detected_over_serial(meter, transport):
    meter.swap_words = True
    c = d.DtsuClient(transport)
    c.read_ratios()
    assert c.detect_word_order() is True
    s = c.read()
    assert s.ua == pytest.approx(230.0, abs=0.2) and s.p_kw == pytest.approx(100.0, rel=0.002)
    assert s.kwh == pytest.approx(1234.5, abs=1.0)


@pytest.mark.parametrize("volts", [230.0, 231.2, 400.0, 220.4, 0.0])
def test_word_order_detection_for_many_values(volts):
    """Giá trị 'tròn' có word thấp = 0 (vd 2304.0) không được làm detect nhầm."""
    class T:
        def __init__(self, swap):
            self.swap = swap

        def read_registers(self, addr, start, count):
            regs = []
            for _ in range(count // 2):
                hi, lo = d.float_to_regs(volts * 10)
                regs += [lo, hi] if self.swap else [hi, lo]
            return regs

        def close(self):
            pass

    assert d.DtsuClient(T(True)).detect_word_order() is (volts != 0.0)
    assert d.DtsuClient(T(False)).detect_word_order() is False


def test_nan_in_current_is_rejected_and_recovers(meter, client):
    meter.nan_regs = {0x200C}
    with pytest.raises(d.ModbusError, match="NaN"):
        client.read()
    meter.nan_regs = set()
    assert client.read().ia > 0


def test_nan_voltage_at_connect_does_not_flip_word_order(meter, transport):
    meter.nan_regs = {0x2006}
    c = d.DtsuClient(transport)
    c.read_ratios()
    assert c.detect_word_order() is False
    meter.nan_regs = set()
    assert c.read().ua == pytest.approx(230.0, abs=0.2)


def test_worker_skips_nan_samples_and_keeps_going(meter, tmp_path, monkeypatch):
    monkeypatch.setattr(worker.MeterWorker, "POLL_S", 0.15)
    w = worker.MeterWorker(Settings(port=meter.link))
    rec = SessionRecorder(str(tmp_path / "s"), {}, interval_s=1)
    w.set_recorder(rec)
    w.start()
    try:
        assert wait_for(lambda: w.status == "ok" and len(w.history) >= 3)
        meter.nan_regs = {0x200E}
        n = len(w.history)
        time.sleep(1.0)
        assert len(w.history) == n                    # không nhận mẫu NaN
        meter.nan_regs = set()
        assert wait_for(lambda: len(w.history) > n + 2 and w.status == "ok", 15)
    finally:
        w.stop()
        w.join(3)
        rec.stop()
    assert all(math.isfinite(x.ib) for x in read_csv(rec.csv_path))


# --------------------------------------------------------------------------- rút cáp giữa chừng
def test_unplug_and_replug_worker_resumes_and_csv_keeps_growing(meter, tmp_path, monkeypatch):
    monkeypatch.setattr(worker.MeterWorker, "POLL_S", 0.2)
    w = worker.MeterWorker(Settings(port=meter.link))
    rec = SessionRecorder(str(tmp_path / "s"), {"title": "rut cap"}, interval_s=1)
    w.set_recorder(rec)
    w.start()
    seen_status = set()
    try:
        assert wait_for(lambda: w.status == "ok" and len(read_csv(rec.csv_path)) >= 3, 10)
        before = read_csv(rec.csv_path)
        assert len(before) >= 3

        meter.unplug()
        assert wait_for(lambda: (seen_status.add(w.status) or w.status == "lost"), 15)
        assert w.is_alive()
        assert w.error                                 # có thông báo cho người dùng
        time.sleep(0.5)
        n_lost = len(read_csv(rec.csv_path))
        assert n_lost >= len(before)
        mid = read_csv(rec.csv_path)
        assert [s.t for s in mid[:len(before)]] == [s.t for s in before]   # dữ liệu cũ còn nguyên

        meter.plug()
        assert wait_for(lambda: w.status == "ok", 15)
        assert wait_for(lambda: len(read_csv(rec.csv_path)) >= n_lost + 3, 15)
    finally:
        w.stop()
        w.join(5)
        rec.stop("test")
    assert not w.is_alive()
    after = read_csv(rec.csv_path)
    assert [s.t for s in after[:len(before)]] == [s.t for s in before]
    assert after[-1].t > after[len(before) - 1].t
    # chỗ đứt phải thấy được trong thống kê, không bị tích phân nối ngang qua khoảng mất tín hiệu
    st = rec.live_stats()
    assert st["samples"] == len(after)
    assert "lost" in seen_status


def test_meter_goes_silent_then_back_worker_recovers(meter, monkeypatch):
    monkeypatch.setattr(worker.MeterWorker, "POLL_S", 0.2)
    monkeypatch.setattr(d.SerialTransport, "__init__", _fast_timeout_init(d.SerialTransport.__init__))
    w = worker.MeterWorker(Settings(port=meter.link))
    w.start()
    try:
        assert wait_for(lambda: w.status == "ok", 10)
        meter.mode = "silent"
        assert wait_for(lambda: w.status == "lost", 20)
        meter.mode = "normal"
        assert wait_for(lambda: w.status == "ok", 20)
        assert w.error == ""
    finally:
        w.stop()
        w.join(5)


def _fast_timeout_init(orig):
    def init(self, port, baud=9600, parity="N", stopbits=1, timeout=1.0):
        orig(self, port, baud, parity, stopbits, timeout=0.2)
    return init


def test_stop_worker_while_meter_silent_does_not_hang(meter, monkeypatch):
    monkeypatch.setattr(worker.MeterWorker, "POLL_S", 0.2)
    w = worker.MeterWorker(Settings(port=meter.link))
    w.start()
    assert wait_for(lambda: w.status == "ok", 10)
    meter.mode = "silent"
    time.sleep(0.3)
    t0 = time.monotonic()
    w.stop()
    w.join(8)
    assert not w.is_alive()
    assert time.monotonic() - t0 < 4          # tệ nhất chờ hết 1 lần đọc (retry x timeout)


def test_unexpected_exception_in_transport_does_not_kill_worker(monkeypatch):
    """Lỗi lạ (không phải Modbus/OSError) từ driver không được làm luồng đọc chết lặng lẽ."""
    calls = {"n": 0}

    class Odd(d.SimTransport):
        def read_registers(self, addr, start, count):
            calls["n"] += 1
            if 12 <= calls["n"] < 17:
                raise RuntimeError("driver lạ")
            return super().read_registers(addr, start, count)

    monkeypatch.setattr(worker, "SimTransport", Odd)
    monkeypatch.setattr(worker.MeterWorker, "POLL_S", 0.05)
    monkeypatch.setattr(d.DtsuClient, "_read", lambda self, s, c: self.transport.read_registers(self.addr, s, c))
    w = worker.MeterWorker(Settings(demo=True))
    w.start()
    try:
        assert wait_for(lambda: len(w.history) >= 2)
        n = len(w.history)
        assert wait_for(lambda: w.is_alive() and len(w.history) > n + 3, 25)
    finally:
        w.stop()
        w.join(3)


# --------------------------------------------------------------------------- 4. cổng COM
def test_list_ports_ok_and_failure(monkeypatch):
    from serial.tools import list_ports

    class P:
        def __init__(self, dev, desc):
            self.device, self.description = dev, desc

    monkeypatch.setattr(list_ports, "comports", lambda: [P("COM10", "USB-SERIAL CH340 (COM10)"), P("COM3", None), P("COM4", "")])
    assert worker.list_ports() == [("COM10", "USB-SERIAL CH340 (COM10)"), ("COM3", ""), ("COM4", "")]

    def boom():
        raise OSError("không liệt kê được")

    monkeypatch.setattr(list_ports, "comports", boom)
    assert worker.list_ports() == []


@pytest.mark.parametrize("msg,expect", [
    ("could not open port 'COM9': FileNotFoundError(2, 'The system cannot find the file specified.', None, 2)", "Không tìm thấy"),
    ("could not open port /dev/ttyUSB9: [Errno 2] No such file or directory: '/dev/ttyUSB9'", "Không tìm thấy"),
    ("could not open port 'COM3': PermissionError(13, 'Access is denied.', None, 5)", "phần mềm khác"),
    ("could not open port /dev/ttyUSB0: [Errno 13] Permission denied: '/dev/ttyUSB0'", "phần mềm khác"),
    ("could not open port /dev/ttyUSB0: [Errno 16] Device or resource busy", "phần mềm khác"),
    ("ClearCommError failed (PermissionError(13, 'Access is denied.', None, 5))", "mất"),
    ("ReadFile failed (OSError(22, 'The device does not recognize the command.', None, 22))", "mất"),
    ("device reports readiness to read but returned no data (device disconnected or multiple access on port?)", "mất"),
    ("read failed: [Errno 5] Input/output error", "mất"),
])
def test_friendly_error_messages_are_vietnamese(msg, expect):
    out = worker.friendly_error(serial.SerialException(msg))
    assert expect.lower() in out.lower(), out
    assert "COM" in out or "cáp" in out


def test_friendly_error_passthrough_and_empty():
    assert worker.friendly_error(d.ModbusTimeout("Không nhận được phản hồi từ đồng hồ")).startswith("Không nhận")
    assert worker.friendly_error(RuntimeError()) == "RuntimeError"


def test_worker_wrong_port_nonexistent(tmp_path):
    w = worker.MeterWorker(Settings(port=str(tmp_path / "COM99")))
    w.start()
    try:
        assert wait_for(lambda: w.error != "", 5)
        assert "Không tìm thấy" in w.error or "cổng COM" in w.error
        assert w.status == "connecting" and w.is_alive()
    finally:
        w.stop()
        w.join(5)
    assert not w.is_alive()


def test_worker_port_busy_message_and_keeps_retrying(monkeypatch, tmp_path):
    calls = {"n": 0}

    def busy(*a, **k):
        calls["n"] += 1
        raise serial.SerialException("could not open port 'COM3': PermissionError(13, 'Access is denied.', None, 5)")

    monkeypatch.setattr(serial, "Serial", busy)
    w = worker.MeterWorker(Settings(port="COM3"))
    w.start()
    try:
        assert wait_for(lambda: "phần mềm khác" in w.error, 5)
        assert w.is_alive()
    finally:
        w.stop()
        w.join(5)


def test_worker_wrong_device_on_port_not_a_meter(tmp_path):
    """Cắm nhầm cổng (thiết bị không phải đồng hồ): báo lỗi, không crash, không ghi dữ liệu rác."""
    link = str(tmp_path / "ttyNOTMETER")
    m = FakeMeter(link)
    m.mode = "silent"
    try:
        w = worker.MeterWorker(Settings(port=link))
        w.start()
        assert wait_for(lambda: w.error != "", 8)
        assert w.status == "connecting" and "phản hồi" in w.error
        w.stop()
        w.join(5)
        assert not w.is_alive() and w.latest is None
    finally:
        m.close()


# --------------------------------------------------------------------------- 3. phiên đo qua cổng ảo
def _run_session(meter, folder, seconds, interval_s, poll_s, monkeypatch):
    monkeypatch.setattr(worker.MeterWorker, "POLL_S", poll_s)
    w = worker.MeterWorker(Settings(port=meter.link))
    meta = {"title": "Phiên thử RS485 ảo", "note": "ghi chú thử", "start": time.strftime("%Y-%m-%d %H:%M:%S"),
            "interval_s": interval_s, "planned_hours": round(seconds / 3600, 3), "ct_ratio": 80,
            "pt_ratio": 1.0, "port": meter.link, "baud": 9600, "address": 1, "threshold_kw": 130.0,
            "demand_min": 1}
    w.start()
    assert wait_for(lambda: w.status == "ok", 10)
    rec = SessionRecorder(folder, meta, interval_s, time.time() + seconds, demand_min=1, threshold_kw=130.0)
    w.set_recorder(rec)
    time.sleep(seconds * 0.4)
    rec.mark("Giữ nhiệt")
    time.sleep(seconds * 0.6 + 0.3)
    w.set_recorder(None)
    rec.stop("timer")
    w.stop()
    w.join(5)
    return w, rec


def _check_session(rec, folder, expect_rows_min):
    samples = read_csv(rec.csv_path)
    assert len(samples) >= expect_rows_min
    assert all(b.t >= a.t for a, b in zip(samples, samples[1:]))  # đặt nhãn tạo thêm 1 dòng, có thể trùng giây
    st = rec.live_stats()
    assert st["kwh_meter"] and st["kwh_integral"]
    ratio = st["kwh_integral"] / st["kwh_meter"]
    assert 0.99 <= ratio <= 1.01, (st["kwh_integral"], st["kwh_meter"])
    # số liệu hợp lý theo mô hình đồng hồ giả (90-140 kW, PF 0,96, CT 80)
    assert 90 < st["avg_kw"] < 140 and st["peak_kw"] < 145
    assert 0.955 < st["avg_pf"] < 0.965
    assert 150 < st["peak_i"][0] < 230     # ~173 A sơ cấp ở 115 kW
    meta = json.load(open(os.path.join(folder, "thong_tin.json"), encoding="utf-8"))
    assert meta["stop_reason"] == "timer" and meta["end"] and meta["ct_ratio"] == 80
    res = generate_reports(rec.csv_path)
    assert res["errors"] == [] and os.path.getsize(res["html"]) > 5000 and os.path.getsize(res["xlsx"]) > 5000
    page = open(res["html"], encoding="utf-8").read()
    assert "Phiên thử RS485 ảo" in page and "Giữ nhiệt" in page
    import openpyxl
    wb = openpyxl.load_workbook(res["xlsx"])
    assert wb["Dữ liệu"].max_row == len(samples) + 1
    summary = {str(r[0].value): r[1].value for r in wb["Tóm tắt"].iter_rows() if r[0].value}
    kwh_xlsx = summary["Điện năng tính từ công suất (kWh)"]
    assert kwh_xlsx == pytest.approx(st["kwh_integral"], rel=0.01, abs=0.05)
    # kWh đồng hồ chỉ có 2 chữ số thập phân nên phiên ngắn (<1 kWh): CSV cắt giờ về giây và kWh 2 chữ số nên lệch vài hàng chục Wh
    assert summary["Điện năng tiêu thụ theo đồng hồ (kWh)"] == pytest.approx(st["kwh_meter"], rel=0.01, abs=0.05)
    return samples, st


def _wave(el):
    return 115.0 + 20.0 * math.sin(el / 17.0)


def test_session_through_virtual_port_short(tmp_path, monkeypatch):
    m = FakeMeter(str(tmp_path / "ttyS"), power_fn=_wave)
    try:
        folder = str(tmp_path / "phien")
        w, rec = _run_session(m, folder, 20, 2, 0.2, monkeypatch)
        samples, st = _check_session(rec, folder, 8)
        assert any(s.label == "Giữ nhiệt" for s in samples)
        assert w.error == "" or w.status == "ok"
    finally:
        m.close()


@pytest.mark.skipif(os.environ.get("RUN_SLOW") != "1", reason="đặt RUN_SLOW=1 để chạy phiên 2 phút thật")
def test_session_through_virtual_port_two_minutes(tmp_path, monkeypatch):
    m = FakeMeter(str(tmp_path / "ttyS"), power_fn=_wave)
    try:
        folder = str(tmp_path / "phien2p")
        t0 = time.time()
        w, rec = _run_session(m, folder, 120, 2, 0.5, monkeypatch)
        assert time.time() - t0 < 140
        samples, st = _check_session(rec, folder, 55)
        print(f"\n2 phút: {len(samples)} dòng, kWh đồng hồ {st['kwh_meter']:.3f}, "
              f"kWh tích phân {st['kwh_integral']:.3f}, P tb {st['avg_kw']:.1f} kW")
    finally:
        m.close()


# --------------------------------------------------------------------------- 5. chạy 8 giờ mô phỏng nhanh
def test_eight_hours_fast_simulation_memory_and_flush(tmp_path):
    """28800 lần đọc 1 s (8 giờ), ghi CSV mỗi 5 s = 5760 dòng, đồng hồ ảo chạy nhanh."""
    t_start = 1_797_300_000.0
    clk = {"t": t_start}
    c = d.DtsuClient(d.SimTransport(clock=lambda: clk["t"], seed=3))
    c.read_ratios()
    rec = SessionRecorder(str(tmp_path / "s8"), {"title": "8h", "ct_ratio": 80, "planned_hours": 8}, 5.0)
    hist: deque = deque(maxlen=30000)                     # giống MeterWorker.history
    tracemalloc.start()
    marks = {}
    t_proc = time.perf_counter()
    n = 8 * 3600
    for i in range(n + 1):
        clk["t"] = t_start + i
        snap = c.read()
        snap.t = clk["t"]
        hist.append(snap)
        rec.add(snap)
        if i in (n // 4, n // 2, n):
            marks[i] = tracemalloc.get_traced_memory()[0]
            if i != n:
                # flush từng dòng: file trên đĩa đã đủ số dòng đã ghi dù chưa đóng file
                with open(rec.csv_path, "rb") as f:
                    assert f.read().count(b"\n") == rec.stats.n + 1
    hist_bytes = marks[n]
    proc = time.perf_counter() - t_proc
    # bộ nhớ của deque lịch sử bị chặn ở maxlen: nhét thêm 8 giờ nữa không được tăng
    for i in range(n + 1, 2 * n + 1):
        clk["t"] = t_start + i
        snap = c.read()
        snap.t = clk["t"]
        hist.append(snap)
    after_16h = tracemalloc.get_traced_memory()[0]
    tracemalloc.stop()
    rec.stop("timer")
    st = rec.live_stats()
    assert st["samples"] == 5761 and st["gaps"] == 0
    assert len(hist) == 30000
    assert hist_bytes < 20_000_000, marks
    assert after_16h - hist_bytes < 1_500_000, (hist_bytes, after_16h)    # bão hòa, không rò
    assert proc < 60, proc
    assert st["kwh_integral"] / st["kwh_meter"] == pytest.approx(1.0, abs=0.01)
    t1 = time.perf_counter()
    res = generate_reports(rec.csv_path)
    rep_s = time.perf_counter() - t1
    assert res["errors"] == [] and rep_s < 30, rep_s
    print(f"\n8h giả: xử lý {proc:.1f}s, báo cáo {rep_s:.1f}s, bộ nhớ traced {marks}, sau 16h {after_16h}")


def test_recorder_alone_memory_is_flat_over_8_hours(tmp_path):
    """SessionRecorder/StatsAccumulator không được giữ mẫu: 5760 dòng, bộ nhớ gần như không tăng."""
    rec = SessionRecorder(str(tmp_path / "r"), {}, 5.0)
    t0 = 1_797_300_000.0
    tracemalloc.start()
    mem = []
    for i in range(5761):
        rec.add(d.Snapshot(t0 + 5 * i, 230, 230, 230, 300, 300, 300, 110 + math.sin(i / 50), 0.96, 50, 1000 + i * 0.15, 80))
        if i in (1000, 5760):
            mem.append(tracemalloc.get_traced_memory()[0])
    tracemalloc.stop()
    rec.stop()
    assert mem[1] - mem[0] < 400_000, mem
