"""Đối chiếu chéo bộ thử RS485: đồng hồ giả Python, đồng hồ giả C++ (chạy trên ESP32), app PC và lõi firmware."""
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / "tools" / "rs485_test"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(KIT))

import pc_slave  # noqa: E402
from app import dtsu666 as d  # noqa: E402

pytestmark = pytest.mark.skipif(shutil.which("g++") is None, reason="cần g++")


class PyMeterTransport:
    def __init__(self, meter, clock):
        self.m, self.clock = meter, clock

    def read_registers(self, addr, start, count):
        resp = self.m.answer(d.build_read_request(addr, start, count), self.clock())
        assert resp is not None
        return d.parse_read_response(resp, addr, count)

    def close(self):
        pass


@pytest.fixture(scope="module")
def host(tmp_path_factory):
    exe = tmp_path_factory.mktemp("b") / "slave_host"
    subprocess.run(["g++", "-std=gnu++11", "-O1", "-Wall", "-Wextra", "-Werror", "-I", str(KIT), str(KIT / "slave_host.cpp"), "-o", str(exe)], check=True)
    return exe


class CppMeterTransport:
    def __init__(self, exe):
        self.p = subprocess.Popen([str(exe)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
        self.t = 0

    def at(self, ms):
        self.t = ms
        self.p.stdin.write(f"T {ms}\n")

    def read_registers(self, addr, start, count):
        self.p.stdin.write(f"R {d.build_read_request(addr, start, count).hex()}\n")
        self.p.stdin.flush()
        line = self.p.stdout.readline().strip()
        assert line != "-", "đồng hồ giả C++ im lặng"
        return d.parse_read_response(bytes.fromhex(line), addr, count)

    def close(self):
        self.p.stdin.close()
        self.p.wait(5)


def snap(tr):
    c = d.DtsuClient(tr, addr=1)
    c.read_ratios()  # như app khi bấm Kết nối: đọc tỉ số CT trước
    return c.read()


def test_python_slave_read_by_app_values():
    now = [1000.0]
    m = pc_slave.Meter(clock=lambda: now[0])
    now[0] += 30  # sin(2*pi*30/120) = 1 -> 110 kW
    s = snap(PyMeterTransport(m, lambda: now[0]))
    assert s.p_kw == pytest.approx(110.0, abs=0.05)
    assert s.ia == pytest.approx(110e3 / (3 * 230 * 0.96) * 1.0, rel=0.02)
    assert s.hz == pytest.approx(50.02, abs=0.001)
    assert s.pf == pytest.approx(0.96, abs=0.001)
    assert s.ct_ratio == 80


@pytest.mark.parametrize("t", [0, 5_000, 30_000, 60_000, 90_000, 125_000])
def test_cpp_slave_matches_python_slave(host, t):
    cpp = CppMeterTransport(host)
    try:
        now = [500.0]
        m = pc_slave.Meter(clock=lambda: now[0])
        now[0] += t / 1000.0
        sp = snap(PyMeterTransport(m, lambda: now[0]))
        cpp.at(t)
        sc = snap(cpp)
        for f in ("ua", "ub", "uc", "ia", "ib", "ic", "p_kw", "pf", "hz", "kwh"):
            assert getattr(sc, f) == pytest.approx(getattr(sp, f), rel=1e-4, abs=1e-3), (t, f)
    finally:
        cpp.close()


def test_cpp_slave_ignores_garbage_echo_and_other_address(host):
    p = subprocess.Popen([str(host)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
    req = d.build_read_request(1, 0x2006, 6)
    other = d.build_read_request(7, 0x2006, 6)
    bad = req[:-1] + bytes([req[-1] ^ 0xFF])

    def ask(b):
        p.stdin.write(f"R {b.hex()}\n")
        p.stdin.flush()
        return p.stdout.readline().strip()

    p.stdin.write("T 1000\n")
    assert ask(other) == "-"
    assert ask(bad) == "-"
    assert ask(b"\xff\x00\x13" + req) != "-"  # rác đứng trước khung vẫn được đồng bộ lại
    p.stdin.close()
    p.wait(5)


def _pty_pair(tmp_path):
    tty = pytest.importorskip("tty", reason="cần pty, chỉ có trên Linux/macOS")
    m, s = os.openpty()
    tty.setraw(s)
    return m, s


def test_pc_slave_main_loop_logic_over_pty_with_app(tmp_path):
    """Dùng đúng Framer + Meter của pc_slave qua một cổng ảo, đọc bằng SerialTransport của app."""
    m, s = _pty_pair(tmp_path)
    link = tmp_path / "ttyV"
    os.symlink(os.ttyname(s), link)
    stop = threading.Event()
    meter, framer = pc_slave.Meter(), pc_slave.Framer()

    def serve():
        import select
        while not stop.is_set():
            r, _, _ = select.select([m], [], [], 0.05)
            if r:
                for req in framer.feed(os.read(m, 64), time.monotonic()):
                    resp = meter.answer(req)
                    if resp:
                        os.write(m, resp)

    th = threading.Thread(target=serve, daemon=True)
    th.start()
    try:
        tr = d.SerialTransport(str(link), 9600)
        c = d.DtsuClient(tr, addr=1)
        c.read_ratios()
        for _ in range(5):
            x = c.read()
            assert 9 < x.p_kw < 111
        assert meter.responses >= 20
        tr.close()
    finally:
        stop.set()
        th.join(2)


def test_firmware_core_reads_pc_slave_over_pty(tmp_path):
    """Lõi firmware C++ (mã thật chạy trên ESP32) đọc đồng hồ giả Python qua cổng nối tiếp ảo."""
    pytest.importorskip("termios", reason="pty_reader.cpp cần termios, chỉ có trên Linux/macOS")
    exe = tmp_path / "pty_reader"
    subprocess.run(["g++", "-std=gnu++11", "-O1", "-Wall", "-Wextra", "-Werror", "-I", str(ROOT / "firmware" / "esp32_power_logger"),
                    str(KIT / "pty_reader.cpp"), "-o", str(exe)], check=True)
    m, s = _pty_pair(tmp_path)
    port = os.ttyname(s)
    stop = threading.Event()
    meter, framer = pc_slave.Meter(), pc_slave.Framer()

    def serve():
        import select
        while not stop.is_set():
            r, _, _ = select.select([m], [], [], 0.05)
            if r:
                for req in framer.feed(os.read(m, 64), time.monotonic()):
                    resp = meter.answer(req)
                    if resp:
                        os.write(m, resp)

    th = threading.Thread(target=serve, daemon=True)
    th.start()
    try:
        out = subprocess.run([str(exe), port, "4"], capture_output=True, text=True, timeout=30)
    finally:
        stop.set()
        th.join(2)
    assert out.returncode == 0, out.stdout + out.stderr
    lines = [l for l in out.stdout.splitlines() if l.startswith("OK")]
    assert len(lines) >= 3, out.stdout
    # "OK p_kw=.. ia=.. ct=.."
    first = dict(kv.split("=") for kv in lines[0].split()[1:])
    assert float(first["ct"]) == 80
    assert 9 < float(first["p"]) < 111
