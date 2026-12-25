"""Sinh dữ liệu chuẩn từ chính code Python của app PC để đối chiếu với lõi C++ của firmware.

Ghi vào build/golden.txt:
  CASE/REG/EXP...: ảnh thanh ghi DTSU666 và kết quả giải mã mong đợi (DtsuClient của app)
  STREAM/S/DEMAND/EXPECT: chuỗi mẫu công suất và kết quả StatsAccumulator của app
  TZ: epoch và chuỗi giờ địa phương UTC+7 để kiểm hàm đổi ngày
"""
from __future__ import annotations

import math
import os
import random
import sys
from datetime import datetime, timedelta, timezone

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)

from app.dtsu666 import DtsuClient, build_read_request, crc16, float_to_regs  # noqa: E402
from app.session import Sample, StatsAccumulator  # noqa: E402

OUT = os.path.join(os.path.dirname(__file__), "build")
os.makedirs(OUT, exist_ok=True)


class ImageTransport:
    def __init__(self, image):
        self.image = image

    def read_registers(self, addr, start, count):
        return [self.image.get(start + i, 0) for i in range(count)]

    def close(self):
        pass


def put(img, reg, value, swap=False):
    hi, lo = float_to_regs(value)
    if swap:
        hi, lo = lo, hi
    img[reg], img[reg + 1] = hi, lo


def make_image(ct, pt10, swap, ua=231.4, ia_sec=3.4375, p_w_sec=1375.0):
    img = {0x0006: ct, 0x0007: pt10}
    for k, reg in enumerate((0x2006, 0x2008, 0x200A)):
        put(img, reg, (ua + (-0.8, 0.0, 0.9)[k]) * 10, swap)
    for k, reg in enumerate((0x200C, 0x200E, 0x2010)):
        put(img, reg, (ia_sec * (1.0, 0.99, 1.02)[k]) * 1000, swap)
    put(img, 0x2012, p_w_sec * 10, swap)
    for k, reg in enumerate((0x2014, 0x2016, 0x2018)):
        put(img, reg, p_w_sec / 3 * (1.0, 0.99, 1.01)[k] * 10, swap)
    put(img, 0x202A, 0.962 * 1000, swap)
    put(img, 0x2044, 50.02 * 100, swap)
    put(img, 0x101E, 1234.56, swap)
    return img


def write_cases(f):
    n = 0
    for ct, pt10, swap in ((80, 10, False), (80, 10, True), (1, 10, False), (200, 10, False), (80, 0, False)):
        for ss, se in ((True, False), (False, False), (True, True)):
            img = make_image(ct, pt10, swap)
            cl = DtsuClient(ImageTransport(img), addr=1, scale_secondary=ss, scale_energy=se, swap_words=False)
            cl.read_ratios()
            cl.detect_word_order()
            s = cl.read()
            f.write(f"CASE c{n} {ct} {pt10} {int(swap)} {int(ss)} {int(se)}\n")
            for reg, val in sorted(img.items()):
                f.write(f"REG {reg} {val}\n")
            f.write("EXP " + " ".join(f"{v:.9g}" for v in (s.ua, s.ub, s.uc, s.ia, s.ib, s.ic, s.p_kw, s.pf, s.hz,
                                                           s.kwh)) + "\n")
            f.write("END\n")
            n += 1


def write_stream(f, name, interval, demand_min, thr, samples):
    acc = StatsAccumulator(interval, demand_min, thr)
    f.write(f"STREAM {name} {interval} {demand_min} {thr}\n")
    for s in samples:
        acc.add(s)
        d = "none" if acc.demand_now is None else f"{acc.demand_now:.9g}"
        f.write(f"S {s.t:.3f} {s.p_kw:.6f} {s.kwh:.4f} {s.ia:.3f} {s.ib:.3f} {s.ic:.3f} {s.ua:.2f} {s.ub:.2f} "
                f"{s.uc:.2f} {s.pf:.4f} {s.hz:.3f} {s.label or '-'}\n")
        f.write(f"DEMAND {d}\n")
    r = acc.result()
    f.write(f"EXPECT peak_kw={r['peak_kw']:.9g} kwh_int={r['kwh_integral']:.9g} above_s={r['above_threshold_s']:.9g} "
            f"gaps={r['gaps']} peak_demand={'none' if r['peak_demand'] is None else format(r['peak_demand'], '.9g')} "
            f"n={r['samples']}\n")
    f.write("ENDSTREAM\n")


def make_samples(seed, n, interval, t0, gap_at=(), gap_len=60.0, labels=None):
    rng = random.Random(seed)
    out, t, kwh = [], t0, 1000.0
    for i in range(n):
        if i in gap_at:
            t += gap_len
        ramp = min(1.0, i * interval / 600.0)
        p = 8 + 105 * ramp + 15 * math.sin(i / 40.0) ** 3 + rng.uniform(-2, 2)
        p = max(p, 0.5)
        kwh += p * interval / 3600
        lab = (labels or {}).get(i, "")
        out.append(Sample(t, p, kwh, p * 1.5, p * 1.48, p * 1.52, 230.5, 231.1, 229.8, 0.95, 50.0, lab))
        t += interval
    return out


def main():
    path = os.path.join(OUT, "golden.txt")
    t0 = datetime(2026, 12, 25, 23, 50, 0, tzinfo=timezone(timedelta(hours=7))).timestamp()
    with open(path, "w", encoding="utf-8") as f:
        write_cases(f)
        write_stream(f, "steady", 5.0, 15.0, 100.0, make_samples(1, 1500, 5.0, t0))
        write_stream(f, "gaps", 5.0, 15.0, 90.0,
                     make_samples(2, 1500, 5.0, t0, gap_at=(300, 900), labels={10: "Gia_nhiet", 700: "Giu_nhiet"}))
        write_stream(f, "fast", 2.0, 5.0, 60.0, make_samples(3, 900, 2.0, t0, gap_at=(450,)))
        rng = random.Random(7)
        for _ in range(300):
            e = rng.uniform(1767225600, 1767225600 + 4 * 365 * 86400)
            dt = datetime.fromtimestamp(e, timezone(timedelta(hours=7)))
            f.write(f"TZ {e:.3f} {dt.strftime('%Y-%m-%d %H:%M:%S')}\n")
        for a, st, c in ((1, 0x2006, 20), (1, 0x202A, 2), (1, 0x101E, 2), (1, 0x0006, 2), (7, 0x2044, 2)):
            f.write(f"REQ {a} {st} {c} {build_read_request(a, st, c).hex()}\n")
        # kiểm tra CRC mẫu
        for body in (b"\x01\x03\x20\x06\x00\x14", b"\x01\x03\x00\x06\x00\x02", b"\x01\x03\x14\x00"):
            f.write(f"CRC {body.hex()} {crc16(body):04x}\n")
    print("đã ghi", path)


if __name__ == "__main__":
    main()
