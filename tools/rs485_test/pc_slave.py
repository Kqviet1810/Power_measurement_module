"""Đồng hồ DTSU666 GIẢ chạy trên PC, nối ra module USB-RS485: để thử ESP32-CAM (firmware ghi công suất) đọc qua dây A/B.

Chạy:   python pc_slave.py --port COM5          (Windows; xem số COM trong Device Manager)
        python pc_slave.py --list               (liệt kê cổng)
Cần:    pip install pyserial
Bảng thanh ghi, đơn vị, mã hoá float32 giống đồng hồ thật. Công suất dao động hình sin 10..110 kW, chu kỳ 120 s.
Đồng hồ giả này viết độc lập với phiên bản C++ trên ESP32 (dtsu_slave.h): hai bản cùng được kiểm tra với app PC.
"""
from __future__ import annotations

import argparse
import math
import struct
import sys
import time


def crc16(data: bytes) -> int:
    crc = 0xFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


def float_regs(v: float) -> tuple[int, int]:
    u = struct.unpack(">I", struct.pack(">f", v))[0]
    return u >> 16, u & 0xFFFF


class Meter:
    def __init__(self, addr: int = 1, ct: int = 80, kwh: float = 1234.5, clock=time.monotonic):
        self.addr, self.ct, self.kwh = addr, ct, kwh
        self.clock = clock
        self.t0 = self.last = clock()
        self.requests = self.responses = 0
        self.p = 0.0

    @staticmethod
    def power_kw(t: float) -> float:
        return 60.0 + 50.0 * math.sin(2 * math.pi * t / 120.0)

    def regs(self, now: float) -> dict[int, float]:
        t = now - self.t0
        self.p = self.power_kw(t)
        self.kwh += self.p * (now - self.last) / 3600.0
        self.last = now
        u, pf, ct, p = 230.0, 0.96, self.ct, self.p
        ip = p * 1000 / (3 * u * pf)
        f: dict[int, float] = {}
        for k, r in enumerate((0x2006, 0x2008, 0x200A)):
            f[r] = (u + (-0.8 + 0.8 * k)) * 10
        for k, r in enumerate((0x200C, 0x200E, 0x2010)):
            f[r] = ip * (1 + 0.01 * (k - 1)) / ct * 1000
        f[0x2012] = p * 1000 / ct * 10
        for r in (0x2014, 0x2016, 0x2018):
            f[r] = p * 1000 / 3 / ct * 10
        f[0x202A] = pf * 1000
        f[0x2044] = 5002.0
        f[0x101E] = self.kwh
        return f

    def answer(self, req: bytes, now: float | None = None) -> bytes | None:
        """Nhận khung 8 byte hợp lệ, trả khung phản hồi (hoặc None nếu không phải việc của mình)."""
        if len(req) != 8 or req[0] != self.addr or req[1] != 0x03:
            return None
        if crc16(req[:6]) != struct.unpack("<H", req[6:])[0]:
            return None
        self.requests += 1
        start, count = struct.unpack(">HH", req[2:6])
        if count == 0 or count > 60:
            return None
        mem: dict[int, int] = {0x0006: self.ct, 0x0007: 10}
        for reg, val in self.regs(self.clock() if now is None else now).items():
            mem[reg], mem[reg + 1] = float_regs(val)
        body = bytes([self.addr, 0x03, count * 2]) + struct.pack(f">{count}H", *[mem.get(start + i, 0) for i in range(count)])
        self.responses += 1
        return body + struct.pack("<H", crc16(body))


class Framer:
    """Cửa sổ trượt 8 byte: bỏ rác/echo, tự đồng bộ lại sau khoảng lặng."""

    def __init__(self, addr: int = 1):
        self.addr, self.buf, self.last = addr, bytearray(), 0.0

    def feed(self, data: bytes, now: float):
        out = []
        for b in data:
            if self.buf and now - self.last > 0.05:
                self.buf.clear()
            self.last = now
            self.buf.append(b)
            if len(self.buf) > 8:
                del self.buf[0]
            if len(self.buf) == 8 and self.buf[0] == self.addr and self.buf[1] == 0x03 \
                    and crc16(bytes(self.buf[:6])) == struct.unpack("<H", bytes(self.buf[6:]))[0]:
                out.append(bytes(self.buf))
                self.buf.clear()
        return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", help="cổng COM của module USB-RS485, ví dụ COM5")
    ap.add_argument("--baud", type=int, default=9600)
    ap.add_argument("--addr", type=int, default=1)
    ap.add_argument("--list", action="store_true", help="liệt kê cổng nối tiếp rồi thoát")
    a = ap.parse_args()
    try:
        import serial
        from serial.tools import list_ports
    except ImportError:
        print("Thiếu pyserial. Chạy:  pip install pyserial")
        return 2
    if a.list or not a.port:
        for p in list_ports.comports():
            print(f"{p.device}\t{p.description}")
        if not a.port:
            print("\nChạy lại với --port COMx")
        return 0
    meter, framer = Meter(a.addr), Framer(a.addr)
    with serial.Serial(a.port, a.baud, bytesize=8, parity="N", stopbits=1, timeout=0.02) as ser:
        print(f"Đồng hồ giả: {a.port} {a.baud} 8N1, địa chỉ {a.addr}, CT=80. Công suất 10..110 kW chu kỳ 120 s. Nhấn Ctrl+C để dừng.")
        last_print = 0.0
        try:
            while True:
                data = ser.read(64)
                now = time.monotonic()
                for req in framer.feed(data, now):
                    resp = meter.answer(req, now)
                    if resp:
                        ser.write(resp)
                        ser.flush()
                if now - last_print > 5:
                    last_print = now
                    print(f"P={meter.p:6.1f} kW  kWh={meter.kwh:9.2f}  nhận {meter.requests} yêu cầu, đã trả lời {meter.responses}")
        except KeyboardInterrupt:
            print("\nĐã dừng.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
