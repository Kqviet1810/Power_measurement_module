"""Ghi dữ liệu phiên đo, thống kê và đọc lại file CSV."""
from __future__ import annotations

import csv
import json
import locale
import math
import os
import statistics
import threading
from collections import deque
from dataclasses import dataclass
from datetime import datetime
from typing import Iterable, Optional

from .dtsu666 import Snapshot

HEADER = ["Thời gian", "P (kW)", "Điện năng (kWh)", "Ia (A)", "Ib (A)", "Ic (A)",
          "Ua (V)", "Ub (V)", "Uc (V)", "PF", "Tần số (Hz)", "Nhãn"]
TS_FORMAT = "%Y-%m-%d %H:%M:%S"


@dataclass
class Sample:
    t: float
    p_kw: float
    kwh: float
    ia: float
    ib: float
    ic: float
    ua: float
    ub: float
    uc: float
    pf: float
    hz: float
    label: str = ""

    @classmethod
    def from_snapshot(cls, s: Snapshot, label: str = "") -> "Sample":
        return cls(s.t, s.p_kw, s.kwh, s.ia, s.ib, s.ic, s.ua, s.ub, s.uc, s.pf, s.hz, label)


def csv_format() -> tuple[str, str]:
    """(dấu phân cách cột, dấu thập phân) hợp với Excel trên máy này.

    Excel tiếng Việt dùng dấu phẩy thập phân và dấu chấm phẩy phân cột, nên file
    CSV phải theo đó thì bấm đúp mới ra đúng cột và đúng số."""
    old = None
    try:
        old = locale.setlocale(locale.LC_NUMERIC)
        locale.setlocale(locale.LC_NUMERIC, "")
        dp = locale.localeconv().get("decimal_point", ".")
    except Exception:
        dp = "."
    finally:
        if old is not None:
            try:
                locale.setlocale(locale.LC_NUMERIC, old)
            except Exception:
                pass
    return (";", ",") if dp == "," else (",", ".")


def _fmt(value: float, digits: int, decimal: str) -> str:
    text = f"{value:.{digits}f}"
    return text.replace(".", decimal) if decimal != "." else text


def sample_row(s: Sample, decimal: str) -> list[str]:
    return [datetime.fromtimestamp(s.t).strftime(TS_FORMAT),
            _fmt(s.p_kw, 3, decimal), _fmt(s.kwh, 2, decimal),
            _fmt(s.ia, 2, decimal), _fmt(s.ib, 2, decimal), _fmt(s.ic, 2, decimal),
            _fmt(s.ua, 1, decimal), _fmt(s.ub, 1, decimal), _fmt(s.uc, 1, decimal),
            _fmt(s.pf, 3, decimal), _fmt(s.hz, 2, decimal), s.label]


def read_csv(path: str) -> list[Sample]:
    """Đọc file CSV do phần mềm ghi (tự nhận dấu phân cách). Bỏ qua dòng hỏng."""
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        text = f.read()
    first = text.split("\n", 1)[0]
    delim = ";" if first.count(";") >= first.count(",") and ";" in first else ","
    decimal = "," if delim == ";" else "."
    rows = list(csv.reader(text.splitlines(), delimiter=delim))
    out: list[Sample] = []

    def num(x: str) -> float:
        return float(x.replace(decimal, ".")) if decimal != "." else float(x)

    for row in rows[1:]:
        if len(row) < 11:
            continue
        try:
            t = datetime.strptime(row[0], TS_FORMAT).timestamp()
            vals = [num(x) for x in row[1:11]]
        except ValueError:
            continue
        out.append(Sample(t, vals[0], vals[1], vals[2], vals[3], vals[4], vals[5], vals[6],
                          vals[7], vals[8], vals[9], row[11].strip() if len(row) > 11 else ""))
    return out


def energy_check(kwh_meter: float, kwh_integral: float, ct_ratio: float = 1.0) -> Optional[str]:
    """So kWh của đồng hồ với kWh tính từ công suất. Trả về cảnh báo nếu lệch."""
    if kwh_integral < 1.0 or kwh_meter < 0:
        return None
    r = kwh_meter / kwh_integral
    if 0.85 <= r <= 1.15:
        return None
    msg = (f"kWh của đồng hồ ({kwh_meter:.1f}) lệch kWh tính từ công suất "
           f"({kwh_integral:.1f}), tỉ lệ {r:.2f}.")
    if ct_ratio > 1 and abs(r * ct_ratio - 1) < 0.2:
        msg += (f" Lệch đúng bằng tỉ số CT ({ct_ratio:g}). So kW trên phần mềm với kW trên màn hình "
                "đồng hồ: nếu phần mềm lớn gấp CT lần thì tắt 'Nhân dòng/công suất với tỉ số CT' "
                "trong Nâng cao; nếu khớp màn hình thì bật 'Nhân kWh với tỉ số CT'.")
    elif ct_ratio > 1 and abs(r / ct_ratio - 1) < 0.2:
        msg += " Có thể kWh của đồng hồ đang nhân tỉ số CT, còn công suất thì chưa."
    else:
        msg += " Kiểm tra tỉ số CT cài trong đồng hồ, dây pha và chiều CT."
    return msg


class StatsAccumulator:
    """Thống kê tích lũy: kW đỉnh/trung bình, kWh, demand trượt, dòng đỉnh..."""

    def __init__(self, interval_s: float = 5.0, demand_min: float = 15.0, threshold_kw: float = 0.0):
        self.interval_s = max(1.0, interval_s)
        self.gap_max = max(3 * self.interval_s, 10.0)
        self.window_s = demand_min * 60.0
        self.threshold_kw = threshold_kw
        self.n = 0
        self.first: Optional[Sample] = None
        self.last: Optional[Sample] = None
        self.peak_kw = 0.0
        self.peak_kw_t: Optional[float] = None
        self.kwh_integral = 0.0
        self.covered_s = 0.0
        self.sum_pf = 0.0
        self.n_pf = 0
        self.peak_i = [0.0, 0.0, 0.0]
        self.peak_demand: Optional[float] = None
        self.peak_demand_t: Optional[float] = None
        self.demand_now: Optional[float] = None
        self.above_s = 0.0
        self.gaps = 0
        self._win: deque[tuple[float, float]] = deque()
        self._win_sum = 0.0

    def add(self, s: Sample) -> None:
        prev = self.last
        if self.first is None:
            self.first = s
        if prev is not None:
            dt = s.t - prev.t
            if dt <= 0:
                return
            if dt <= self.gap_max:
                self.kwh_integral += (prev.p_kw + s.p_kw) / 2.0 * dt / 3600.0
                self.covered_s += dt
                if self.demand_now is not None and self.threshold_kw > 0 and self.demand_now > self.threshold_kw:
                    self.above_s += dt
            else:
                self.gaps += 1
                self._win.clear()
                self._win_sum = 0.0
        self.last = s
        self.n += 1
        if s.p_kw >= self.peak_kw:
            self.peak_kw, self.peak_kw_t = s.p_kw, s.t
        if abs(s.pf) > 0 and s.p_kw > 1.0:
            self.sum_pf += abs(s.pf)
            self.n_pf += 1
        for k, i in enumerate((s.ia, s.ib, s.ic)):
            self.peak_i[k] = max(self.peak_i[k], i)
        self._win.append((s.t, s.p_kw))
        self._win_sum += s.p_kw
        while self._win and s.t - self._win[0][0] > self.window_s:
            self._win_sum -= self._win.popleft()[1]
        if self._win and s.t - self._win[0][0] >= self.window_s * 0.95:
            self.demand_now = self._win_sum / len(self._win)
            if self.peak_demand is None or self.demand_now > self.peak_demand:
                self.peak_demand, self.peak_demand_t = self.demand_now, s.t
        else:
            self.demand_now = None

    def result(self) -> dict:
        first, last = self.first, self.last
        kwh_meter = (last.kwh - first.kwh) if first and last and last.kwh >= first.kwh else None
        avg = self.kwh_integral * 3600.0 / self.covered_s if self.covered_s > 0 else (last.p_kw if last else 0.0)
        return {
            "samples": self.n,
            "start_t": first.t if first else None,
            "end_t": last.t if last else None,
            "elapsed_s": (last.t - first.t) if first and last else 0.0,
            "peak_kw": self.peak_kw, "peak_kw_t": self.peak_kw_t,
            "avg_kw": avg,
            "kwh_integral": self.kwh_integral,
            "kwh_meter": kwh_meter,
            "avg_pf": self.sum_pf / self.n_pf if self.n_pf else None,
            "peak_i": list(self.peak_i),
            "peak_demand": self.peak_demand, "peak_demand_t": self.peak_demand_t,
            "demand_now": self.demand_now,
            "above_threshold_s": self.above_s,
            "gaps": self.gaps,
        }


def analyze(samples: Iterable[Sample], interval_s: Optional[float] = None,
            demand_min: float = 15.0, threshold_kw: float = 0.0) -> dict:
    samples = list(samples)
    if interval_s is None:
        dts = [b.t - a.t for a, b in zip(samples[:200], samples[1:201]) if b.t > a.t]
        interval_s = statistics.median(dts) if dts else 5.0
    acc = StatsAccumulator(interval_s, demand_min, threshold_kw)
    for s in samples:
        acc.add(s)
    res = acc.result()
    res["interval_s"] = interval_s
    res["segments"] = segments(samples, acc.gap_max)
    return res


def segments(samples: list[Sample], gap_max: float) -> list[dict]:
    """Chia theo nhãn giai đoạn. Nhãn có hiệu lực từ lúc gắn cho đến nhãn kế tiếp."""
    segs: list[dict] = []
    cur: Optional[dict] = None
    prev: Optional[Sample] = None
    for s in samples:
        if prev is not None and cur is not None:
            dt = s.t - prev.t
            if 0 < dt <= gap_max:
                cur["kwh"] += (prev.p_kw + s.p_kw) / 2 * dt / 3600
                cur["_cov"] += dt
            cur["end_t"] = s.t
        if cur is None or s.label:
            cur = {"name": s.label or "Bắt đầu", "start_t": s.t, "end_t": s.t, "kwh": 0.0,
                   "peak_kw": 0.0, "_sum": 0.0, "_n": 0, "_cov": 0.0}
            segs.append(cur)
        cur["peak_kw"] = max(cur["peak_kw"], s.p_kw)
        cur["_sum"] += s.p_kw
        cur["_n"] += 1
        prev = s
    for g in segs:
        cov = g["_cov"]
        g["avg_kw"] = g["kwh"] * 3600 / cov if cov > 0 else (g["_sum"] / g["_n"] if g["_n"] else 0.0)
        g["duration_s"] = g["end_t"] - g["start_t"]
        for k in ("_sum", "_n", "_cov"):
            g.pop(k)
    return segs


class SessionRecorder:
    """Ghi CSV mỗi interval_s giây, ghi và flush từng dòng nên mất điện không mất dữ liệu cũ."""

    def __init__(self, folder: str, meta: dict, interval_s: float = 5.0,
                 end_time: Optional[float] = None, demand_min: float = 15.0, threshold_kw: float = 0.0):
        self.folder = folder
        os.makedirs(folder, exist_ok=True)
        self.csv_path = os.path.join(folder, "du_lieu.csv")
        self.meta_path = os.path.join(folder, "thong_tin.json")
        self.meta = dict(meta)
        self.interval_s = interval_s
        self.end_time = end_time
        self.delim, self.decimal = csv_format()
        self.lock = threading.RLock()
        self.stats = StatsAccumulator(interval_s, demand_min, threshold_kw)
        self.stopped = False
        self.last_snapshot: Optional[Snapshot] = None
        self._next_log = 0.0
        self._pending_label = ""
        self._f = open(self.csv_path, "w", newline="", encoding="utf-8-sig")
        self._w = csv.writer(self._f, delimiter=self.delim)
        self._w.writerow(HEADER)
        self._f.flush()
        self._save_meta()

    def _save_meta(self) -> None:
        with open(self.meta_path, "w", encoding="utf-8") as f:
            json.dump(self.meta, f, ensure_ascii=False, indent=2)

    def mark(self, label: str) -> None:
        with self.lock:
            self._pending_label = label.strip()
            self._next_log = 0.0       # ép dòng kế tiếp được ghi ngay

    def add(self, snap: Snapshot) -> bool:
        with self.lock:
            if self.stopped:
                return False
            self.last_snapshot = snap
            if self.end_time is not None and snap.t > self.end_time:
                return False
            if snap.t < self._next_log:
                return False
            self._next_log = snap.t + self.interval_s - 0.25
            s = Sample.from_snapshot(snap, self._pending_label)
            self._pending_label = ""
            self._w.writerow(sample_row(s, self.decimal))
            self._f.flush()
            self.stats.add(s)
            return True

    def live_stats(self) -> dict:
        with self.lock:
            return self.stats.result()

    def stop(self, reason: str = "") -> None:
        with self.lock:
            if self.stopped:
                return
            self.stopped = True
            try:
                self._f.flush()
                os.fsync(self._f.fileno())
            except OSError:
                pass
            self._f.close()
            self.meta["end"] = datetime.now().strftime(TS_FORMAT)
            self.meta["stop_reason"] = reason
            self._save_meta()


def load_meta(csv_path: str) -> dict:
    p = os.path.join(os.path.dirname(csv_path), "thong_tin.json")
    try:
        with open(p, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def diagnose(s: Snapshot) -> list[str]:
    """Cảnh báo lắp đặt từ một lần đọc (CT ngược chiều, lệch pha, PF bất thường...)."""
    out: list[str] = []
    cur = [s.ia, s.ib, s.ic]
    if s.p_kw < -0.5 and max(cur) > 5:
        out.append("Công suất đang âm: CT có thể lắp ngược chiều (P1 phải hướng về phía nguồn) hoặc đấu ngược cực S1/S2.")
    if sum(cur) > 15 and max(cur) > 0 and (max(cur) - min(cur)) / max(cur) > 0.25:
        out.append("Dòng 3 pha lệch nhau trên 25%: kiểm tra CT có kẹp đủ 3 pha, đúng tỉ số và tải có cân không.")
    if s.p_kw > 5 and abs(s.pf) < 0.5:
        out.append("Hệ số công suất thấp bất thường: kiểm tra CT có đúng pha với dây điện áp không (Ia với Ua...).")
    if s.hz and not 45 <= s.hz <= 55:
        out.append(f"Tần số {s.hz:.1f} Hz bất thường, kiểm tra dây điện áp của đồng hồ.")
    return out
