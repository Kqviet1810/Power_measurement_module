"""Sinh file CSV giả lập bằng app/session.py và số liệu mong đợi từ analyze().

Dùng: python tests_web/gen_expected.py <thư_mục_ra>
Không chứa dữ liệu thật: mọi số đều tạo bằng bộ sinh số giả ngẫu nhiên cố định.
"""
import csv
import json
import math
import os
import random
import sys
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
from app.session import HEADER, Sample, analyze, read_csv, sample_row  # noqa: E402

out = sys.argv[1]
os.makedirs(out, exist_ok=True)
rnd = random.Random(669)
T0 = int(time.mktime((2026, 12, 20, 6, 0, 0, 0, 0, -1)))


def make(t, p, kwh, label=""):
    pf = 0.6 + 0.35 * min(1, p / 60)
    u = 228 + rnd.uniform(-1, 1)
    i = p * 1000 / (3 * u * pf)
    return Sample(t, p, kwh, i, i * 0.98, i * 1.02, u, u - 1.4, u + 1.6, pf, 50 + rnd.uniform(-.05, .05), label)


# ---- Bộ 1: 4 giờ, chu kỳ 5 s, chia hai file (A ';' ',' và B ',' '.') ----
samples, kwh, prev = [], 5000.0, None
total = 4 * 3600
for s in range(0, total, 5):
    if 4200 <= s < 4320:      # khoảng trống 2 phút trong file A
        continue
    if 9000 <= s < 9020:      # khoảng trống 25 s (4 mẫu mất, lớn hơn 15 s)
        continue
    if 7200 <= s < 7260:      # khoảng trống 60 s nằm giữa hai file A/B
        continue
    if s < 120:
        p = 2.5 + rnd.random()
    elif s < 210:
        p = 2.5 + 107.5 * (s - 120) / 90 + rnd.uniform(-1, 1)
    elif s < 9600:
        p = 110 + rnd.uniform(-2, 2) + 3 * math.sin(s / 200)
    else:
        p = 8 + rnd.uniform(-1, 1)
    if prev is not None:
        kwh += (prev[0] + p) / 2 * (s - prev[1]) / 3600
    prev = (p, s)
    label = {0: "Khởi động", 120: "Tăng tải", 210: "Giữ 110 kW", 9600: "Làm nguội, xả khí; bước 2"}.get(s, "")
    samples.append(make(T0 + s, round(p, 3), round(kwh, 2), label))
# vài dòng p âm và PF = 0 để thử các nhánh
samples[50].p_kw = -0.4
samples[60].pf = 0.0
samples[70].p_kw = 0.8  # dưới 1 kW nên không tính PF

split = next(i for i, s in enumerate(samples) if s.t - T0 >= 7260)
A, B = samples[:split], samples[split:]

semi_lines = [";".join(HEADER)]
with open(os.path.join(out, "a_semi.csv"), "w", newline="", encoding="utf-8-sig") as f:
    w = csv.writer(f, delimiter=";", lineterminator="\n")
    w.writerow(HEADER)
    for k, s in enumerate(A):
        w.writerow(sample_row(s, ","))
        if k == 100:
            f.write("dong hong;khong phai so\n")           # dòng hỏng 1
        if k == 200:
            f.write("\n")                                  # dòng trống (không tính là hỏng)
        if k == 300:
            f.write("2026-12-20 07:00:00;1,0;2,0\n")       # dòng thiếu cột (hỏng 2)
        if k == 400:
            f.write("2026-13-45 99:00:00;1;1;1;1;1;1;1;1;1;1;\n")  # giờ sai (hỏng 3)
        if k == 500:
            f.write("2026-12-20 07:30:00;abc;1;1;1;1;1;1;1;1;1;\n")  # số sai (hỏng 4)
bad_a = 4

ext = HEADER + ["P TB 15 phút (kW)", "Vượt ngưỡng"]
with open(os.path.join(out, "b_comma.csv"), "w", newline="", encoding="utf-8") as f:
    w = csv.writer(f, delimiter=",", lineterminator="\r\n")
    w.writerow(ext)
    for s in B:
        w.writerow(sample_row(s, ".") + ["" if s.t - T0 < 8400 else f"{s.p_kw:.3f}", "1" if s.p_kw > 109 else "0"])

# ---- Bộ 2: chu kỳ 1 s, khoảng trống 12 s (tính) và 9 s (không tính), dấu ',' ----
C = []
t = T0
kwh = 100.0
for k in range(1800):
    step = 1
    if k in (300, 900):
        step = 12
    if k in (600, 1200):
        step = 9
    t += step
    p = 50 + 30 * math.sin(k / 80) + rnd.uniform(-1, 1)
    kwh += p / 3600 * step
    C.append(make(t, round(p, 3), round(kwh, 2), "Pha 1" if k == 0 else ("Pha 2" if k == 1000 else "")))
with open(os.path.join(out, "c_comma_1s.csv"), "w", newline="", encoding="utf-8") as f:
    w = csv.writer(f, delimiter=",", lineterminator="\n")
    w.writerow(HEADER)
    for s in C:
        w.writerow(sample_row(s, "."))


def clean(o):
    if isinstance(o, dict):
        return {k: clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [clean(v) for v in o]
    return o


def parsed(path):
    return [[s.t, s.p_kw, s.kwh, s.ia, s.ib, s.ic, s.ua, s.ub, s.uc, s.pf, s.hz, s.label] for s in read_csv(path)]


pa = read_csv(os.path.join(out, "a_semi.csv"))
pb = read_csv(os.path.join(out, "b_comma.csv"))
pc = read_csv(os.path.join(out, "c_comma_1s.csv"))
assert len(pa) == len(A) and len(pb) == len(B) and len(pc) == len(C), "Python đọc lại không đủ dòng"

exp = {
    "tz": time.tzname,
    "bad_a": bad_a,
    "a": {"parsed": parsed(os.path.join(out, "a_semi.csv")), "analyze": analyze(pa)},
    "b": {"parsed": parsed(os.path.join(out, "b_comma.csv")), "analyze": analyze(pb)},
    "c": {"parsed": parsed(os.path.join(out, "c_comma_1s.csv")), "analyze": analyze(pc)},
    "all_thr100": analyze(pa + pb, threshold_kw=100.0),
    "all_thr0": analyze(pa + pb),
}
with open(os.path.join(out, "expected.json"), "w", encoding="utf-8") as f:
    json.dump(exp, f, ensure_ascii=False)
print("OK", len(pa), len(pb), len(pc))
