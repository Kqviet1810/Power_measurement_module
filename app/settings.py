"""Cài đặt người dùng, lưu cạnh file .exe."""
from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, fields


@dataclass
class Settings:
    port: str = ""
    baud: int = 9600
    address: int = 1
    parity: str = "N"
    demo: bool = False
    interval_s: int = 5
    hours: int = 8
    minutes: int = 0
    after_action: str = "sleep_idle"      # "sleep_idle" hoặc "none"
    idle_minutes: int = 5
    threshold_kw: float = 0.0
    demand_min: int = 15
    chart_window_min: int = 60
    scale_secondary: bool = True          # nhân dòng/công suất với tỉ số CT
    scale_energy: bool = False            # nhân kWh với tỉ số CT
    swap_words: bool = False


def base_dir() -> str:
    """Thư mục chứa file .exe (hoặc thư mục dự án khi chạy từ mã nguồn)."""
    if getattr(sys, "frozen", False):
        d = os.path.dirname(os.path.abspath(sys.executable))
    else:
        d = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    try:
        os.makedirs(os.path.join(d, "logs"), exist_ok=True)
        probe = os.path.join(d, "logs", ".ghi_thu")
        with open(probe, "w") as f:
            f.write("x")
        os.remove(probe)
        return d
    except OSError:
        alt = os.path.join(os.path.expanduser("~"), "Documents", "DoCongSuatLo")
        os.makedirs(os.path.join(alt, "logs"), exist_ok=True)
        return alt


def settings_path(base: str) -> str:
    return os.path.join(base, "cai_dat.json")


def load(base: str) -> Settings:
    s = Settings()
    try:
        with open(settings_path(base), "r", encoding="utf-8") as f:
            data = json.load(f)
        names = {x.name: x for x in fields(Settings)}
        for k, v in data.items():
            if k in names and isinstance(v, type(getattr(s, k))):
                setattr(s, k, v)
    except (OSError, ValueError):
        pass
    return s


def save(base: str, s: Settings) -> None:
    try:
        with open(settings_path(base), "w", encoding="utf-8") as f:
            json.dump(asdict(s), f, ensure_ascii=False, indent=2)
    except OSError:
        pass
