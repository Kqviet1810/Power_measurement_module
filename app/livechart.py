"""Biểu đồ trực tiếp vẽ trên tk.Canvas (không cần thư viện ngoài)."""
from __future__ import annotations

import math
import sys
import time
import tkinter as tk
from typing import Sequence

FAMILY = "Segoe UI" if sys.platform.startswith("win") else "DejaVu Sans"
BLUE, ORANGE, TEAL = "#257de0", "#f47230", "#00b894"
TICKS = [60, 120, 300, 600, 900, 1800, 3600, 7200, 14400]


def nice_step(rng: float, n: int = 4) -> float:
    raw = rng / n if rng > 0 else 1.0
    p = 10 ** math.floor(math.log10(raw))
    f = raw / p
    return (1 if f < 1.5 else 2 if f < 3 else 5 if f < 7 else 10) * p


class LiveChart(tk.Canvas):
    def __init__(self, master, **kw):
        super().__init__(master, bg="white", highlightthickness=1, highlightbackground="#d0d0d0", height=200, **kw)

    def draw(self, snaps: Sequence, mode: str, window_s: float) -> None:
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w < 120 or h < 80:
            return
        ml, mr, mt, mb = 54, 14, 14, 24
        now = snaps[-1].t if snaps else time.time()
        first = snaps[0].t if snaps else now
        window_s = max(300.0, min(window_s, now - first + 5))      # chưa đủ dữ liệu thì co trục thời gian lại
        t0 = now - window_s
        pts = [s for s in snaps if s.t >= t0]
        if mode == "i":
            series = [("Ia", lambda s: s.ia, BLUE, ()), ("Ib", lambda s: s.ib, ORANGE, (8, 3)),
                      ("Ic", lambda s: s.ic, TEAL, (2, 3))]
            unit = "A"
        else:
            series = [("P", lambda s: s.p_kw, BLUE, ())]
            unit = "kW"
        top = max([f(s) for s in pts for _, f, _, _ in series] + [1.0])
        step = nice_step(top * 1.08)
        ymax = math.ceil(top * 1.08 / step) * step
        x = lambda t: ml + (t - t0) / window_s * (w - ml - mr)
        y = lambda v: h - mb - v / ymax * (h - mt - mb)
        v = 0.0
        while v <= ymax + 1e-9:
            self.create_line(ml, y(v), w - mr, y(v), fill="#ececec")
            self.create_text(ml - 6, y(v), text=f"{v:g}", anchor="e", font=(FAMILY, 8), fill="#666")
            v += step
        self.create_text(8, mt, text=unit, anchor="nw", font=(FAMILY, 8), fill="#666")
        tick = next((q for q in TICKS if window_s / q <= 7), 14400)
        t = math.ceil(t0 / tick) * tick
        while t <= now:
            self.create_line(x(t), h - mb, x(t), h - mb + 3, fill="#999")
            self.create_text(x(t), h - mb + 12, text=time.strftime("%H:%M", time.localtime(t)),
                             font=(FAMILY, 8), fill="#666")
            t += tick
        self.create_line(ml, h - mb, w - mr, h - mb, fill="#c2c2c2")
        if len(pts) < 2:
            self.create_text(w / 2, h / 2, text="Chưa có dữ liệu", fill="#999")
            return
        stride = max(1, len(pts) // max(1, (w - ml - mr)))
        shown = pts[::stride]
        for name, f, color, dash in series:
            coords: list[float] = []
            for s in shown:
                coords += [x(s.t), y(f(s))]
            if len(coords) >= 4:
                kw = {"dash": dash} if dash else {}
                self.create_line(*coords, fill=color, width=2, **kw)
        lx = ml + 8
        for name, _, color, dash in series:
            kw = {"dash": dash} if dash else {}
            self.create_line(lx, mt + 4, lx + 18, mt + 4, fill=color, width=2, **kw)
            self.create_text(lx + 22, mt + 4, text=name, anchor="w", font=(FAMILY, 8), fill="#444")
            lx += 60
