"""Đọc các file CSV do firmware (chạy trên PC với phần cứng giả) ghi ra, bằng chính hàm đọc và phân tích của app PC.

Chạy bởi run_tests.sh sau test_firmware. Kiểm tra: tiêu đề khớp app, đọc được bằng read_csv, thời gian tăng dần,
kWh tích phân khớp kWh đồng hồ, báo cáo HTML/XLSX của app sinh ra được từ file firmware.
"""
from __future__ import annotations

import glob
import json
import os
import sys
import time

os.environ.setdefault("TZ", "Asia/Ho_Chi_Minh")
if hasattr(time, "tzset"):
    time.tzset()

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(HERE, "..", "..")))

from app.reports import generate_reports  # noqa: E402
from app.session import HEADER, Sample, analyze, read_csv  # noqa: E402

fails = 0
checks = 0


def check(cond, msg):
    global fails, checks
    checks += 1
    if not cond:
        fails += 1
        print("  [FAIL]", msg)


def read_meta(d):
    m = {}
    p = os.path.join(d, "meta.txt")
    if os.path.exists(p):
        for line in open(p, encoding="utf-8").read().splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                m[k] = v
    return m


def header_cols(path):
    first = open(path, encoding="utf-8-sig").readline().rstrip("\r\n")
    delim = ";" if ";" in first else ","
    return first.split(delim)


def check_dir(d):
    name = os.path.basename(d)
    meta = read_meta(d)
    files = sorted(glob.glob(os.path.join(d, "du_lieu_*.csv")))
    print(f"== {name}: {len(files)} file")
    if "files" in meta:
        check(len(files) == int(meta["files"]), f"{name}: số file {len(files)} != {meta['files']}")
    samples: list[Sample] = []
    for f in files:
        cols = header_cols(f)
        check(cols[:12] == HEADER, f"{name}/{os.path.basename(f)}: tiêu đề khác app: {cols[:12]}")
        check(len(cols) == 14, f"{name}: có 14 cột, được {len(cols)}")
        raw = open(f, "rb").read()
        check(raw.startswith(b"\xef\xbb\xbf"), f"{name}: thiếu BOM UTF-8")
        part = read_csv(f)
        check(len(part) > 0, f"{name}: không đọc được dòng nào")
        samples += part
    if not samples:
        return
    ts = [s.t for s in samples]
    check(all(b >= a for a, b in zip(ts, ts[1:])), f"{name}: thời gian không tăng dần")
    if "rows" in meta:
        check(len(samples) == int(meta["rows"]), f"{name}: read_csv đọc {len(samples)} dòng, firmware báo {meta['rows']}")
    if "t_first" in meta:
        check(abs(ts[0] - float(meta["t_first"])) < 10, f"{name}: dòng đầu lệch {ts[0] - float(meta['t_first']):.1f}s")
    if "t_last" in meta:
        check(abs(ts[-1] - float(meta["t_last"])) < 10, f"{name}: dòng cuối lệch {ts[-1] - float(meta['t_last']):.1f}s")
    if "allow_gap" not in meta:
        check(max(b - a for a, b in zip(ts, ts[1:])) <= 12.0, f"{name}: có khoảng trống dữ liệu lớn")
    if "labels" in meta:
        got = sorted({s.label for s in samples if s.label})
        check(got == sorted(meta["labels"].split("|")), f"{name}: nhãn {got}")
    if "kwh_delta" in meta:
        r = analyze(samples)
        want = float(meta["kwh_delta"])
        check(abs(r["kwh_integral"] - want) / want < 0.015, f"{name}: kWh tích phân {r['kwh_integral']:.2f} vs đồng hồ {want:.2f}")
        check(r["kwh_meter"] is not None and abs(r["kwh_meter"] - want) / want < 0.01,
              f"{name}: kWh đồng hồ trong CSV {r['kwh_meter']} vs {want:.2f}")
        check(r["gaps"] == 0, f"{name}: phát hiện {r['gaps']} khoảng trống")
        print(f"   kWh tích phân {r['kwh_integral']:.2f}, kWh đồng hồ {r['kwh_meter']:.2f}, đỉnh {r['peak_kw']:.1f} kW, "
              f"demand đỉnh {r['peak_demand']:.1f} kW")
        # app PC làm được báo cáo từ file của firmware
        res = generate_reports(files[0])
        check(not res["errors"] and res["html"] and res["xlsx"], f"{name}: tạo báo cáo lỗi: {res['errors']}")
        if res["html"]:
            check(os.path.getsize(res["html"]) > 5000, f"{name}: báo cáo HTML quá nhỏ")
    lj = os.path.join(d, "live.json")
    if os.path.exists(lj):
        j = json.load(open(lj, encoding="utf-8"))
        for k in ("time", "p", "kwh", "ia", "ib", "ic", "ua", "ub", "uc", "pf", "hz", "avg", "avg_ready", "peak",
                  "thr", "over", "meter_ok", "sd_ok", "time_ok", "rows", "errs", "msg"):
            check(k in j, f"{name}: live.json thiếu {k}")
        check(j["msg"] == "Đang đo bình thường" and j["meter_ok"] == 1 and j["sd_ok"] == 1, f"{name}: live.json {j}")
        print("   live.json hợp lệ, thời gian", j["time"], "P", j["p"], "kW")


def check_streams():
    for f in sorted(glob.glob(os.path.join(HERE, "build", "stream_*.csv"))):
        print("== chuỗi golden", os.path.basename(f))
        got = read_csv(f)
        # đối chiếu với chính mẫu Python đã sinh (cùng seed như gen_golden)
        sys.path.insert(0, HERE)
        import gen_golden as g
        from datetime import datetime, timedelta, timezone
        t0 = datetime(2026, 12, 25, 23, 50, 0, tzinfo=timezone(timedelta(hours=7))).timestamp()
        nm = os.path.basename(f)[7:-4]
        want = {"steady": g.make_samples(1, 1500, 5.0, t0),
                "gaps": g.make_samples(2, 1500, 5.0, t0, gap_at=(300, 900), labels={10: "Gia_nhiet", 700: "Giu_nhiet"}),
                "fast": g.make_samples(3, 900, 2.0, t0, gap_at=(450,))}[nm]
        check(len(got) == len(want), f"{nm}: {len(got)} vs {len(want)} dòng")
        bad = 0
        for a, b in zip(got, want):
            ok = (abs(a.t - round(b.t)) <= 1 and abs(a.p_kw - b.p_kw) < 6e-4 and abs(a.kwh - b.kwh) < 6e-3 and
                  abs(a.ia - b.ia) < 6e-3 and abs(a.ua - b.ua) < 0.06 and abs(a.pf - b.pf) < 6e-4 and a.label == b.label)
            bad += not ok
        check(bad == 0, f"{nm}: {bad} dòng khác dữ liệu gốc")
        ra, rb = analyze(got), analyze(want)
        check(abs(ra["kwh_integral"] - rb["kwh_integral"]) / rb["kwh_integral"] < 1e-3, f"{nm}: kWh tích phân lệch")
        check(abs(ra["peak_kw"] - rb["peak_kw"]) < 1e-3, f"{nm}: kW đỉnh lệch")


for d in sorted(glob.glob(os.path.join(HERE, "build", "out", "*"))):
    if os.path.isdir(d):
        check_dir(d)
check_streams()
print(f"\n{checks} phép kiểm Python, {fails} lỗi")
sys.exit(1 if fails else 0)
