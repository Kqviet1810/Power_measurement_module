import time

import pytest

from app import dtsu666 as d
from app import power, worker
from app.session import SessionRecorder, read_csv
from app.settings import Settings, load, save


def wait_for(cond, timeout=8.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


def test_worker_demo_reads_and_records(tmp_path):
    w = worker.MeterWorker(Settings(demo=True))
    rec = SessionRecorder(str(tmp_path), {}, interval_s=1)
    w.set_recorder(rec)
    w.start()
    assert wait_for(lambda: len(w.history) >= 3)
    w.stop()
    w.join(3)
    rec.stop()
    assert w.status == "ok" and w.ct_ratio == 80
    assert len(read_csv(rec.csv_path)) >= 2


def test_worker_reconnects_after_loss(monkeypatch):
    state = {"n": 0, "opened": 0}

    class Flaky(d.SimTransport):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            state["opened"] += 1

        def read_registers(self, addr, start, count):
            state["n"] += 1
            if state["opened"] == 1 and 12 <= state["n"] < 60:
                raise d.ModbusTimeout("mất tín hiệu")
            return super().read_registers(addr, start, count)

    monkeypatch.setattr(worker, "SimTransport", Flaky)
    monkeypatch.setattr(d.DtsuClient, "_read", lambda self, s, c: self.transport.read_registers(self.addr, s, c))
    w = worker.MeterWorker(Settings(demo=True))
    seen = set()
    w.start()
    assert wait_for(lambda: (seen.add(w.status) or "lost" in seen), 10)
    assert wait_for(lambda: state["opened"] >= 2 and w.status == "ok", 12)
    w.stop()
    w.join(3)
    assert "ok" in seen


def test_worker_reports_missing_port():
    w = worker.MeterWorker(Settings(demo=False, port=""))
    w.start()
    assert wait_for(lambda: w.error != "")
    w.stop()
    assert "cổng COM" in w.error


def test_friendly_errors():
    assert "COM" in worker.friendly_error(Exception("could not open port 'COM3': PermissionError"))


def test_power_functions_are_safe_off_windows():
    k = power.KeepAwake()
    k.start()
    assert k.active
    k.stop()
    assert not k.active
    if not power.IS_WIN:
        assert power.idle_seconds() is None and power.on_battery() is None and power.sleep_now() is False


def test_settings_roundtrip_and_bad_values(tmp_path):
    s = Settings(port="COM7", hours=12, threshold_kw=150.0)
    save(str(tmp_path), s)
    t = load(str(tmp_path))
    assert (t.port, t.hours, t.threshold_kw) == ("COM7", 12, 150.0)
    (tmp_path / "cai_dat.json").write_text('{"hours": "abc", "baud": 4800, "zzz": 1}', encoding="utf-8")
    t = load(str(tmp_path))
    assert t.hours == 8 and t.baud == 4800
    (tmp_path / "cai_dat.json").write_text("không phải json", encoding="utf-8")
    assert load(str(tmp_path)).hours == 8
