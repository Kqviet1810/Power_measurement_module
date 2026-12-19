import struct

import pytest

from app import dtsu666 as d
from app import session as ss


class Clock:
    def __init__(self, t=1_800_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


def make_frame(addr, regs):
    body = bytes([addr, 3, len(regs) * 2]) + struct.pack(f">{len(regs)}H", *regs)
    return body + struct.pack("<H", d.crc16(body))


def test_crc_known_vector():
    assert d.crc16(bytes([1, 3, 0, 0, 0, 10])) == 0xCDC5
    assert d.build_read_request(1, 0, 10) == bytes([1, 3, 0, 0, 0, 10, 0xC5, 0xCD])


def test_request_for_voltage_block():
    req = d.build_read_request(1, 0x2006, 20)
    assert req[:6] == bytes([1, 3, 0x20, 0x06, 0, 20])
    assert d.crc16(req[:-2]) == struct.unpack("<H", req[-2:])[0]


def test_parse_ok_and_errors():
    frame = make_frame(1, [0x4510, 0x8000])
    assert d.parse_read_response(frame, 1, 2) == [0x4510, 0x8000]
    assert d.regs_to_float(0x4510, 0x8000) == 2312.0
    bad = frame[:-1] + bytes([frame[-1] ^ 0xFF])
    with pytest.raises(d.ModbusError, match="CRC"):
        d.parse_read_response(bad, 1, 2)
    with pytest.raises(d.ModbusError, match="địa chỉ"):
        d.parse_read_response(make_frame(2, [1, 2]), 1, 2)
    exc = bytes([1, 0x83, 2])
    exc += struct.pack("<H", d.crc16(exc))
    with pytest.raises(d.ModbusError, match="mã 2"):
        d.parse_read_response(exc, 1, 2)
    with pytest.raises(d.ModbusTimeout):
        d.parse_read_response(b"", 1, 2)


def test_float_roundtrip():
    for v in (0.0, 1.5, -3.25, 2312.0, 123456.5):
        assert d.regs_to_float(*d.float_to_regs(v)) == pytest.approx(v)
    hi, lo = d.float_to_regs(231.2)
    assert d.regs_to_float(lo, hi, swap_words=True) == pytest.approx(231.2, rel=1e-6)


class FakeSerial:
    def __init__(self, reply=b""):
        self.reply = bytearray(reply)
        self.written = b""

    def reset_input_buffer(self):
        pass

    def write(self, b):
        self.written += b

    def flush(self):
        pass

    def read(self, n):
        out = bytes(self.reply[:n])
        del self.reply[:n]
        return out

    def close(self):
        pass


def fake_transport(reply, timeout=0.3):
    import threading
    t = d.SerialTransport.__new__(d.SerialTransport)
    t.timeout = timeout
    t._lock = threading.Lock()
    t.ser = FakeSerial(reply)
    return t


def test_serial_transport_reads_and_timeouts():
    t = fake_transport(make_frame(1, [0x4510, 0x8000]))
    assert t.read_registers(1, 0x2006, 2) == [0x4510, 0x8000]
    assert t.ser.written == d.build_read_request(1, 0x2006, 2)
    with pytest.raises(d.ModbusTimeout):
        fake_transport(b"").read_registers(1, 0x2006, 2)
    with pytest.raises(d.ModbusTimeout):
        fake_transport(make_frame(1, [1, 2])[:6]).read_registers(1, 0, 2)
    exc = bytes([1, 0x83, 2])
    exc += struct.pack("<H", d.crc16(exc))
    with pytest.raises(d.ModbusError, match="mã 2"):
        fake_transport(exc).read_registers(1, 0, 2)


def test_client_with_simulator():
    clk = Clock()
    sim = d.SimTransport(clock=clk, seed=1)
    c = d.DtsuClient(sim)
    assert c.read_ratios() == (80.0, 1.0)
    clk.t += 200
    s = c.read()
    assert 80 < s.p_kw < 125
    expected_i = s.p_kw * 1000 / (3 * 230 * 0.96)
    assert s.ia == pytest.approx(expected_i, rel=0.05)
    assert 228 < s.ua < 232 and s.pf == pytest.approx(0.96)
    assert 49.9 < s.hz < 50.1
    k1 = s.kwh
    clk.t += 3600
    assert c.read().kwh > k1 + 50


def test_client_scaling_switches():
    clk = Clock()
    clk.t += 0
    sim = d.SimTransport(clock=clk, seed=2)
    c = d.DtsuClient(sim, scale_secondary=False)
    c.read_ratios()
    clk.t += 200
    s = c.read()
    assert s.p_kw < 3 and s.ia < 3          # giá trị thứ cấp thô, chưa nhân CT
    c2 = d.DtsuClient(d.SimTransport(clock=clk, seed=2), scale_energy=True)
    c2.read_ratios()
    assert c2.read().kwh == pytest.approx(1234.5 * 80, rel=0.01)


def test_word_order_detection():
    class Swapped:
        def read_registers(self, addr, start, count):
            hi, lo = d.float_to_regs(2300.0)
            return [lo, hi]

        def close(self):
            pass

    c = d.DtsuClient(Swapped())
    assert c.detect_word_order() is True
    c2 = d.DtsuClient(d.SimTransport(clock=Clock()))
    assert c2.detect_word_order() is False


def test_client_retries_then_raises():
    class Flaky:
        n = 0

        def read_registers(self, addr, start, count):
            Flaky.n += 1
            raise d.ModbusTimeout("x")

        def close(self):
            pass

    c = d.DtsuClient(Flaky(), retries=2)
    with pytest.raises(d.ModbusTimeout):
        c.read_ratios()
    assert Flaky.n == 3


def mk(t, p, label="", kwh=0.0, ia=100.0):
    return ss.Sample(t, p, kwh, ia, ia, ia, 230, 230, 230, 0.95, 50, label)


@pytest.mark.parametrize("fmt", [(";", ","), (",", ".")])
def test_csv_roundtrip(tmp_path, monkeypatch, fmt):
    monkeypatch.setattr(ss, "csv_format", lambda: fmt)
    rec = ss.SessionRecorder(str(tmp_path), {"title": "t"}, interval_s=5)
    t0 = 1_800_000_000.0
    sim = d.SimTransport(clock=lambda: t0 + 100, seed=3)
    c = d.DtsuClient(sim)
    c.read_ratios()
    snap = c.read()
    snap.t = t0
    assert rec.add(snap)
    snap.t = t0 + 2
    assert not rec.add(snap)           # chưa tới chu kỳ
    rec.mark("Gia nhiệt")
    snap.t = t0 + 3
    assert rec.add(snap)               # nhãn ép ghi ngay
    snap.t = t0 + 8.1
    assert rec.add(snap)
    rec.stop("test")
    rows = ss.read_csv(rec.csv_path)
    assert len(rows) == 3
    assert rows[1].label == "Gia nhiệt" and rows[0].label == "" and rows[2].label == ""
    assert rows[0].p_kw == pytest.approx(snap.p_kw, abs=0.001)
    assert rows[0].ia == pytest.approx(snap.ia, abs=0.01)
    head = open(rec.csv_path, encoding="utf-8-sig").readline()
    assert head.startswith("Thời gian" + fmt[0])
    assert ss.load_meta(rec.csv_path)["stop_reason"] == "test"


def test_recorder_stops_at_end_time(tmp_path):
    t0 = 1_800_000_000.0
    rec = ss.SessionRecorder(str(tmp_path), {}, interval_s=1, end_time=t0 + 10)
    snap = d.Snapshot(t0, 230, 230, 230, 1, 1, 1, 1.0, 0.9, 50, 1.0, 80)
    assert rec.add(snap)
    snap.t = t0 + 11
    assert not rec.add(snap)
    rec.stop()
    assert not rec.add(snap)


def test_read_csv_tolerates_truncated_last_line(tmp_path):
    p = tmp_path / "x.csv"
    p.write_text("\ufeff" + ";".join(ss.HEADER) + "\n"
                 "2026-12-19 08:00:00;10,5;100,00;1;1;1;230;230;230;0,95;50;\n"
                 "2026-12-19 08:00:05;11,5;100,01;1;1", encoding="utf-8")
    rows = ss.read_csv(str(p))
    assert len(rows) == 1 and rows[0].p_kw == 10.5


def test_stats_integral_peak_and_gaps():
    t0 = 1_800_000_000.0
    samples = [mk(t0 + 5 * i, 100.0) for i in range(721)]   # 1 giờ 100 kW
    r = ss.analyze(samples, interval_s=5)
    assert r["kwh_integral"] == pytest.approx(100.0, rel=1e-6)
    assert r["avg_kw"] == pytest.approx(100.0)
    assert r["peak_kw"] == 100.0 and r["elapsed_s"] == 3600
    gap = [mk(t0, 50), mk(t0 + 5, 50), mk(t0 + 3600, 50), mk(t0 + 3605, 50)]
    g = ss.analyze(gap, interval_s=5)
    assert g["gaps"] == 1 and g["kwh_integral"] == pytest.approx(50 * 10 / 3600)


def test_demand_window_and_threshold():
    t0 = 1_800_000_000.0
    samples = [mk(t0 + 5 * i, 50.0 if i < 360 else 150.0) for i in range(720)]
    r = ss.analyze(samples, interval_s=5, demand_min=15, threshold_kw=100)
    assert r["peak_demand"] == pytest.approx(150.0, rel=0.02)
    assert r["above_threshold_s"] > 0
    short = ss.analyze(samples[:100], interval_s=5, demand_min=15)
    assert short["peak_demand"] is None     # chưa đủ 15 phút thì chưa có demand


def test_segments_by_label():
    t0 = 1_800_000_000.0
    samples = []
    for i in range(0, 721):
        label = "Gia nhiệt" if i == 0 else ("Giữ nhiệt" if i == 360 else "")
        samples.append(mk(t0 + 5 * i, 100.0 if i < 360 else 40.0, label))
    segs = ss.analyze(samples, interval_s=5)["segments"]
    assert [s["name"] for s in segs] == ["Gia nhiệt", "Giữ nhiệt"]
    assert segs[0]["kwh"] == pytest.approx(100 * 1795 / 3600, rel=0.01)
    assert segs[1]["avg_kw"] == pytest.approx(40.0)
    assert segs[0]["duration_s"] == pytest.approx(1800)
    unnamed = ss.analyze([mk(t0, 10), mk(t0 + 5, 10)], interval_s=5)["segments"]
    assert unnamed[0]["name"] == "Bắt đầu"


def test_energy_check_messages():
    assert ss.energy_check(100.0, 100.0, 80) is None
    assert ss.energy_check(0.5, 0.4, 80) is None
    m = ss.energy_check(1.25, 100.0, 80)
    assert m and "tỉ số CT" in m and "Nhân kWh" in m
    assert ss.energy_check(1000.0, 100.0, 1) is not None
