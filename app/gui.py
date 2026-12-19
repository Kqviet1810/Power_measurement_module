"""Cửa sổ chính."""
from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
from datetime import datetime
from tkinter import filedialog, messagebox

import customtkinter as ctk
from typing import Optional

from . import __version__, power
from .livechart import LiveChart
from .reports import generate_reports
from .session import SessionRecorder, diagnose, energy_check
from .settings import Settings, base_dir, save
from .worker import MeterWorker, list_ports

FAMILY = "Segoe UI" if sys.platform.startswith("win") else "DejaVu Sans"
# màu sắc (giao diện sáng, phẳng)
BG, CARD, LINE = "#f1f5f9", "#ffffff", "#e2e8f0"
TXT, MUTED = "#0f172a", "#64748b"
ACCENT, GREEN, RED, AMBER = "#2563eb", "#16a34a", "#dc2626", "#d97706"
INFO_BG, OK_BG, WARN_BG, ERR_BG = "#e0ecff", "#dcfce7", "#fef3c7", "#fee2e2"
PHASES = ["Gia nhiệt", "Giữ nhiệt", "Làm nguội", "Hút chân không", "Nạp khí", "Mở cửa lò", "Dừng tải"]
CHART_WINDOWS = {"10 phút": 600, "1 giờ": 3600, "8 giờ": 28800, "24 giờ": 86400}
AFTER = {"Cho máy ngủ nếu không ai thao tác": "sleep_idle", "Không làm gì (Windows tự quyết)": "none"}
PARITY = {"N-8-1": "N", "E-8-1": "E", "O-8-1": "O"}


def hms(seconds: float) -> str:
    seconds = max(0, int(seconds))
    return f"{seconds // 3600}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"


def open_path(path: str) -> None:
    try:
        if sys.platform.startswith("win"):
            os.startfile(path)      # type: ignore[attr-defined]
        else:
            subprocess.Popen(["xdg-open", path])
    except Exception as e:          # noqa: BLE001
        messagebox.showerror("Không mở được", str(e))


class _Mode:
    """Chuyển chữ trên nút chọn thành mã chế độ biểu đồ."""

    def __init__(self, var: tk.StringVar):
        self.var = var

    def get(self) -> str:
        return "i" if self.var.get().startswith("Dòng") else "kw"


def F(size: int = 12, weight: str = "normal") -> ctk.CTkFont:
    return ctk.CTkFont(family=FAMILY, size=size, weight=weight)


class App(ctk.CTk):
    def __init__(self, base: Optional[str] = None, settings: Optional[Settings] = None, smoke: bool = False):
        ctk.set_appearance_mode("light")
        ctk.set_default_color_theme("blue")
        super().__init__(fg_color=BG)
        self.base = base or base_dir()
        self.s = settings or Settings()
        self.smoke = smoke
        self.smoke_ok: Optional[bool] = None
        self.title(f"Đo công suất lò VTB-669  v{__version__}")
        self.geometry(f"1240x{min(780, max(660, self.winfo_screenheight() - 90))}")
        self.minsize(1100, 640)
        self.keep = power.KeepAwake()
        self.worker: Optional[MeterWorker] = None
        self.rec: Optional[SessionRecorder] = None
        self.q: queue.Queue = queue.Queue()
        self.last_dir: Optional[str] = None
        self.sleep_state: Optional[dict] = None
        self.finishing = False
        self.tick_n = 0
        self._ports: list = []
        self._build()
        self.refresh_ports()
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.after(500, self.tick)
        if smoke:
            self.after(300, self._smoke_start)

    # ------------------------------------------------------------ giao diện
    def _card(self, parent, **kw) -> ctk.CTkFrame:
        return ctk.CTkFrame(parent, fg_color=CARD, corner_radius=14, border_width=1, border_color=LINE, **kw)

    def _tile(self, parent, title: str, unit: str, var: tk.StringVar, big: bool = True, accent: bool = False) -> ctk.CTkFrame:
        f = self._card(parent)
        ctk.CTkLabel(f, text=title, font=F(11), text_color=MUTED, anchor="w").pack(anchor="w", padx=14, pady=(9, 0))
        row = ctk.CTkFrame(f, fg_color="transparent")
        row.pack(anchor="w", padx=14, pady=(0, 9))
        ctk.CTkLabel(row, textvariable=var, font=F(26 if big else 17, "bold"),
                     text_color=ACCENT if accent else TXT).pack(side="left")
        if unit:
            ctk.CTkLabel(row, text=" " + unit, font=F(12), text_color=MUTED).pack(side="left", pady=(6, 0))
        return f

    def _field(self, parent, caption: str) -> ctk.CTkFrame:
        f = ctk.CTkFrame(parent, fg_color="transparent")
        ctk.CTkLabel(f, text=caption, font=F(11), text_color=MUTED, anchor="w").pack(anchor="w")
        return f

    def _entry(self, parent, var: tk.StringVar, width: int = 56) -> ctk.CTkEntry:
        return ctk.CTkEntry(parent, textvariable=var, width=width, height=32, justify="center", font=F(13),
                            fg_color="#f8fafc", border_color=LINE, corner_radius=8)

    def _menu(self, parent, var: tk.StringVar, values: list, width: int = 120, command=None) -> ctk.CTkOptionMenu:
        return ctk.CTkOptionMenu(parent, variable=var, values=values, width=width, height=32, font=F(12),
                                 dropdown_font=F(12), fg_color="#f8fafc", text_color=TXT, button_color="#e2e8f0",
                                 button_hover_color="#cbd5e1", corner_radius=8, command=command, anchor="w")

    def _build(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_columnconfigure(1, weight=0)
        self.grid_rowconfigure(1, weight=1)

        # ---- đầu trang
        hd = ctk.CTkFrame(self, fg_color="transparent")
        hd.grid(row=0, column=0, columnspan=2, sticky="ew", padx=18, pady=(14, 6))
        ctk.CTkLabel(hd, text="Đo công suất lò VTB-669", font=F(21, "bold"), text_color=TXT).pack(side="left")
        ctk.CTkLabel(hd, text="  đồng hồ CHINT DTSU666", font=F(13), text_color=MUTED).pack(side="left", pady=(5, 0))
        ctk.CTkButton(hd, text="Nâng cao", width=84, height=32, font=F(12), fg_color="transparent", text_color=MUTED,
                      hover_color="#e2e8f0", border_width=1, border_color=LINE, corner_radius=8,
                      command=self.advanced).pack(side="right")
        self.v_status = tk.StringVar(value="●  Chưa kết nối")
        self.lbl_status = ctk.CTkLabel(hd, textvariable=self.v_status, font=F(12, "bold"), text_color=MUTED,
                                       fg_color="#e2e8f0", corner_radius=14, height=28)
        self.lbl_status.pack(side="right", padx=12)

        # ---- cột trái
        left = ctk.CTkFrame(self, fg_color="transparent")
        left.grid(row=1, column=0, sticky="nsew", padx=(18, 8), pady=(0, 8))
        left.grid_columnconfigure(0, weight=1)
        left.grid_rowconfigure(2, weight=1)

        c = self._card(left)
        c.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        inner = ctk.CTkFrame(c, fg_color="transparent")
        inner.pack(fill="x", padx=12, pady=10)
        self.v_port = tk.StringVar(value=self.s.port)
        f = self._field(inner, "Cổng COM")
        self.cb_port = self._menu(f, tk.StringVar(), ["-"], width=220)
        self.cb_port.pack()
        f.pack(side="left")
        ctk.CTkButton(inner, text="Làm mới", width=70, height=32, font=F(12), fg_color="#e2e8f0", text_color=TXT,
                      hover_color="#cbd5e1", corner_radius=8, command=self.refresh_ports).pack(side="left", padx=(6, 14), pady=(16, 0))
        f = self._field(inner, "Baud")
        self.v_baud = tk.StringVar(value=str(self.s.baud))
        self._menu(f, self.v_baud, ["1200", "2400", "4800", "9600", "19200"], width=84).pack()
        f.pack(side="left", padx=(0, 10))
        f = self._field(inner, "Địa chỉ")
        self.v_addr = tk.StringVar(value=str(self.s.address))
        self._entry(f, self.v_addr, 54).pack()
        f.pack(side="left", padx=(0, 10))
        f = self._field(inner, "Parity")
        self.v_parity = tk.StringVar(value=next(k for k, v in PARITY.items() if v == self.s.parity))
        self._menu(f, self.v_parity, list(PARITY), width=84).pack()
        f.pack(side="left", padx=(0, 14))
        self.v_demo = tk.BooleanVar(value=self.s.demo)
        ctk.CTkSwitch(inner, text="Chạy thử (Demo)", variable=self.v_demo, font=F(12), text_color=TXT,
                      progress_color=ACCENT).pack(side="left", pady=(16, 0))
        self.btn_conn = ctk.CTkButton(inner, text="Kết nối", width=110, height=36, font=F(13, "bold"),
                                      corner_radius=10, fg_color=ACCENT, command=self.toggle_connect)
        self.btn_conn.pack(side="right", pady=(12, 0))

        g = ctk.CTkFrame(left, fg_color="transparent")
        g.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        names = [("Công suất P tổng", "kW", "p"), ("Điện năng", "kWh", "kwh"), ("Hệ số công suất", "", "pf"),
                 ("Tần số", "Hz", "hz"), ("Dòng Ia", "A", "ia"), ("Dòng Ib", "A", "ib"), ("Dòng Ic", "A", "ic")]
        self.mv: dict[str, tk.StringVar] = {}
        for k, (t, u, key) in enumerate(names):
            self.mv[key] = tk.StringVar(value="--")
            self._tile(g, t, u, self.mv[key], accent=(key == "p")).grid(
                row=k // 4, column=k % 4, sticky="nsew", padx=4, pady=4)
        self.mv["u"] = tk.StringVar(value="-- / -- / --")
        self._tile(g, "Điện áp Ua / Ub / Uc", "V", self.mv["u"], big=False).grid(row=1, column=3, sticky="nsew", padx=4, pady=4)
        for k in range(4):
            g.grid_columnconfigure(k, weight=1, uniform="m")

        ch = self._card(left)
        ch.grid(row=2, column=0, sticky="nsew", pady=(0, 8))
        bar = ctk.CTkFrame(ch, fg_color="transparent")
        bar.pack(fill="x", padx=14, pady=(10, 0))
        ctk.CTkLabel(bar, text="Biểu đồ trực tiếp", font=F(14, "bold"), text_color=TXT).pack(side="left")
        self.v_win = tk.StringVar(value=next((k for k, v in CHART_WINDOWS.items() if v == self.s.chart_window_min * 60), "1 giờ"))
        self._menu(bar, self.v_win, list(CHART_WINDOWS), width=96).pack(side="right")
        ctk.CTkLabel(bar, text="Khoảng xem", font=F(11), text_color=MUTED).pack(side="right", padx=8)
        self.v_mode_txt = tk.StringVar(value="Công suất kW")
        self.seg = ctk.CTkSegmentedButton(bar, values=["Công suất kW", "Dòng 3 pha"], variable=self.v_mode_txt,
                                          font=F(12), height=30, selected_color=ACCENT, unselected_color="#e2e8f0",
                                          unselected_hover_color="#cbd5e1", text_color=TXT)
        self.seg.pack(side="right", padx=(0, 18))
        self.chart = LiveChart(ch)
        self.chart.pack(fill="both", expand=True, padx=12, pady=(6, 12))

        sf = ctk.CTkFrame(left, fg_color="transparent")
        sf.grid(row=3, column=0, sticky="ew")
        self.sv = {k: tk.StringVar(value="--") for k in ("peak", "avg", "dem", "kwh", "time")}
        for k, (t, u, key, big) in enumerate([("kW đỉnh", "kW", "peak", True), ("kW trung bình", "kW", "avg", True),
                                              ("Demand đỉnh", "kW", "dem", True), ("kWh phiên này", "kWh", "kwh", True),
                                              ("Đã đo", "", "time", True)]):
            self._tile(sf, t, u, self.sv[key], big=big).grid(row=0, column=k, sticky="nsew", padx=4)
            sf.grid_columnconfigure(k, weight=1, uniform="s")

        # ---- cột phải: phiên đo
        side = self._card(self, width=350)
        side.grid(row=1, column=1, sticky="ns", padx=(8, 18), pady=(0, 8))
        side.grid_propagate(False)
        side.pack_propagate(False)
        ctk.CTkLabel(side, text="Phiên đo", font=F(16, "bold"), text_color=TXT).pack(anchor="w", padx=18, pady=(14, 2))

        r = ctk.CTkFrame(side, fg_color="transparent")
        r.pack(fill="x", padx=18, pady=(6, 0))
        self.v_h = tk.StringVar(value=str(self.s.hours))
        self.v_m = tk.StringVar(value=str(self.s.minutes))
        ctk.CTkLabel(r, text="Thời gian đo", font=F(11), text_color=MUTED).grid(row=0, column=0, columnspan=4, sticky="w")
        self.sp_h = self._entry(r, self.v_h, 64)
        self.sp_h.grid(row=1, column=0)
        ctk.CTkLabel(r, text="giờ", font=F(12), text_color=TXT).grid(row=1, column=1, padx=(6, 12))
        self.sp_m = self._entry(r, self.v_m, 52)
        self.sp_m.grid(row=1, column=2)
        ctk.CTkLabel(r, text="phút", font=F(12), text_color=TXT).grid(row=1, column=3, padx=6)
        ctk.CTkLabel(side, text="0 giờ 0 phút = đo đến khi bấm Dừng", font=F(11), text_color=MUTED).pack(anchor="w", padx=18, pady=(3, 0))

        r = ctk.CTkFrame(side, fg_color="transparent")
        r.pack(fill="x", padx=18, pady=(10, 0))
        self.v_int = tk.StringVar(value=str(self.s.interval_s))
        ctk.CTkLabel(r, text="Ghi dữ liệu mỗi", font=F(12), text_color=TXT).pack(side="left")
        self.sp_int = self._entry(r, self.v_int, 54)
        self.sp_int.pack(side="left", padx=8)
        ctk.CTkLabel(r, text="giây", font=F(12), text_color=TXT).pack(side="left")

        ctk.CTkLabel(side, text="Khi hết giờ", font=F(11), text_color=MUTED).pack(anchor="w", padx=18, pady=(10, 0))
        self.v_after = tk.StringVar(value=next(k for k, v in AFTER.items() if v == self.s.after_action))
        self.cb_after = self._menu(side, self.v_after, list(AFTER), width=312)
        self.cb_after.pack(padx=18, anchor="w")
        r = ctk.CTkFrame(side, fg_color="transparent")
        r.pack(fill="x", padx=18, pady=(6, 0))
        self.v_idle = tk.StringVar(value=str(self.s.idle_minutes))
        ctk.CTkLabel(r, text="Ngủ sau", font=F(12), text_color=TXT).pack(side="left")
        self.sp_idle = self._entry(r, self.v_idle, 48)
        self.sp_idle.pack(side="left", padx=8)
        ctk.CTkLabel(r, text="phút không ai thao tác", font=F(12), text_color=TXT).pack(side="left")

        ctk.CTkLabel(side, text="Tên mẻ / ghi chú", font=F(11), text_color=MUTED).pack(anchor="w", padx=18, pady=(10, 0))
        self.v_note = tk.StringVar()
        ctk.CTkEntry(side, textvariable=self.v_note, height=32, font=F(12), fg_color="#f8fafc", border_color=LINE,
                     corner_radius=8).pack(fill="x", padx=18)
        r = ctk.CTkFrame(side, fg_color="transparent")
        r.pack(fill="x", padx=18, pady=(10, 0))
        self.v_thr = tk.StringVar(value=f"{self.s.threshold_kw:g}")
        ctk.CTkLabel(r, text="Ngưỡng demand", font=F(12), text_color=TXT).pack(side="left")
        self.sp_thr = self._entry(r, self.v_thr, 64)
        self.sp_thr.pack(side="left", padx=8)
        ctk.CTkLabel(r, text="kW (0 = tắt)", font=F(12), text_color=MUTED).pack(side="left")

        self.btn_start = ctk.CTkButton(side, text="Bắt đầu đo", height=48, font=F(16, "bold"), corner_radius=12,
                                       fg_color=GREEN, hover_color="#15803d", command=self.start_measure)
        self.btn_start.pack(fill="x", padx=18, pady=(16, 0))
        self.pb = ctk.CTkProgressBar(side, height=8, corner_radius=4, progress_color=ACCENT, fg_color="#e2e8f0")
        self.pb.set(0)
        self.pb.pack(fill="x", padx=18, pady=(12, 0))
        self.v_remain = tk.StringVar(value="")
        ctk.CTkLabel(side, textvariable=self.v_remain, font=F(12), text_color=MUTED, anchor="w").pack(fill="x", padx=18, pady=(4, 0))

        ctk.CTkFrame(side, height=1, fg_color=LINE).pack(fill="x", padx=18, pady=10)
        ctk.CTkLabel(side, text="Gắn nhãn giai đoạn", font=F(11), text_color=MUTED).pack(anchor="w", padx=18)
        r = ctk.CTkFrame(side, fg_color="transparent")
        r.pack(fill="x", padx=18, pady=(2, 0))
        self.v_label = tk.StringVar()
        self.cb_label = ctk.CTkComboBox(r, variable=self.v_label, values=PHASES, height=32, width=200, font=F(12),
                                        dropdown_font=F(12), fg_color="#f8fafc", border_color=LINE, corner_radius=8,
                                        button_color="#e2e8f0")
        self.cb_label.set("")
        self.cb_label.pack(side="left")
        ctk.CTkButton(r, text="Đánh dấu", width=96, height=32, font=F(12, "bold"), corner_radius=8, fg_color=ACCENT,
                      command=self.mark).pack(side="right")
        self.v_marked = tk.StringVar()
        ctk.CTkLabel(side, textvariable=self.v_marked, font=F(11), text_color=MUTED, anchor="w", wraplength=310,
                     justify="left").pack(fill="x", padx=18, pady=(4, 0))

        bt = ctk.CTkFrame(side, fg_color="transparent")
        bt.pack(side="bottom", fill="x", padx=18, pady=(0, 14))
        self.btn_report = ctk.CTkButton(bt, text="Mở báo cáo", height=34, font=F(12, "bold"), corner_radius=8,
                                        fg_color=ACCENT, command=self.open_report)
        ghost = dict(height=34, font=F(12), corner_radius=8, fg_color="#e2e8f0", text_color=TXT, hover_color="#cbd5e1")
        ctk.CTkButton(bt, text="Mở thư mục log", command=self.open_logs, **ghost).pack(fill="x", pady=(0, 6))
        ctk.CTkButton(bt, text="Tạo báo cáo từ CSV…", command=self.report_from_csv, **ghost).pack(fill="x")
        self._report_holder = bt

        # ---- thanh thông báo
        self.v_info = tk.StringVar(value="Cắm cáp USB-RS485, chọn cổng COM rồi bấm Kết nối.")
        self.lbl_info = ctk.CTkLabel(self, textvariable=self.v_info, anchor="w", justify="left", fg_color=INFO_BG,
                                     text_color=TXT, corner_radius=10, font=F(12), wraplength=1000)
        self.lbl_info.grid(row=2, column=0, columnspan=2, sticky="ew", padx=18, pady=(0, 14), ipady=6, ipadx=8)
        self.bind("<Configure>", lambda e: self.lbl_info.configure(wraplength=max(300, self.winfo_width() - 70)))

    @property
    def v_mode(self) -> "_Mode":
        return _Mode(self.v_mode_txt)

    def show_report_btn(self, show: bool) -> None:
        if not show:
            self.btn_report.pack_forget()
            return
        others = [w for w in self._report_holder.pack_slaves() if w is not self.btn_report]
        opts = {"fill": "x", "pady": (0, 6)}
        if others:
            opts["before"] = others[0]
        self.btn_report.pack(**opts)

    # ------------------------------------------------------------ kết nối
    def refresh_ports(self) -> None:
        ports = list_ports()
        self._ports = ports
        vals = [f"{d}  {desc}" if desc else d for d, desc in ports]
        cur = self.s.port
        if not vals:
            self.cb_port.configure(values=["Không thấy cổng COM"])
            self.cb_port.set("Không thấy cổng COM")
            return
        self.cb_port.configure(values=vals)
        match = next((v for v, (d, _) in zip(vals, ports) if d == cur), vals[0])
        self.cb_port.set(match)

    def _read_settings(self) -> None:
        s = self.s
        port = self.cb_port.get().split("  ")[0].strip()
        if port not in [d for d, _ in self._ports]:
            port = ""
        s.port, s.demo = port, bool(self.v_demo.get())
        s.baud = int(self.v_baud.get() or 9600)
        s.address = int(float(self.v_addr.get() or 1))
        s.parity = PARITY[self.v_parity.get()]
        s.interval_s = max(1, int(float(self.v_int.get() or 5)))
        s.hours = max(0, int(float(self.v_h.get() or 0)))
        s.minutes = max(0, min(59, int(float(self.v_m.get() or 0))))
        s.after_action = AFTER[self.v_after.get()]
        s.idle_minutes = max(1, int(float(self.v_idle.get() or 5)))
        s.threshold_kw = max(0.0, float(str(self.v_thr.get() or 0).replace(",", ".")))
        s.chart_window_min = CHART_WINDOWS[self.v_win.get()] // 60

    def toggle_connect(self) -> None:
        if self.worker is not None:
            if self.rec is not None and not messagebox.askyesno(
                    "Đang đo", "Đang trong phiên đo. Ngắt kết nối sẽ dừng phiên đo và xuất báo cáo. Tiếp tục?"):
                return
            if self.rec is not None:
                self.stop_measure("user")
            self.worker.stop()
            self.worker = None
            self.btn_conn.configure(text="Kết nối", fg_color=ACCENT)
            self.v_status.set("●  Chưa kết nối")
            self.lbl_status.configure(text_color=MUTED, fg_color="#e2e8f0")
            return
        try:
            self._read_settings()
        except (ValueError, tk.TclError):
            messagebox.showerror("Sai thông số", "Kiểm tra lại các ô số (baud, địa chỉ...).")
            return
        if not self.s.demo and not self.s.port:
            messagebox.showwarning("Chưa chọn cổng", "Chưa thấy cổng COM nào. Cắm cáp USB-RS485 rồi bấm Làm mới, "
                                   "hoặc tick 'Chạy thử (Demo)' để xem thử phần mềm.")
            return
        save(self.base, self.s)
        self.worker = MeterWorker(self.s)
        self.worker.start()
        self.btn_conn.configure(text="Ngắt", fg_color="#64748b")
        self.v_status.set("●  Đang kết nối…")

    # ------------------------------------------------------------ phiên đo
    def start_measure(self, duration_s: Optional[float] = None) -> None:
        if self.rec is not None:
            return self.stop_measure("user")
        if self.worker is None or self.worker.status != "ok":
            messagebox.showwarning("Chưa kết nối", "Hãy kết nối đồng hồ (trạng thái xanh) trước khi bắt đầu đo.")
            return
        try:
            self._read_settings()
        except (ValueError, tk.TclError):
            messagebox.showerror("Sai thông số", "Kiểm tra lại các ô số.")
            return
        s = self.s
        if duration_s is None:
            duration_s = s.hours * 3600 + s.minutes * 60
        if duration_s and power.on_battery():
            if not messagebox.askyesno("Laptop đang chạy pin",
                                       "Máy đang dùng pin. Phiên đo dài có thể hết pin giữa chừng.\n"
                                       "Nên cắm sạc. Vẫn bắt đầu đo?"):
                return
        now = datetime.now()
        note = self.v_note.get().strip()
        slug = "".join(ch for ch in note if ch.isalnum() or ch in " -_").strip().replace(" ", "_")[:30]
        folder = os.path.join(self.base, "logs", now.strftime("%Y-%m-%d_%H%M") + (f"_{slug}" if slug else ""))
        k = 2
        while os.path.exists(folder):
            folder = f"{folder.rsplit('_x', 1)[0]}_x{k}"
            k += 1
        w = self.worker
        meta = {
            "title": note or f"Phiên đo {now.strftime('%d/%m/%Y %H:%M')}", "note": note,
            "start": now.strftime("%Y-%m-%d %H:%M:%S"), "interval_s": s.interval_s,
            "planned_hours": round(duration_s / 3600, 3), "ct_ratio": w.ct_ratio, "pt_ratio": w.pt_ratio,
            "port": "DEMO" if s.demo else s.port, "baud": s.baud, "address": s.address,
            "threshold_kw": s.threshold_kw, "demand_min": s.demand_min, "version": __version__,
        }
        end_time = time.time() + duration_s if duration_s else None
        try:
            self.rec = SessionRecorder(folder, meta, s.interval_s, end_time, s.demand_min, s.threshold_kw)
        except OSError as e:
            messagebox.showerror("Không tạo được file", f"Không ghi được vào thư mục:\n{folder}\n\n{e}")
            return
        w.set_recorder(self.rec)
        self.rec_start = time.time()
        self.rec_end = end_time
        self.last_dir = folder
        self.keep.start()
        self.cancel_sleep()
        self.btn_start.configure(text="Dừng đo", fg_color=RED, hover_color="#b91c1c")
        for wdg in (self.sp_h, self.sp_m, self.sp_int, self.cb_after, self.sp_idle, self.sp_thr):
            wdg.configure(state="disabled")
        self.show_report_btn(False)
        self.v_marked.set("")
        save(self.base, self.s)
        if duration_s:
            self.set_info(f"Đang đo {hms(duration_s)}. Máy được giữ thức, bạn có thể tắt màn hình. "
                          "Đừng đóng phần mềm và đừng rút cáp.", "#e6f4ea")
        else:
            self.set_info("Đang đo, không giới hạn thời gian. Bấm Dừng đo để kết thúc.", "#e6f4ea")

    def stop_measure(self, reason: str, wait: bool = False) -> None:
        rec = self.rec
        if rec is None or self.finishing:
            return
        self.finishing = True
        if self.worker:
            self.worker.set_recorder(None)
        rec.stop(reason)
        self.rec = None
        self.keep.stop()
        self.btn_start.configure(text="Bắt đầu đo", fg_color=GREEN, hover_color="#15803d")
        for wdg in (self.sp_h, self.sp_m, self.sp_int, self.cb_after, self.sp_idle, self.sp_thr):
            wdg.configure(state="normal")
        self.set_info("Đã dừng ghi. Đang tạo báo cáo…", "#fdf1d8")
        self.pb.set(0)

        def job() -> None:
            res = generate_reports(rec.csv_path)
            self.q.put(("done", reason, res))

        if wait:
            job()
        else:
            threading.Thread(target=job, daemon=True).start()

    def mark(self) -> None:
        label = self.v_label.get().strip()
        if not label:
            return
        if self.rec is None:
            self.v_marked.set("Chỉ gắn nhãn được khi đang đo.")
            return
        self.rec.mark(label)
        self.v_marked.set(f"Đã gắn '{label}' lúc {datetime.now().strftime('%H:%M:%S')}")

    # ------------------------------------------------------------ vòng cập nhật
    def set_info(self, text: str, bg: str = INFO_BG) -> None:
        self.v_info.set(text)
        self.lbl_info.configure(fg_color={"#fde7e7": ERR_BG, "#fdf1d8": WARN_BG, "#e6f4ea": OK_BG}.get(bg, bg))

    def tick(self) -> None:
        self.tick_n += 1
        try:
            self._drain()
            w = self.worker
            if w is not None:
                self._update_live(w)
            if self.rec is not None:
                self._update_session()
            self._sleep_poll()
        except Exception as e:      # noqa: BLE001 - không để vòng cập nhật chết
            self.set_info(f"Lỗi giao diện: {e}", "#fde7e7")
        self.after(500, self.tick)

    def _update_live(self, w: MeterWorker) -> None:
        with w.lock:
            snap, status, err, ct = w.latest, w.status, w.error, w.ct_ratio
        fresh = snap is not None and time.time() - snap.t < 4 and status == "ok"
        if status == "ok":
            self.v_status.set(f"●  Đã kết nối · CT {ct:g}/5" if not self.s.demo else f"●  Demo · CT {ct:g}/5")
            self.lbl_status.configure(text_color="#166534", fg_color=OK_BG)
        elif status == "lost":
            self.v_status.set("●  Mất kết nối, đang nối lại…")
            self.lbl_status.configure(text_color="#991b1b", fg_color=ERR_BG)
        else:
            self.v_status.set("●  Đang kết nối…")
            self.lbl_status.configure(text_color="#92400e", fg_color=WARN_BG)
        if fresh and snap is not None:
            self.mv["p"].set(f"{snap.p_kw:.1f}")
            self.mv["kwh"].set(f"{snap.kwh:,.1f}")
            self.mv["pf"].set(f"{snap.pf:.2f}")
            self.mv["hz"].set(f"{snap.hz:.2f}")
            self.mv["ia"].set(f"{snap.ia:.1f}")
            self.mv["ib"].set(f"{snap.ib:.1f}")
            self.mv["ic"].set(f"{snap.ic:.1f}")
            self.mv["u"].set(f"{snap.ua:.0f} / {snap.ub:.0f} / {snap.uc:.0f}")
        elif status != "ok":
            for k in self.mv:
                self.mv[k].set("--" if k != "u" else "-- / -- / --")
        if self.tick_n % 2 == 0:
            self.chart.draw(w.snapshot_history(), self.v_mode.get(), CHART_WINDOWS[self.v_win.get()])
        # thông báo
        if self.finishing or self.sleep_state:
            return
        msgs: list[str] = []
        level = INFO_BG
        if status != "ok" and err:
            msgs.append(err)
            level = "#fde7e7" if status == "lost" else "#fdf1d8"
        elif snap is not None and fresh:
            if ct <= 1.0 and not self.s.demo:
                msgs.append("Tỉ số CT trong đồng hồ đang là 1. Với CT 400/5A phải cài 80 (menu đồng hồ: mục CT).")
                level = "#fdf1d8"
            msgs += diagnose(snap)[:2]
            if self.rec is not None:
                st = self.rec.live_stats()
                if st["kwh_meter"] is not None and st["elapsed_s"] > 180:
                    m = energy_check(st["kwh_meter"], st["kwh_integral"], ct)
                    if m:
                        msgs.insert(0, m)
            if msgs and level == INFO_BG:
                level = "#fdf1d8"
        if msgs:
            self.set_info("\n".join(msgs[:3]), level)
        elif self.rec is None and status == "ok":
            self.set_info("Đã kết nối. Chọn thời gian đo rồi bấm 'Bắt đầu đo'.", INFO_BG)

    def _update_session(self) -> None:
        rec = self.rec
        if rec is None:
            return
        st = rec.live_stats()
        now = time.time()
        self.sv["peak"].set(f"{st['peak_kw']:.1f}")
        self.sv["avg"].set(f"{st['avg_kw']:.1f}")
        d = st["demand_now"] if st["demand_now"] is not None else st["peak_demand"]
        self.sv["dem"].set(f"{d:.1f}" if d is not None else "chờ đủ giờ")
        self.sv["kwh"].set(f"{st['kwh_meter']:.1f}" if st["kwh_meter"] is not None else f"{st['kwh_integral']:.1f}")
        el = now - self.rec_start
        self.sv["time"].set(hms(el))
        if self.rec_end:
            total = self.rec_end - self.rec_start
            self.pb.set(min(1.0, el / total))
            self.v_remain.set(f"Còn {hms(self.rec_end - now)}  ·  xong lúc {datetime.fromtimestamp(self.rec_end):%H:%M}")
            if now >= self.rec_end:
                self.stop_measure("timer")
        else:
            self.pb.set(0)
            self.v_remain.set("Không giới hạn thời gian")

    def _drain(self) -> None:
        while True:
            try:
                kind, *rest = self.q.get_nowait()
            except queue.Empty:
                return
            if kind == "done":
                self._on_reports(rest[0], rest[1])
            elif kind == "csvreport":
                self._on_csv_reports(rest[0])

    def _on_reports(self, reason: str, res: dict) -> None:
        self.finishing = False
        self.v_remain.set("")
        self.report_res = res
        if res["html"]:
            self.show_report_btn(True)
        if res["errors"]:
            self.set_info("Đã lưu dữ liệu nhưng báo cáo có lỗi: " + " ".join(res["errors"]), "#fde7e7")
        else:
            why = {"timer": "Hết giờ đo.", "user": "Đã dừng đo."}.get(reason, "Đã dừng đo.")
            self.set_info(f"{why} Báo cáo (HTML + Excel) đã lưu trong thư mục: {self.last_dir}", "#e6f4ea")
        if self.smoke:
            ok = bool(res["html"] and res["xlsx"] and not res["errors"])
            if power.IS_WIN:      # trên Windows thật phải đọc được thời gian không thao tác
                ok = ok and power.idle_seconds() is not None
            self.smoke_ok = ok
            self.after(200, self.destroy)
            return
        if reason == "timer" and self.s.after_action == "sleep_idle":
            self.begin_sleep_wait()

    # ------------------------------------------------------------ ngủ khi hết giờ
    def begin_sleep_wait(self) -> None:
        if power.idle_seconds() is None:
            self.set_info(self.v_info.get() + "\n(Không đọc được thời gian không thao tác trên hệ điều hành này, "
                          "nên không tự cho ngủ.)", "#e6f4ea")
            return
        self.sleep_state = {"deadline": time.time() + 3600, "countdown": None, "dlg": None}
        self.set_info(f"Hết giờ đo, báo cáo đã xong. Nếu không ai thao tác {self.s.idle_minutes} phút, "
                      "máy sẽ tự vào chế độ ngủ.", "#e6f4ea")

    def cancel_sleep(self) -> None:
        st = self.sleep_state
        self.sleep_state = None
        if st and st.get("dlg"):
            try:
                st["dlg"].destroy()
            except tk.TclError:
                pass

    def _sleep_poll(self) -> None:
        st = self.sleep_state
        if not st:
            return
        idle = power.idle_seconds()
        if idle is None or time.time() > st["deadline"]:
            self.sleep_state = None
            return
        if st["countdown"] is None:
            if idle >= self.s.idle_minutes * 60:
                st["countdown"] = 60
                dlg = ctk.CTkToplevel(self, fg_color=CARD)
                dlg.title("Sắp vào chế độ ngủ")
                dlg.attributes("-topmost", True)
                dlg.resizable(False, False)
                st["lbl"] = tk.StringVar()
                ctk.CTkLabel(dlg, textvariable=st["lbl"], font=F(14), text_color=TXT, justify="left").pack(padx=28, pady=(22, 14))
                ctk.CTkButton(dlg, text="Hủy, không ngủ", height=38, font=F(13, "bold"), corner_radius=10,
                              command=self.cancel_sleep).pack(padx=28, pady=(0, 22))
                st["dlg"] = dlg
                st["last"] = time.time()
        else:
            now = time.time()
            if now - st["last"] >= 1.0:
                st["countdown"] -= int(now - st["last"])
                st["last"] = now
            if idle < 2.0:        # có người thao tác
                self.cancel_sleep()
                self.set_info("Đã hủy tự ngủ vì có người thao tác.", INFO_BG)
                return
            if st["countdown"] <= 0:
                self.cancel_sleep()
                self.set_info("Đang cho máy vào chế độ ngủ…", INFO_BG)
                self.update_idletasks()
                power.sleep_now()
                return
            st["lbl"].set(f"Đo xong và không có ai thao tác.\nMáy sẽ vào chế độ ngủ sau {st['countdown']} giây.")

    # ------------------------------------------------------------ tiện ích
    def open_logs(self) -> None:
        p = os.path.join(self.base, "logs")
        os.makedirs(p, exist_ok=True)
        open_path(p)

    def open_report(self) -> None:
        res = getattr(self, "report_res", None)
        if res and res.get("html"):
            open_path(res["html"])

    def report_from_csv(self) -> None:
        path = filedialog.askopenfilename(title="Chọn file du_lieu.csv", initialdir=os.path.join(self.base, "logs"),
                                          filetypes=[("CSV", "*.csv"), ("Tất cả", "*.*")])
        if not path:
            return
        self.set_info("Đang tạo báo cáo…", "#fdf1d8")
        threading.Thread(target=lambda: self.q.put(("csvreport", generate_reports(path))), daemon=True).start()

    def _on_csv_reports(self, res: dict) -> None:
        if res["errors"]:
            messagebox.showerror("Lỗi tạo báo cáo", "\n".join(res["errors"]))
            self.set_info("Tạo báo cáo từ CSV không thành công.", "#fde7e7")
            return
        self.report_res = res
        self.last_dir = os.path.dirname(res["html"])
        self.show_report_btn(True)
        self.set_info(f"Đã tạo báo cáo trong: {self.last_dir}", "#e6f4ea")
        open_path(res["html"])

    def advanced(self) -> None:
        d = ctk.CTkToplevel(self, fg_color=CARD)
        d.title("Nâng cao")
        d.transient(self)
        d.resizable(False, False)
        v1 = tk.BooleanVar(value=self.s.scale_secondary)
        v2 = tk.BooleanVar(value=self.s.scale_energy)
        v3 = tk.BooleanVar(value=self.s.swap_words)
        v4 = tk.StringVar(value=str(self.s.demand_min))
        f = ctk.CTkFrame(d, fg_color="transparent")
        f.pack(padx=22, pady=18)
        ctk.CTkLabel(f, text="Cài đặt nâng cao", font=F(16, "bold"), text_color=TXT).pack(anchor="w", pady=(0, 10))
        kw = dict(font=F(12), text_color=TXT, checkbox_width=20, checkbox_height=20)
        ctk.CTkCheckBox(f, text="Nhân dòng / công suất / điện áp với tỉ số CT, PT (theo tài liệu hãng, nên bật)",
                        variable=v1, **kw).pack(anchor="w")
        ctk.CTkCheckBox(f, text="Nhân kWh với tỉ số CT (chỉ bật nếu kWh trên phần mềm nhỏ hơn đồng hồ đúng CT lần)",
                        variable=v2, **kw).pack(anchor="w", pady=8)
        ctk.CTkCheckBox(f, text="Đảo thứ tự word của số thực (hiếm, chỉ khi số liệu vô lý)", variable=v3, **kw).pack(anchor="w")
        r = ctk.CTkFrame(f, fg_color="transparent")
        r.pack(anchor="w", pady=12)
        ctk.CTkLabel(r, text="Chu kỳ demand điện lực:", font=F(12), text_color=TXT).pack(side="left")
        self._menu(r, v4, ["15", "30", "60"], width=70).pack(side="left", padx=8)
        ctk.CTkLabel(r, text="phút", font=F(12), text_color=TXT).pack(side="left")
        ctk.CTkLabel(f, text="Thay đổi có hiệu lực ở lần Kết nối / Bắt đầu đo kế tiếp.", font=F(11),
                     text_color=MUTED).pack(anchor="w")

        def ok() -> None:
            self.s.scale_secondary, self.s.scale_energy, self.s.swap_words = v1.get(), v2.get(), v3.get()
            self.s.demand_min = int(v4.get())
            save(self.base, self.s)
            d.destroy()

        ctk.CTkButton(f, text="Lưu", width=100, height=36, font=F(13, "bold"), corner_radius=10, command=ok).pack(
            anchor="e", pady=(12, 0))
        d.after(100, d.grab_set)

    # ------------------------------------------------------------ thoát
    def on_close(self) -> None:
        if self.rec is not None:
            if not messagebox.askyesno("Đang đo", "Đang trong phiên đo. Thoát sẽ dừng ghi và xuất báo cáo. Thoát?"):
                return
            self.stop_measure("user", wait=True)
        try:
            self._read_settings()
            save(self.base, self.s)
        except (ValueError, tk.TclError):
            pass
        self.keep.stop()
        if self.worker:
            self.worker.stop()
        self.destroy()

    # ------------------------------------------------------------ chạy thử tự động (CI)
    def _smoke_start(self) -> None:
        self.v_demo.set(True)
        self.v_int.set("1")
        self.s.after_action = "none"
        self.v_after.set(next(k for k, v in AFTER.items() if v == "none"))
        self.toggle_connect()
        self.after(3500, lambda: self.start_measure(duration_s=7))
        self.after(30000, self._smoke_timeout)

    def _smoke_timeout(self) -> None:
        if self.smoke_ok is None:
            self.smoke_ok = False
            self.destroy()
