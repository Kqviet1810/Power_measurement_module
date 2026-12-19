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
from tkinter import filedialog, messagebox, ttk
from typing import Optional

from . import __version__, power
from .livechart import LiveChart
from .reports import generate_reports
from .session import SessionRecorder, diagnose, energy_check
from .settings import Settings, base_dir, save
from .worker import MeterWorker, list_ports

FAMILY = "Segoe UI" if sys.platform.startswith("win") else "DejaVu Sans"
FONT = (FAMILY, 10)
BIG = (FAMILY, 20, "bold")
MID = (FAMILY, 14, "bold")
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


class App(tk.Tk):
    def __init__(self, base: Optional[str] = None, settings: Optional[Settings] = None, smoke: bool = False):
        super().__init__()
        self.base = base or base_dir()
        self.s = settings or Settings()
        self.smoke = smoke
        self.smoke_ok: Optional[bool] = None
        self.title(f"Đo công suất lò VTB-669  v{__version__}")
        self.geometry(f"1060x{min(800, max(640, self.winfo_screenheight() - 90))}")
        self.minsize(940, 620)
        self.keep = power.KeepAwake()
        self.worker: Optional[MeterWorker] = None
        self.rec: Optional[SessionRecorder] = None
        self.q: queue.Queue = queue.Queue()
        self.last_dir: Optional[str] = None
        self.sleep_state: Optional[dict] = None
        self.finishing = False
        self.tick_n = 0
        self._style()
        self._build()
        self.refresh_ports()
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.after(500, self.tick)
        if smoke:
            self.after(300, self._smoke_start)

    # ------------------------------------------------------------ giao diện
    def _style(self) -> None:
        st = ttk.Style(self)
        if "vista" in st.theme_names() and sys.platform.startswith("win"):
            st.theme_use("vista")
        else:
            st.theme_use("clam")
        st.configure(".", font=FONT)
        st.configure("Start.TButton", font=(FAMILY, 11, "bold"), padding=(14, 6))
        st.configure("Small.TLabel", font=(FAMILY, 9), foreground="#666")

    def _tile(self, parent, title: str, unit: str, var: tk.StringVar, big: bool = True) -> tk.Frame:
        f = tk.Frame(parent, bg="#ffffff", highlightthickness=1, highlightbackground="#d4d4d4", padx=10, pady=5)
        tk.Label(f, text=title, bg="#ffffff", fg="#666666", font=(FAMILY, 9)).pack(anchor="w")
        row = tk.Frame(f, bg="#ffffff")
        row.pack(anchor="w")
        tk.Label(row, textvariable=var, bg="#ffffff", fg="#1a1a1a", font=BIG if big else MID).pack(side="left")
        tk.Label(row, text=" " + unit, bg="#ffffff", fg="#666666", font=FONT).pack(side="left", pady=(6, 0))
        return f

    def _build(self) -> None:
        pad = {"padx": 12}
        # --- kết nối
        c = ttk.LabelFrame(self, text="Kết nối đồng hồ DTSU666", padding=8)
        c.pack(fill="x", pady=(10, 4), **pad)
        ttk.Label(c, text="Cổng").grid(row=0, column=0, padx=(0, 4))
        self.v_port = tk.StringVar(value=self.s.port)
        self.cb_port = ttk.Combobox(c, textvariable=self.v_port, width=24, state="readonly")
        self.cb_port.grid(row=0, column=1)
        ttk.Button(c, text="Làm mới", command=self.refresh_ports).grid(row=0, column=2, padx=6)
        ttk.Label(c, text="Baud").grid(row=0, column=3, padx=(10, 4))
        self.v_baud = tk.StringVar(value=str(self.s.baud))
        ttk.Combobox(c, textvariable=self.v_baud, width=7, state="readonly",
                     values=["1200", "2400", "4800", "9600", "19200"]).grid(row=0, column=4)
        ttk.Label(c, text="Địa chỉ").grid(row=0, column=5, padx=(10, 4))
        self.v_addr = tk.IntVar(value=self.s.address)
        ttk.Spinbox(c, from_=1, to=247, width=5, textvariable=self.v_addr).grid(row=0, column=6)
        ttk.Label(c, text="Parity").grid(row=0, column=7, padx=(10, 4))
        self.v_parity = tk.StringVar(value=next(k for k, v in PARITY.items() if v == self.s.parity))
        ttk.Combobox(c, textvariable=self.v_parity, width=6, state="readonly",
                     values=list(PARITY)).grid(row=0, column=8)
        self.v_demo = tk.BooleanVar(value=self.s.demo)
        ttk.Checkbutton(c, text="Chạy thử (Demo)", variable=self.v_demo).grid(row=0, column=9, padx=12)
        self.btn_conn = ttk.Button(c, text="Kết nối", command=self.toggle_connect)
        self.btn_conn.grid(row=0, column=10, padx=(4, 8))
        self.v_status = tk.StringVar(value="Chưa kết nối")
        self.lbl_status = ttk.Label(c, textvariable=self.v_status, foreground="#666")
        self.lbl_status.grid(row=1, column=0, columnspan=10, sticky="w", pady=(6, 0))
        ttk.Button(c, text="Nâng cao…", command=self.advanced).grid(row=0, column=11, padx=(8, 0))
        c.columnconfigure(10, weight=1)

        # --- số đo
        g = ttk.Frame(self)
        g.pack(fill="x", pady=4, **pad)
        names = [("Công suất P tổng", "kW", "p"), ("Điện năng", "kWh", "kwh"), ("Hệ số công suất PF", "", "pf"),
                 ("Tần số", "Hz", "hz"), ("Dòng Ia", "A", "ia"), ("Dòng Ib", "A", "ib"), ("Dòng Ic", "A", "ic")]
        self.mv: dict[str, tk.StringVar] = {}
        for k, (t, u, key) in enumerate(names):
            self.mv[key] = tk.StringVar(value="--")
            self._tile(g, t, u, self.mv[key]).grid(row=k // 4, column=k % 4, sticky="nsew", padx=3, pady=3)
        self.mv["u"] = tk.StringVar(value="-- / -- / --")
        self._tile(g, "Điện áp Ua / Ub / Uc", "V", self.mv["u"], big=False).grid(row=1, column=3, sticky="nsew", padx=3, pady=3)
        for k in range(4):
            g.columnconfigure(k, weight=1, uniform="m")

        # --- biểu đồ
        ch = ttk.Frame(self)
        ch.pack(fill="both", expand=True, pady=4, **pad)
        bar = ttk.Frame(ch)
        bar.pack(fill="x")
        ttk.Label(bar, text="Biểu đồ trực tiếp:", font=(FAMILY, 10, "bold")).pack(side="left")
        self.v_mode = tk.StringVar(value="kw")
        ttk.Radiobutton(bar, text="Công suất kW", variable=self.v_mode, value="kw").pack(side="left", padx=8)
        ttk.Radiobutton(bar, text="Dòng 3 pha", variable=self.v_mode, value="i").pack(side="left")
        ttk.Label(bar, text="Khoảng xem").pack(side="left", padx=(20, 4))
        self.v_win = tk.StringVar(value=next((k for k, v in CHART_WINDOWS.items() if v == self.s.chart_window_min * 60), "1 giờ"))
        ttk.Combobox(bar, textvariable=self.v_win, width=8, state="readonly", values=list(CHART_WINDOWS)).pack(side="left")
        self.chart = LiveChart(ch)
        self.chart.pack(fill="both", expand=True, pady=(4, 0))

        # --- thống kê phiên đo
        sf = ttk.Frame(self)
        sf.pack(fill="x", pady=4, **pad)
        self.sv = {k: tk.StringVar(value="--") for k in ("peak", "avg", "dem", "kwh", "time")}
        for k, (t, u, key, big) in enumerate([("kW đỉnh", "kW", "peak", True), ("kW trung bình", "kW", "avg", True),
                                              ("Demand đỉnh", "kW", "dem", True), ("kWh phiên này", "kWh", "kwh", True),
                                              ("Đã đo", "", "time", False)]):
            self._tile(sf, t, u, self.sv[key], big=big).grid(row=0, column=k, sticky="nsew", padx=3)
            sf.columnconfigure(k, weight=1, uniform="s")

        # --- điều khiển phiên đo
        m = ttk.LabelFrame(self, text="Phiên đo", padding=8)
        m.pack(fill="x", pady=4, **pad)
        ttk.Label(m, text="Thời gian đo").grid(row=0, column=0, sticky="w")
        self.v_h = tk.IntVar(value=self.s.hours)
        self.v_m = tk.IntVar(value=self.s.minutes)
        self.sp_h = ttk.Spinbox(m, from_=0, to=720, width=5, textvariable=self.v_h)
        self.sp_h.grid(row=0, column=1, padx=(6, 2))
        ttk.Label(m, text="giờ").grid(row=0, column=2)
        self.sp_m = ttk.Spinbox(m, from_=0, to=59, width=4, textvariable=self.v_m)
        self.sp_m.grid(row=0, column=3, padx=(8, 2))
        ttk.Label(m, text="phút   (0 giờ 0 phút = đo đến khi bấm Dừng)", style="Small.TLabel").grid(row=0, column=4, sticky="w")
        ttk.Label(m, text="Ghi mỗi").grid(row=0, column=5, padx=(20, 4))
        self.v_int = tk.IntVar(value=self.s.interval_s)
        self.sp_int = ttk.Spinbox(m, from_=1, to=600, width=5, textvariable=self.v_int)
        self.sp_int.grid(row=0, column=6)
        ttk.Label(m, text="giây").grid(row=0, column=7, padx=(2, 0))
        self.btn_start = ttk.Button(m, text="Bắt đầu đo", style="Start.TButton", command=self.start_measure)
        self.btn_start.grid(row=0, column=8, rowspan=2, padx=(24, 0), sticky="e")
        m.columnconfigure(8, weight=1)

        ttk.Label(m, text="Hết giờ").grid(row=1, column=0, sticky="w", pady=(8, 0))
        self.v_after = tk.StringVar(value=next(k for k, v in AFTER.items() if v == self.s.after_action))
        self.cb_after = ttk.Combobox(m, textvariable=self.v_after, width=34, state="readonly", values=list(AFTER))
        self.cb_after.grid(row=1, column=1, columnspan=4, sticky="w", padx=(6, 0), pady=(8, 0))
        ttk.Label(m, text="sau").grid(row=1, column=5, padx=(20, 4), pady=(8, 0))
        self.v_idle = tk.IntVar(value=self.s.idle_minutes)
        self.sp_idle = ttk.Spinbox(m, from_=1, to=120, width=5, textvariable=self.v_idle)
        self.sp_idle.grid(row=1, column=6, pady=(8, 0))
        ttk.Label(m, text="phút không thao tác").grid(row=1, column=7, columnspan=1, sticky="w", padx=(2, 0), pady=(8, 0))

        ttk.Label(m, text="Tên mẻ / ghi chú").grid(row=2, column=0, sticky="w", pady=(8, 0))
        self.v_note = tk.StringVar()
        ttk.Entry(m, textvariable=self.v_note).grid(row=2, column=1, columnspan=7, sticky="ew", padx=(6, 0), pady=(8, 0))
        ttk.Label(m, text="Ngưỡng điện lực").grid(row=3, column=0, sticky="w", pady=(8, 0))
        self.v_thr = tk.DoubleVar(value=self.s.threshold_kw)
        self.sp_thr = ttk.Spinbox(m, from_=0, to=5000, increment=5, width=7, textvariable=self.v_thr)
        self.sp_thr.grid(row=3, column=1, padx=(6, 2), pady=(8, 0), sticky="w")
        ttk.Label(m, text="kW (0 = không dùng), tính demand trung bình trượt", style="Small.TLabel").grid(
            row=3, column=2, columnspan=6, sticky="w", pady=(8, 0))

        pr = ttk.Frame(self)
        pr.pack(fill="x", pady=(2, 0), **pad)
        self.pb = ttk.Progressbar(pr, mode="determinate", maximum=100)
        self.pb.pack(side="left", fill="x", expand=True)
        self.v_remain = tk.StringVar(value="")
        ttk.Label(pr, textvariable=self.v_remain, width=34, anchor="e").pack(side="left", padx=(8, 0))

        # --- nhãn giai đoạn
        lf = ttk.Frame(self)
        lf.pack(fill="x", pady=4, **pad)
        ttk.Label(lf, text="Gắn nhãn giai đoạn:").pack(side="left")
        self.v_label = tk.StringVar()
        self.cb_label = ttk.Combobox(lf, textvariable=self.v_label, width=24, values=PHASES)
        self.cb_label.pack(side="left", padx=6)
        self.cb_label.bind("<Return>", lambda e: self.mark())
        ttk.Button(lf, text="Đánh dấu", command=self.mark).pack(side="left")
        self.v_marked = tk.StringVar()
        ttk.Label(lf, textvariable=self.v_marked, style="Small.TLabel").pack(side="left", padx=10)
        ttk.Button(lf, text="Tạo báo cáo từ CSV…", command=self.report_from_csv).pack(side="right")
        ttk.Button(lf, text="Mở thư mục log", command=self.open_logs).pack(side="right", padx=6)
        self.btn_report = ttk.Button(lf, text="Mở báo cáo", command=self.open_report)

        # --- thanh thông báo
        self.v_info = tk.StringVar(value="Cắm cáp USB-RS485, chọn cổng COM rồi bấm Kết nối.")
        self.lbl_info = tk.Label(self, textvariable=self.v_info, anchor="w", justify="left", bg="#e8eef6",
                                 fg="#1a1a1a", padx=12, pady=6, font=FONT, wraplength=1000)
        self.lbl_info.pack(fill="x", side="bottom")
        self.bind("<Configure>", lambda e: self.lbl_info.configure(wraplength=max(300, self.winfo_width() - 30)))

    # ------------------------------------------------------------ kết nối
    def refresh_ports(self) -> None:
        ports = list_ports()
        self._ports = ports
        self.cb_port["values"] = [f"{d}  {desc}" if desc else d for d, desc in ports]
        cur = self.v_port.get()
        match = next((v for v, (d, _) in zip(self.cb_port["values"], ports) if d == cur), None)
        if match:
            self.cb_port.set(match)
        elif ports:
            self.cb_port.current(0)
        else:
            self.cb_port.set("")

    def _read_settings(self) -> None:
        s = self.s
        port = self.cb_port.get().split("  ")[0].strip()
        s.port, s.demo = port, bool(self.v_demo.get())
        s.baud = int(self.v_baud.get() or 9600)
        s.address = int(self.v_addr.get() or 1)
        s.parity = PARITY[self.v_parity.get()]
        s.interval_s = max(1, int(self.v_int.get() or 5))
        s.hours = max(0, int(self.v_h.get() or 0))
        s.minutes = max(0, min(59, int(self.v_m.get() or 0)))
        s.after_action = AFTER[self.v_after.get()]
        s.idle_minutes = max(1, int(self.v_idle.get() or 5))
        s.threshold_kw = max(0.0, float(self.v_thr.get() or 0))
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
            self.btn_conn.configure(text="Kết nối")
            self.v_status.set("Chưa kết nối")
            self.lbl_status.configure(foreground="#666")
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
        self.btn_conn.configure(text="Ngắt")
        self.v_status.set("Đang kết nối…")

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
        self.btn_start.configure(text="Dừng đo")
        for wdg in (self.sp_h, self.sp_m, self.sp_int, self.cb_after, self.sp_idle, self.sp_thr):
            wdg.configure(state="disabled")
        self.btn_report.pack_forget()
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
        self.btn_start.configure(text="Bắt đầu đo")
        for wdg, st in ((self.sp_h, "normal"), (self.sp_m, "normal"), (self.sp_int, "normal"),
                        (self.cb_after, "readonly"), (self.sp_idle, "normal"), (self.sp_thr, "normal")):
            wdg.configure(state=st)
        self.set_info("Đã dừng ghi. Đang tạo báo cáo…", "#fdf1d8")
        self.pb["value"] = 0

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
    def set_info(self, text: str, bg: str = "#e8eef6") -> None:
        self.v_info.set(text)
        self.lbl_info.configure(bg=bg)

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
            self.v_status.set(f"● Đã kết nối  (CT cài trong đồng hồ: {ct:g}/5)" if not self.s.demo
                              else f"● Demo  (CT {ct:g}/5)")
            self.lbl_status.configure(foreground="#0a7a2a")
        elif status == "lost":
            self.v_status.set("● Mất kết nối, đang nối lại…")
            self.lbl_status.configure(foreground="#c62828")
        else:
            self.v_status.set("● Đang kết nối…")
            self.lbl_status.configure(foreground="#b26a00")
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
        level = "#e8eef6"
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
            if msgs and level == "#e8eef6":
                level = "#fdf1d8"
        if msgs:
            self.set_info("\n".join(msgs[:3]), level)
        elif self.rec is None and status == "ok":
            self.set_info("Đã kết nối. Chọn thời gian đo rồi bấm 'Bắt đầu đo'.", "#e8eef6")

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
            self.pb["value"] = min(100, el / total * 100)
            self.v_remain.set(f"Còn {hms(self.rec_end - now)}  ·  xong lúc {datetime.fromtimestamp(self.rec_end):%H:%M}")
            if now >= self.rec_end:
                self.stop_measure("timer")
        else:
            self.pb["value"] = 0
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
            self.btn_report.pack(side="right", padx=6)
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
                dlg = tk.Toplevel(self)
                dlg.title("Sắp vào chế độ ngủ")
                dlg.attributes("-topmost", True)
                dlg.resizable(False, False)
                st["lbl"] = tk.StringVar()
                ttk.Label(dlg, textvariable=st["lbl"], padding=18, font=(FAMILY, 11)).pack()
                ttk.Button(dlg, text="Hủy, không ngủ", command=self.cancel_sleep).pack(pady=(0, 14))
                st["dlg"] = dlg
                st["last"] = time.time()
        else:
            now = time.time()
            if now - st["last"] >= 1.0:
                st["countdown"] -= int(now - st["last"])
                st["last"] = now
            if idle < 2.0:        # có người thao tác
                self.cancel_sleep()
                self.set_info("Đã hủy tự ngủ vì có người thao tác.", "#e8eef6")
                return
            if st["countdown"] <= 0:
                self.cancel_sleep()
                self.set_info("Đang cho máy vào chế độ ngủ…", "#e8eef6")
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
        self.btn_report.pack(side="right", padx=6)
        self.set_info(f"Đã tạo báo cáo trong: {self.last_dir}", "#e6f4ea")
        open_path(res["html"])

    def advanced(self) -> None:
        d = tk.Toplevel(self)
        d.title("Nâng cao")
        d.transient(self)
        d.resizable(False, False)
        v1 = tk.BooleanVar(value=self.s.scale_secondary)
        v2 = tk.BooleanVar(value=self.s.scale_energy)
        v3 = tk.BooleanVar(value=self.s.swap_words)
        v4 = tk.IntVar(value=self.s.demand_min)
        f = ttk.Frame(d, padding=14)
        f.pack()
        ttk.Checkbutton(f, text="Nhân dòng/công suất/điện áp với tỉ số CT, PT (theo tài liệu hãng, nên bật)",
                        variable=v1).pack(anchor="w")
        ttk.Checkbutton(f, text="Nhân kWh với tỉ số CT (chỉ bật nếu kWh trên phần mềm nhỏ hơn màn hình đồng hồ đúng CT lần)",
                        variable=v2).pack(anchor="w", pady=4)
        ttk.Checkbutton(f, text="Đảo thứ tự word của số thực (hiếm, chỉ khi số liệu vô lý)", variable=v3).pack(anchor="w")
        r = ttk.Frame(f)
        r.pack(anchor="w", pady=8)
        ttk.Label(r, text="Chu kỳ demand điện lực:").pack(side="left")
        ttk.Combobox(r, textvariable=v4, values=[15, 30, 60], width=5, state="readonly").pack(side="left", padx=6)
        ttk.Label(r, text="phút").pack(side="left")
        ttk.Label(f, text="Thay đổi có hiệu lực ở lần Kết nối / Bắt đầu đo kế tiếp.", style="Small.TLabel").pack(anchor="w")

        def ok() -> None:
            self.s.scale_secondary, self.s.scale_energy, self.s.swap_words = v1.get(), v2.get(), v3.get()
            self.s.demand_min = int(v4.get())
            save(self.base, self.s)
            d.destroy()

        ttk.Button(f, text="Lưu", command=ok).pack(anchor="e", pady=(8, 0))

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
        self.v_int.set(1)
        self.s.after_action = "none"
        self.v_after.set(next(k for k, v in AFTER.items() if v == "none"))
        self.toggle_connect()
        self.after(3500, lambda: self.start_measure(duration_s=7))
        self.after(30000, self._smoke_timeout)

    def _smoke_timeout(self) -> None:
        if self.smoke_ok is None:
            self.smoke_ok = False
            self.destroy()
