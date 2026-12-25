// Đồng hồ DTSU666 GIẢ (slave Modbus RTU) dùng cho thử nghiệm dây A/B. Lõi C++11 thuần, chạy được trên ESP32 và trên PC.
// Trả lời hàm 0x03 với cùng bảng thanh ghi, đơn vị và cách mã hoá số thực 32 bit như đồng hồ thật (xem firmware/.../dtsu_core.h).
// Công suất dao động hình sin 10..110 kW, chu kỳ 120 giây, nên vượt ngưỡng 100 kW khoảng 20 giây mỗi chu kỳ.
#pragma once
#include <math.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

namespace dtslave {

inline uint16_t crc16(const uint8_t* d, size_t n) {
  uint16_t crc = 0xFFFF;
  for (size_t i = 0; i < n; i++) {
    crc ^= d[i];
    for (int k = 0; k < 8; k++) crc = (crc & 1) ? (uint16_t)((crc >> 1) ^ 0xA001) : (uint16_t)(crc >> 1);
  }
  return crc;
}

inline void floatToRegs(float v, uint16_t* hi, uint16_t* lo) {
  uint32_t u;
  memcpy(&u, &v, 4);
  *hi = (uint16_t)(u >> 16);
  *lo = (uint16_t)(u & 0xFFFF);
}

class Meter {
 public:
  uint8_t addr = 1;
  uint16_t ct = 80;   // tỉ số CT 400/5
  double kwh = 1234.5;
  uint32_t requests = 0, responses = 0;

  // Công suất sơ cấp (kW) tại thời điểm tMs tính từ lúc bật
  static double powerKw(uint32_t tMs) {
    const double PI_ = 3.14159265358979323846;
    return 60.0 + 50.0 * sin(2.0 * PI_ * (tMs / 1000.0) / 120.0);
  }

  // Cộng dồn điện năng và dựng bảng thanh ghi cho thời điểm tMs
  void update(uint32_t tMs) {
    double t = tMs / 1000.0;
    p_ = powerKw(tMs);
    if (t > lastT_) kwh += p_ * (t - lastT_) / 3600.0;
    lastT_ = t;
  }

  uint16_t reg(uint16_t r) const {
    uint16_t hi, lo;
    const double u = 230.0, pf = 0.96;
    double ip = p_ * 1000.0 / (3 * u * pf);
    double v;
    uint16_t base;
    if (r == 0x0006) return ct;
    if (r == 0x0007) return 10;
    if (r >= 0x2006 && r <= 0x200B) {
      base = 0x2006;
      v = (u + (-0.8 + 0.8 * ((r - base) / 2))) * 10;
    } else if (r >= 0x200C && r <= 0x2011) {
      base = 0x200C;
      v = ip * (1.0 + 0.01 * (((r - base) / 2) - 1)) / ct * 1000;
    } else if (r >= 0x2012 && r <= 0x2013) {
      base = 0x2012;
      v = p_ * 1000.0 / ct * 10;
    } else if (r >= 0x2014 && r <= 0x2019) {
      base = 0x2014;
      v = p_ * 1000.0 / 3 / ct * 10;
    } else if (r >= 0x202A && r <= 0x202B) {
      base = 0x202A;
      v = pf * 1000;
    } else if (r >= 0x2044 && r <= 0x2045) {
      base = 0x2044;
      v = 5002;
    } else if (r >= 0x101E && r <= 0x101F) {
      base = 0x101E;
      v = kwh;
    } else {
      return 0;
    }
    floatToRegs((float)v, &hi, &lo);
    return ((r - base) & 1) ? lo : hi;
  }

  // Xử lý một khung yêu cầu 8 byte đã hợp lệ. Trả số byte phản hồi (0 = không trả lời).
  size_t answer(const uint8_t* req, uint32_t tMs, uint8_t* out, size_t cap) {
    if (req[0] != addr || req[1] != 0x03) return 0;
    requests++;
    uint16_t start = (uint16_t)((req[2] << 8) | req[3]), count = (uint16_t)((req[4] << 8) | req[5]);
    if (count == 0 || count > 60 || cap < 5u + 2u * count) return 0;
    update(tMs);
    out[0] = addr;
    out[1] = 0x03;
    out[2] = (uint8_t)(count * 2);
    for (uint16_t i = 0; i < count; i++) {
      uint16_t v = reg((uint16_t)(start + i));
      out[3 + 2 * i] = (uint8_t)(v >> 8);
      out[4 + 2 * i] = (uint8_t)(v & 0xFF);
    }
    size_t n = 3 + 2u * count;
    uint16_t c = crc16(out, n);
    out[n] = (uint8_t)(c & 0xFF);
    out[n + 1] = (uint8_t)(c >> 8);
    responses++;
    return n + 2;
  }

 private:
  double p_ = 0, lastT_ = 0;
};

// Ghép byte thành khung yêu cầu 8 byte: cửa sổ trượt, bỏ qua rác/echo, tự đồng bộ lại sau khoảng lặng.
class Framer {
 public:
  explicit Framer(uint8_t addr = 1) : addr_(addr) {}
  void setAddr(uint8_t a) { addr_ = a; }
  // Trả true khi vừa nhận đủ một khung hợp lệ, dữ liệu ở frame()
  bool feed(uint8_t b, uint32_t nowMs) {
    if (n_ && (uint32_t)(nowMs - last_) > 50) n_ = 0;  // khoảng lặng dài: bắt đầu khung mới
    last_ = nowMs;
    if (n_ == 8) {
      memmove(buf_, buf_ + 1, 7);
      n_ = 7;
    }
    buf_[n_++] = b;
    if (n_ == 8 && buf_[0] == addr_ && buf_[1] == 0x03) {
      uint16_t c = crc16(buf_, 6);
      if (buf_[6] == (c & 0xFF) && buf_[7] == (c >> 8)) {
        n_ = 0;
        return true;
      }
    }
    return false;
  }
  const uint8_t* frame() const { return buf_; }
  // frame() bị ghi đè khi n_ = 0? Không: buf_ giữ nguyên đến byte kế tiếp.

 private:
  uint8_t addr_;
  uint8_t buf_[8];
  uint8_t n_ = 0;
  uint32_t last_ = 0;
};

}  // namespace dtslave
