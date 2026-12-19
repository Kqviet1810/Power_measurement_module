"""Báo cáo Excel: sheet tóm tắt, sheet dữ liệu và sheet biểu đồ."""
from __future__ import annotations

from datetime import datetime

from openpyxl import Workbook
from openpyxl.chart import LineChart, Reference
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from . import __version__
from .report_common import build_context, clock, dur
from .session import Sample

COLORS = ["257DE0", "F47230", "00B894", "6A4CE2"]
DATA_COLS = ["Thời gian", "P (kW)", f"Demand (kW)", "Điện năng (kWh)", "Ia (A)", "Ib (A)", "Ic (A)",
             "Ua (V)", "Ub (V)", "Uc (V)", "PF", "Tần số (Hz)", "Nhãn"]


def write_xlsx(path: str, samples: list[Sample], meta: dict) -> None:
    ctx = build_context(samples, meta)
    st = ctx["stats"]
    wb = Workbook()
    bold = Font(bold=True)
    head_fill = PatternFill("solid", fgColor="E8EEF6")

    # --- Tóm tắt
    ws = wb.active
    ws.title = "Tóm tắt"
    ws["A1"] = ctx["title"]
    ws["A1"].font = Font(bold=True, size=16)
    r = 3
    rows = [
        ("Bắt đầu", clock(st["start_t"])), ("Kết thúc", clock(st["end_t"])),
        ("Thời gian đo", dur(st["elapsed_s"])), ("Chu kỳ ghi (giây)", st["interval_s"]),
        ("Số điểm dữ liệu", st["samples"]),
        ("Điện năng tiêu thụ theo đồng hồ (kWh)", None if st["kwh_meter"] is None else round(st["kwh_meter"], 2)),
        ("Điện năng tính từ công suất (kWh)", round(st["kwh_integral"], 2)),
        ("Công suất đỉnh (kW)", round(st["peak_kw"], 2)), ("Lúc", clock(st["peak_kw_t"])),
        ("Công suất trung bình (kW)", round(st["avg_kw"], 2)),
        (f"Demand {ctx['demand_min']:g} phút đỉnh (kW)", None if st["peak_demand"] is None else round(st["peak_demand"], 2)),
        ("Lúc", clock(st["peak_demand_t"]) if st["peak_demand"] is not None else "-"),
        ("Hệ số công suất trung bình", None if st["avg_pf"] is None else round(st["avg_pf"], 3)),
        ("Dòng đỉnh Ia (A)", round(st["peak_i"][0], 1)), ("Dòng đỉnh Ib (A)", round(st["peak_i"][1], 1)),
        ("Dòng đỉnh Ic (A)", round(st["peak_i"][2], 1)),
    ]
    if ctx["threshold"] > 0:
        rows.append((f"Thời gian demand vượt {ctx['threshold']:g} kW", dur(st["above_threshold_s"])))
    if ctx["note"]:
        rows.insert(0, ("Ghi chú", ctx["note"]))
    for k, v in rows:
        ws.cell(r, 1, k).font = bold
        ws.cell(r, 2, v)
        ws.cell(r, 2).alignment = Alignment(horizontal="left")
        r += 1
    for w in ctx["warnings"]:
        r += 1
        ws.cell(r, 1, "Lưu ý: " + w).font = Font(color="8A5A00")
    if len(st["segments"]) > 1 or (st["segments"] and st["segments"][0]["name"] != "Bắt đầu"):
        r += 2
        ws.cell(r, 1, "Theo giai đoạn").font = Font(bold=True, size=13)
        r += 1
        for j, h in enumerate(["Giai đoạn", "Bắt đầu", "Thời lượng", "kWh", "kW TB", "kW đỉnh"], 1):
            c = ws.cell(r, j, h)
            c.font, c.fill = bold, head_fill
        for g in st["segments"]:
            r += 1
            for j, v in enumerate([g["name"], clock(g["start_t"], False), dur(g["duration_s"]),
                                   round(g["kwh"], 2), round(g["avg_kw"], 2), round(g["peak_kw"], 2)], 1):
                ws.cell(r, j, v)
    ws.column_dimensions["A"].width = 46
    ws.column_dimensions["B"].width = 26
    for col in "CDEF":
        ws.column_dimensions[col].width = 16

    # --- Dữ liệu
    wd = wb.create_sheet("Dữ liệu")
    wd.append(DATA_COLS)
    for c in wd[1]:
        c.font, c.fill = bold, head_fill
    for s, dm in zip(samples, ctx["demand"]):
        wd.append([datetime.fromtimestamp(s.t), round(s.p_kw, 3), None if dm is None else round(dm, 3),
                   round(s.kwh, 2), round(s.ia, 2), round(s.ib, 2), round(s.ic, 2),
                   round(s.ua, 1), round(s.ub, 1), round(s.uc, 1), round(s.pf, 3), round(s.hz, 2),
                   s.label or None])
    n = len(samples)
    for row in wd.iter_rows(min_row=2, max_row=n + 1, min_col=1, max_col=1):
        row[0].number_format = "dd/mm/yyyy hh:mm:ss"
    wd.column_dimensions["A"].width = 21
    for j in range(2, 13):
        wd.column_dimensions[get_column_letter(j)].width = 13
    wd.column_dimensions["M"].width = 20
    wd.freeze_panes = "B2"

    # --- Biểu đồ
    wc = wb.create_sheet("Biểu đồ")
    if n >= 2:
        skip = max(1, n // 8)

        def chart(title, cols, ytitle, anchor, y_min=None, y_max=None):
            ch = LineChart()
            ch.title = title
            ch.height, ch.width = 8.5, 26
            ch.y_axis.title = ytitle
            ch.x_axis.number_format = "hh:mm"
            ch.x_axis.tickLblSkip = skip
            ch.x_axis.tickMarkSkip = skip
            ch.x_axis.delete = False
            ch.y_axis.delete = False
            if y_min is not None:
                ch.y_axis.scaling.min = y_min
            if y_max is not None:
                ch.y_axis.scaling.max = y_max
            for k, col in enumerate(cols):
                ch.add_data(Reference(wd, min_col=col, min_row=1, max_row=n + 1), titles_from_data=True)
                s = ch.series[k]
                s.smooth = False
                s.marker.symbol = "none"
                s.graphicalProperties.line.width = 15000
                s.graphicalProperties.line.solidFill = COLORS[k % len(COLORS)]
                if k == 1:
                    s.graphicalProperties.line.dashStyle = "sysDot"
                elif k == 2:
                    s.graphicalProperties.line.dashStyle = "dash"
            ch.set_categories(Reference(wd, min_col=1, min_row=2, max_row=n + 1))
            wc.add_chart(ch, anchor)

        chart("Công suất (kW)", [2, 3], "kW", "A1", y_min=0)
        chart("Dòng điện 3 pha (A)", [5, 6, 7], "A", "A19", y_min=0)
        chart("Điện năng (kWh)", [4], "kWh", "A37")
        chart("Hệ số công suất PF", [11], "PF", "A55", y_min=0, y_max=1)
        chart("Điện áp pha (V)", [8, 9, 10], "V", "A73")
    else:
        wc["A1"] = "Chưa có đủ dữ liệu để vẽ biểu đồ."
    wb.properties.creator = f"Đo công suất lò VTB-669 v{__version__}"
    wb.save(path)
