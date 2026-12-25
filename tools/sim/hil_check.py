"""Thử trên mạch thật: PC làm đồng hồ DTSU666 giả trên module USB-RS485, đồng thời đọc Serial của ESP32.

    python tools/sim/hil_check.py --meter COM4 --esp COM5 [--seconds 30]
    python tools/sim/hil_check.py --meter COM4 --esp COM5 --probe    (ESP32 đang nạp sketch pin_probe)

Đóng mọi chương trình đang giữ cổng (tab web đang nối cáp, Serial Monitor) trước khi chạy. Cần: pip install pyserial
"""
import argparse
import sys
import time
from pathlib import Path

import serial

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "rs485_test"))
import pc_slave  # noqa: E402


def open_esp(port):
    s = serial.Serial()
    s.port, s.baudrate, s.timeout = port, 115200, 0.02
    s.dtr = s.rts = False  # không để mạch tự reset hay vào chế độ nạp
    s.open()
    return s


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--meter", required=True, help="cổng của module USB-RS485")
    ap.add_argument("--esp", required=True, help="cổng của ESP32")
    ap.add_argument("--seconds", type=float, default=30)
    ap.add_argument("--probe", action="store_true")
    a = ap.parse_args()
    meter, framer = pc_slave.Meter(1), pc_slave.Framer(1)
    rs = serial.Serial(a.meter, 9600, timeout=0.02)
    es = open_esp(a.esp)
    got, buf, last = b"", b"", 0.0
    end = time.time() + a.seconds
    while time.time() < end:
        if a.probe and time.time() - last > 0.25:
            last = time.time()
            rs.write(b"PC-hello\n")
        d = rs.read(64)
        if d:
            got += d
            if not a.probe:
                for q in framer.feed(d, time.monotonic()):
                    r = meter.answer(q, time.monotonic())
                    if r:
                        rs.write(r)
                        rs.flush()
        buf += es.read(es.in_waiting or 0)
    rs.close()
    es.close()
    lines = buf.decode("utf-8", "replace").splitlines()
    if a.probe:
        print("\n".join(x for x in lines if x.startswith("PHA")))
        print(f"PC nhận {len(got)} byte: ESP-A x{got.count(b'ESP-A')}, ESP-B x{got.count(b'ESP-B')}")
        return 0
    print(f"PC nhận {len(got)} byte, yêu cầu hợp lệ {meter.requests}, đã trả lời {meter.responses}")
    print("\n".join([x for x in lines if x and not x.startswith("@LIVE")][-6:]))
    live = [x for x in lines if x.startswith("@LIVE ")]
    print(live[-1][:300] if live else "Không thấy dòng @LIVE từ ESP32")
    return 0 if meter.responses else 1


if __name__ == "__main__":
    sys.exit(main())
