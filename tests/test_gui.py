import os
import time

import pytest

tk = pytest.importorskip("tkinter")

from app import power
from app.settings import Settings


@pytest.fixture
def app(tmp_path):
    from app.gui import App
    try:
        a = App(str(tmp_path), Settings(demo=True, interval_s=1))
    except tk.TclError:
        pytest.skip("không có màn hình ảo")
    yield a
    try:
        a.destroy()
    except tk.TclError:
        pass


def pump(a, seconds):
    end = time.time() + seconds
    while time.time() < end:
        a.update()
        time.sleep(0.02)


def test_full_measurement_flow_with_timer(app, tmp_path):
    app.toggle_connect()
    pump(app, 2.5)
    assert app.worker.status == "ok"
    app.start_measure(duration_s=4)
    assert app.keep.active
    app.v_label.set("Gia nhiệt")
    app.mark()
    pump(app, 6.5)
    assert app.rec is None and not app.keep.active          # hết giờ: dừng ghi và nhả giữ thức
    pump(app, 3)
    res = app.report_res
    assert res["errors"] == [] and os.path.exists(res["html"]) and os.path.exists(res["xlsx"])
    assert "Gia nhiệt" in open(res["html"], encoding="utf-8").read()
    assert "Lỗi giao diện" not in app.v_info.get()


def test_start_refused_when_not_connected(app, monkeypatch):
    from tkinter import messagebox
    shown = []
    monkeypatch.setattr(messagebox, "showwarning", lambda *a, **k: shown.append(a))
    app.start_measure(duration_s=5)
    assert shown and app.rec is None


def test_sleep_when_idle_after_timer(app, monkeypatch):
    calls = []
    monkeypatch.setattr(power, "idle_seconds", lambda: 600.0)
    monkeypatch.setattr(power, "sleep_now", lambda: calls.append(1) or True)
    app.s.idle_minutes = 5
    app.begin_sleep_wait()
    app.tick()
    st = app.sleep_state
    assert st and st["countdown"] == 60
    st["last"] -= 61
    app._sleep_poll()
    assert calls == [1] and app.sleep_state is None


def test_sleep_cancelled_when_user_moves_mouse(app, monkeypatch):
    calls = []
    idle = {"v": 600.0}
    monkeypatch.setattr(power, "idle_seconds", lambda: idle["v"])
    monkeypatch.setattr(power, "sleep_now", lambda: calls.append(1) or True)
    app.begin_sleep_wait()
    app._sleep_poll()
    assert app.sleep_state["countdown"] == 60
    idle["v"] = 0.5
    app._sleep_poll()
    assert app.sleep_state is None and calls == []


def test_no_sleep_if_user_was_active(app, monkeypatch):
    calls = []
    monkeypatch.setattr(power, "idle_seconds", lambda: 30.0)
    monkeypatch.setattr(power, "sleep_now", lambda: calls.append(1) or True)
    app.s.idle_minutes = 5
    app.begin_sleep_wait()
    app._sleep_poll()
    assert app.sleep_state["countdown"] is None and calls == []


def test_report_button_toggles(app):
    app.show_report_btn(True)
    app.update()
    assert app.btn_report.winfo_ismapped()
    app.show_report_btn(False)
    app.update()
    assert not app.btn_report.winfo_ismapped()
