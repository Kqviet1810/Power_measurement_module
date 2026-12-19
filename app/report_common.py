"""Hàm dùng chung cho báo cáo HTML và Excel."""
from __future__ import annotations

import calendar
from collections import deque
from datetime import datetime
from typing import Optional

from .session import Sample, TS_FORMAT, analyze, energy_check


def vn(x: Optional[float], d: int = 1) -> str:
    """Số kiểu Việt Nam: 1.234,5"""
    if x is None:
        return "-"
    s = f"{x:,.{d}f}"
    return s.replace(",", "\0").replace(".", ",").replace("\0", ".")


def dur(seconds: float) -> str:
    seconds = max(0, int(round(seconds)))
    h, rem = divmod(seconds, 3600)
    return f"{h} giờ {rem // 60:02d} phút"


def clock(t: Optional[float], with_date: bool = True) -> str:
    if t is None:
        return "-"
    return datetime.fromtimestamp(t).strftime("%d/%m/%Y %H:%M:%S" if with_date else "%H:%M:%S")


def wall(t: float) -> int:
    """Giờ trên đồng hồ của máy đo, quy thành mốc UTC giả để trình duyệt ở múi giờ nào cũng hiện đúng."""
    return calendar.timegm(datetime.fromtimestamp(t).timetuple())


def rolling_demand(samples: list[Sample], window_min: float) -> list[Optional[float]]:
    """Công suất trung bình trượt (kW). None cho tới khi đủ cửa sổ."""
    win = window_min * 60.0
    q: deque[tuple[float, float]] = deque()
    total = 0.0
    out: list[Optional[float]] = []
    for s in samples:
        if q and s.t - q[-1][0] > max(win / 3, 60):      # có khoảng đứt dữ liệu thì tính lại
            q.clear()
            total = 0.0
        q.append((s.t, s.p_kw))
        total += s.p_kw
        while q and s.t - q[0][0] > win:
            total -= q.popleft()[1]
        out.append(total / len(q) if q[-1][0] - q[0][0] >= win * 0.95 else None)
    return out


def build_context(samples: list[Sample], meta: dict) -> dict:
    """Gom số liệu và cảnh báo dùng cho cả hai loại báo cáo."""
    interval = float(meta.get("interval_s") or 0) or None
    demand_min = float(meta.get("demand_min") or 15)
    threshold = float(meta.get("threshold_kw") or 0)
    st = analyze(samples, interval, demand_min, threshold)
    ct = float(meta.get("ct_ratio") or 1)
    warnings: list[str] = []
    if st["kwh_meter"] is not None:
        msg = energy_check(st["kwh_meter"], st["kwh_integral"], ct)
        if msg:
            warnings.append(msg)
    if st["gaps"]:
        warnings.append(f"Có {st['gaps']} lần mất dữ liệu (đồng hồ không phản hồi hoặc máy tính tạm dừng). "
                        "Các đoạn đứt không được tính vào kWh tích phân.")
    if meta.get("stop_reason") == "user":
        warnings.append("Phiên đo được dừng thủ công trước khi hết giờ hẹn.")
    planned = float(meta.get("planned_hours") or 0)
    if planned and st["elapsed_s"] < planned * 3600 * 0.98 and meta.get("stop_reason") != "user":
        warnings.append(f"Dữ liệu chỉ kéo dài {dur(st['elapsed_s'])}, ngắn hơn thời gian hẹn {planned:g} giờ.")
    return {
        "title": meta.get("title") or "Báo cáo đo công suất lò VTB-669",
        "note": meta.get("note") or "",
        "stats": st,
        "demand": rolling_demand(samples, demand_min),
        "demand_min": demand_min,
        "threshold": threshold,
        "ct": ct,
        "warnings": warnings,
        "meta": meta,
    }
