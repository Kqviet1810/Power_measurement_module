"""Đọc đồng hồ CHINT DTSU666 qua Modbus RTU (RS485).

Bảng thanh ghi lấy từ tài liệu hãng (ZTY0.464.1416), hàm 0x03, số thực 32 bit
big-endian (word cao trước). Địa chỉ ở đây là địa chỉ trên dây (tính từ 0).

    0x2006 Ua  0x2008 Ub  0x200A Uc      đơn vị 0.1 V
    0x200C Ia  0x200E Ib  0x2010 Ic      đơn vị 0.001 A
    0x2012 Pt  0x2014 Pa  0x2016 Pb  0x2018 Pc   đơn vị 0.1 W
    0x202A PFt                           đơn vị 0.001
    0x2044 Freq                          đơn vị 0.01 Hz
    0x101E ImpEp  tổng điện năng chiều thuận, kWh
    0x0006 IrAt   tỉ số CT (số nguyên)   0x0007 UrAt tỉ số PT x 0.1

Theo tài liệu, dữ liệu U, I, P đọc qua truyền thông là giá trị phía thứ cấp,
phải nhân tỉ số CT (và PT) mới ra giá trị sơ cấp. Có thể tắt bằng
``scale_secondary=False`` nếu thực tế đồng hồ trả về sẵn giá trị sơ cấp.
"""
from __future__ import annotations

import math
import random
import struct
import threading
import time
from dataclasses import dataclass, field
from typing import Optional, Protocol

SQRT3 = math.sqrt(3.0)

REG_CT = 0x0006
REG_V_BLOCK = 0x2006
REG_PF = 0x202A
REG_FREQ = 0x2044
REG_ENERGY = 0x101E


class ModbusError(Exception):
    """Lỗi giao tiếp Modbus."""


class ModbusTimeout(ModbusError):
    """Thiết bị không trả lời."""


def crc16(data: bytes) -> int:
    crc = 0xFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


def build_read_request(addr: int, start: int, count: int) -> bytes:
    body = struct.pack(">BBHH", addr, 0x03, start, count)
    return body + struct.pack("<H", crc16(body))


def parse_read_response(frame: bytes, addr: int, count: int) -> list[int]:
    if len(frame) < 5:
        raise ModbusTimeout("Không nhận được phản hồi từ đồng hồ")
    if crc16(frame[:-2]) != struct.unpack("<H", frame[-2:])[0]:
        raise ModbusError("Sai CRC (kiểm tra dây A/B, tốc độ baud, parity)")
    if frame[0] != addr:
        raise ModbusError(f"Phản hồi từ địa chỉ {frame[0]}, đang chờ địa chỉ {addr}")
    if frame[1] & 0x80:
        raise ModbusError(f"Đồng hồ báo lỗi Modbus mã {frame[2]}")
    if frame[1] != 0x03 or frame[2] != count * 2 or len(frame) != 5 + count * 2:
        raise ModbusError("Phản hồi Modbus không đúng định dạng")
    return list(struct.unpack(f">{count}H", frame[3:-2]))


def regs_to_float(hi: int, lo: int, swap_words: bool = False) -> float:
    if swap_words:
        hi, lo = lo, hi
    return struct.unpack(">f", struct.pack(">HH", hi, lo))[0]


def float_to_regs(value: float) -> list[int]:
    return list(struct.unpack(">HH", struct.pack(">f", value)))


class Transport(Protocol):
    def read_registers(self, addr: int, start: int, count: int) -> list[int]: ...
    def close(self) -> None: ...


class SerialTransport:
    """Modbus RTU qua cổng COM (USB-RS485)."""

    def __init__(self, port: str, baud: int = 9600, parity: str = "N",
                 stopbits: int = 1, timeout: float = 1.0):
        import serial  # nạp trễ để test không cần pyserial

        self._serial_mod = serial
        par = {"N": serial.PARITY_NONE, "E": serial.PARITY_EVEN, "O": serial.PARITY_ODD}[parity]
        self.timeout = timeout
        self._lock = threading.Lock()
        self.ser = serial.Serial(port=port, baudrate=baud, bytesize=8, parity=par,
                                 stopbits=stopbits, timeout=0.05, write_timeout=1.0)

    def _read_exact(self, n: int, deadline: float) -> bytes:
        buf = b""
        while len(buf) < n and time.monotonic() < deadline:
            chunk = self.ser.read(n - len(buf))
            if chunk:
                buf += chunk
        return buf

    def read_registers(self, addr: int, start: int, count: int) -> list[int]:
        req = build_read_request(addr, start, count)
        with self._lock:
            self.ser.reset_input_buffer()
            self.ser.write(req)
            self.ser.flush()
            deadline = time.monotonic() + self.timeout
            head = self._read_exact(5, deadline)
            if len(head) < 5:
                raise ModbusTimeout("Không nhận được phản hồi từ đồng hồ")
            if head == req[:5]:
                # Một số module USB-RS485 (tự đảo chiều) nghe lại chính khung vừa gửi:
                # bỏ phần echo rồi mới đọc phản hồi thật.
                echo_rest = self._read_exact(len(req) - 5, deadline)
                if len(echo_rest) < len(req) - 5:
                    raise ModbusTimeout("Không nhận được phản hồi từ đồng hồ")
                head = self._read_exact(5, deadline)
                if len(head) < 5:
                    raise ModbusTimeout("Không nhận được phản hồi từ đồng hồ")
            if head[1] & 0x80:
                frame = head
            else:
                frame = head + self._read_exact(count * 2, deadline)
                if len(frame) < 5 + count * 2:
                    raise ModbusTimeout("Phản hồi từ đồng hồ bị cắt ngắn")
        return parse_read_response(frame, addr, count)

    def close(self) -> None:
        try:
            self.ser.close()
        except Exception:
            pass


@dataclass
class Snapshot:
    t: float            # thời điểm đọc (epoch, giây)
    ua: float
    ub: float
    uc: float
    ia: float
    ib: float
    ic: float
    p_kw: float
    pf: float
    hz: float
    kwh: float
    ct_ratio: float = 1.0


class DtsuClient:
    def __init__(self, transport: Transport, addr: int = 1, scale_secondary: bool = True,
                 swap_words: bool = False, retries: int = 2, scale_energy: bool = False):
        self.transport = transport
        self.addr = addr
        self.scale_secondary = scale_secondary
        self.scale_energy = scale_energy      # nhân kWh với tỉ số CT (nếu đồng hồ trả kWh thứ cấp)
        self.swap_words = swap_words
        self.retries = retries
        self.ct_ratio: float = 1.0
        self.pt_ratio: float = 1.0

    def _read(self, start: int, count: int) -> list[int]:
        last: Exception = ModbusError("lỗi không rõ")
        for _ in range(self.retries + 1):
            try:
                return self.transport.read_registers(self.addr, start, count)
            except ModbusError as e:
                last = e
                time.sleep(0.05)
        raise last

    def _floats(self, regs: list[int]) -> list[float]:
        return [regs_to_float(regs[i], regs[i + 1], self.swap_words) for i in range(0, len(regs), 2)]

    def read_ratios(self) -> tuple[float, float]:
        """Đọc tỉ số CT, PT đang cài trong đồng hồ."""
        ct, pt = self._read(REG_CT, 2)
        if not 1 <= ct <= 9999:
            raise ModbusError(f"Tỉ số CT đọc được không hợp lệ: {ct}")
        self.ct_ratio = float(ct)
        self.pt_ratio = pt * 0.1 if pt else 1.0
        return self.ct_ratio, self.pt_ratio

    def detect_word_order(self) -> bool:
        """Đọc Ua, Ub, Uc theo hai thứ tự word, chọn thứ tự cho nhiều giá trị hợp lý hơn.

        Giá trị hợp lý là số hữu hạn từ 1 đến 50000 (đơn vị 0.1 V). Word đảo thường cho
        số rất nhỏ (~1e-41) hoặc NaN nên không được tính là hợp lý; hòa thì giữ thứ tự chuẩn."""
        regs = self._read(REG_V_BLOCK, 6)

        def score(swap: bool) -> int:
            vals = [regs_to_float(regs[i], regs[i + 1], swap) for i in range(0, len(regs) - 1, 2)]
            return sum(1 for v in vals if math.isfinite(v) and 1.0 <= v < 50000)

        self.swap_words = score(True) > score(False)
        return self.swap_words

    def read(self) -> Snapshot:
        v = self._floats(self._read(REG_V_BLOCK, 20))   # Ua..Pc
        pf = self._floats(self._read(REG_PF, 2))[0]
        hz = self._floats(self._read(REG_FREQ, 2))[0]
        kwh = self._floats(self._read(REG_ENERGY, 2))[0]
        ua, ub, uc, ia, ib, ic, pt = v[0:7]
        ct = self.ct_ratio if self.scale_secondary else 1.0
        pt_r = self.pt_ratio if self.scale_secondary else 1.0
        snap = Snapshot(
            t=time.time(),
            ua=ua * 0.1 * pt_r, ub=ub * 0.1 * pt_r, uc=uc * 0.1 * pt_r,
            ia=ia * 0.001 * ct, ib=ib * 0.001 * ct, ic=ic * 0.001 * ct,
            p_kw=pt * 0.1 * ct * pt_r / 1000.0,
            pf=pf * 0.001, hz=hz * 0.01,
            kwh=kwh * (self.ct_ratio * self.pt_ratio if self.scale_energy else 1.0),
            ct_ratio=self.ct_ratio,
        )
        for name in ("ua", "ub", "uc", "ia", "ib", "ic", "p_kw", "pf", "hz", "kwh"):
            if not math.isfinite(getattr(snap, name)):
                raise ModbusError("Dữ liệu đọc được không hợp lệ (NaN)")
        return snap

    def close(self) -> None:
        self.transport.close()


class SimTransport:
    """Đồng hồ giả lập để chạy thử khi chưa có phần cứng (chế độ Demo).

    Mô hình: lò tăng tải trong ~90 s rồi giữ khoảng 110-120 kW, thỉnh thoảng
    sụt xuống. Dữ liệu trả về ở dạng thứ cấp giống đồng hồ thật (CT 400/5 = 80).
    """

    def __init__(self, ct_ratio: int = 80, clock=time.time, seed: Optional[int] = None):
        self.ct = ct_ratio
        self.clock = clock
        self.t0 = clock()
        self.last = self.t0
        self.kwh = 1234.5
        self.rng = random.Random(seed)

    def _power_kw(self, el: float) -> float:
        ramp = min(1.0, el / 90.0)
        base = 5.0 + 110.0 * ramp
        cycle = 25.0 * max(0.0, math.sin(el / 240.0)) ** 6   # những lần sụt tải
        return max(0.5, base - cycle + self.rng.uniform(-1.5, 1.5))

    def read_registers(self, addr: int, start: int, count: int) -> list[int]:
        now = self.clock()
        p_kw = self._power_kw(now - self.t0)
        self.kwh += p_kw * (now - self.last) / 3600.0
        self.last = now
        pf = 0.96
        u = 230.0
        imb = (1.00, 0.99, 1.01)
        i_prim = [p_kw * 1000 / (3 * u * pf) * k for k in imb]
        mem: dict[int, int] = {0x0006: self.ct, 0x0007: 10}

        def put(reg: int, value: float) -> None:
            hi, lo = float_to_regs(value)
            mem[reg], mem[reg + 1] = hi, lo

        for k, reg in enumerate((0x2006, 0x2008, 0x200A)):
            put(reg, (u + (-0.8, 0.0, 0.9)[k]) * 10)
        for k, reg in enumerate((0x200C, 0x200E, 0x2010)):
            put(reg, i_prim[k] / self.ct * 1000)
        put(0x2012, p_kw * 1000 / self.ct * 10)
        for k, reg in enumerate((0x2014, 0x2016, 0x2018)):
            put(reg, p_kw * 1000 / 3 * imb[k] / self.ct * 10)
        put(REG_PF, pf * 1000)
        put(REG_FREQ, (50.0 + self.rng.uniform(-0.03, 0.03)) * 100)
        put(REG_ENERGY, self.kwh)
        return [mem.get(start + i, 0) for i in range(count)]

    def close(self) -> None:
        pass
