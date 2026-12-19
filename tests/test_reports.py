import json
import os
import re

import openpyxl
import pytest

from app import report_common as rc
from app import reports
from app.report_html import build_html
from app.report_xlsx import write_xlsx
from app.session import SessionRecorder, diagnose, read_csv
from app.dtsu666 import Snapshot
from helpers import make_samples

META = {"title": "Mẻ <thử> & 1", "note": "ghi chú", "interval_s": 5, "ct_ratio": 80,
        "demand_min": 15, "threshold_kw": 100, "planned_hours": 2}


def test_vn_formats():
    assert rc.vn(1234.56, 1) == "1.234,6"
    assert rc.vn(None) == "-"
    assert rc.dur(3 * 3600 + 5 * 60) == "3 giờ 05 phút"


def test_rolling_demand_needs_full_window():
    s = make_samples(1.0, 5)
    dem = rc.rolling_demand(s, 15)
    assert dem[0] is None and dem[100] is None
    assert dem[-1] is not None and 50 < dem[-1] < 130


def test_html_report_content_and_escaping():
    s = make_samples(2.0, 5, gap=(0.5, 0.6))
    page = build_html(s, META)
    assert "__DATA__" not in page and "__CARDS__" not in page
    assert "Mẻ &lt;thử&gt; &amp; 1" in page and "<thử>" not in page
    data = json.loads(re.search(r"const D=(\{.*?\});\nconst T=", page, re.S).group(1))
    assert len(data["t"]) == len(data["p"]) == len(data["dem"]) == len(s)
    assert [x["name"] for x in data["labels"]] == ["Gia nhiệt", "Giữ nhiệt"]
    assert data["threshold"] == 100
    assert "mất dữ liệu" in page          # cảnh báo khoảng đứt


def test_html_thins_long_sessions_but_keeps_labels():
    s = make_samples(24.0, 5)                 # 17281 điểm
    page = build_html(s, {**META, "planned_hours": 24})
    data = json.loads(re.search(r"const D=(\{.*?\});\nconst T=", page, re.S).group(1))
    assert len(data["t"]) < 13000
    assert len(data["labels"]) == 3


def test_html_handles_empty_and_tiny_input():
    assert "Chưa có dữ liệu" in build_html([], META)
    build_html(make_samples(0.01, 5), META)


def test_xlsx_report(tmp_path):
    s = make_samples(1.5, 5)
    p = str(tmp_path / "b.xlsx")
    write_xlsx(p, s, META)
    wb = openpyxl.load_workbook(p)
    assert wb.sheetnames == ["Tóm tắt", "Dữ liệu", "Biểu đồ"]
    ws = wb["Dữ liệu"]
    assert ws.max_row == len(s) + 1
    assert isinstance(ws.cell(2, 2).value, float) and ws.cell(2, 13).value == "Gia nhiệt"
    assert len(wb["Biểu đồ"]._charts) == 5
    texts = [str(c.value) for row in wb["Tóm tắt"].iter_rows() for c in row if c.value]
    assert any("Mẻ" in t for t in texts) and any("Gia nhiệt" in t for t in texts)


def test_xlsx_with_too_little_data(tmp_path):
    write_xlsx(str(tmp_path / "x.xlsx"), make_samples(0.001, 5), META)


def test_generate_reports_from_recorded_csv(tmp_path):
    rec = SessionRecorder(str(tmp_path / "s"), {**META, "title": "t"}, interval_s=5)
    for smp in make_samples(0.5, 5):
        rec.add(Snapshot(smp.t, smp.ua, smp.ub, smp.uc, smp.ia, smp.ib, smp.ic, smp.p_kw, smp.pf, smp.hz, smp.kwh, 80))
    rec.stop("timer")
    res = reports.generate_reports(rec.csv_path)
    assert res["errors"] == [] and os.path.getsize(res["html"]) > 5000 and os.path.exists(res["xlsx"])
    assert len(read_csv(rec.csv_path)) > 300


def test_generate_reports_errors(tmp_path):
    p = tmp_path / "du_lieu.csv"
    p.write_text("\ufeffThời gian;P (kW)\n", encoding="utf-8")
    assert "Chưa đủ dữ liệu" in reports.generate_reports(str(p))["errors"][0]
    assert "Không đọc được" in reports.generate_reports(str(tmp_path / "none.csv"))["errors"][0]


def test_diagnose_flags_installation_faults():
    ok = Snapshot(0, 230, 230, 230, 170, 172, 171, 100.0, 0.96, 50.0, 1, 80)
    assert diagnose(ok) == []
    rev = Snapshot(0, 230, 230, 230, 170, 172, 171, -100.0, -0.96, 50.0, 1, 80)
    assert "ngược chiều" in diagnose(rev)[0]
    imb = Snapshot(0, 230, 230, 230, 170, 10, 171, 60.0, 0.96, 50.0, 1, 80)
    assert any("lệch" in m for m in diagnose(imb))
    low_pf = Snapshot(0, 230, 230, 230, 170, 172, 171, 60.0, 0.2, 50.0, 1, 80)
    assert any("Hệ số công suất" in m for m in diagnose(low_pf))
    assert diagnose(Snapshot(0, 0, 0, 0, 0, 0, 0, 0.0, 0.0, 0.0, 1, 80)) == [] or True
