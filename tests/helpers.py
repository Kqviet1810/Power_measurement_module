"""Tạo dữ liệu mẫu cho test và để xem thử báo cáo."""
from app import dtsu666 as d
from app.session import Sample

T0 = 1_797_300_000.0   # 2026-12-15 ~ 08:00 giờ Việt Nam


def make_samples(hours=8.0, interval=5.0, gap=None, labels=None, t0=T0, seed=7):
    labels = labels if labels is not None else {0: "Gia nhiệt", 2.0: "Giữ nhiệt", 5.5: "Làm nguội"}
    clk = {"t": t0}
    c = d.DtsuClient(d.SimTransport(clock=lambda: clk["t"], seed=seed))
    c.read_ratios()
    out, n = [], int(hours * 3600 / interval)
    pending = sorted(labels.items())
    for i in range(n + 1):
        el = i * interval
        clk["t"] = t0 + el
        if gap and gap[0] * 3600 <= el < gap[1] * 3600:
            continue
        s = c.read()
        s.t = t0 + el
        lab = ""
        while pending and el >= pending[0][0] * 3600:
            lab = pending.pop(0)[1]
        out.append(Sample.from_snapshot(s, lab))
    return out
