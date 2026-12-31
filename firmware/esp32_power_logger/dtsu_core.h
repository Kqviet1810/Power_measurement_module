// dtsu_core.h - Lõi đọc CHINT DTSU666 qua Modbus RTU, thuần C++11, KHÔNG phụ thuộc Arduino.
// Nhờ vậy cùng một đoạn mã chạy được trên ESP32 và chạy kiểm thử trên PC (xem ../test).
//
// Bảng thanh ghi giống app PC (app/dtsu666.py), hàm 0x03, số thực 32 bit big-endian:
//   0x2006 Ua 0x2008 Ub 0x200A Uc       (0,1 V)
//   0x200C Ia 0x200E Ib 0x2010 Ic       (0,001 A)
//   0x2012 Pt 0x2014 Pa 0x2016 Pb 0x2018 Pc   (0,1 W)
//   0x202A PFt (0,001)   0x2044 Freq (0,01 Hz)   0x101E ImpEp (kWh)   0x0006 tỉ số CT
#pragma once
#include <math.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

namespace dtsu {

static const uint16_t REG_CT = 0x0006;
static const uint16_t REG_V_BLOCK = 0x2006;
static const uint16_t REG_PF = 0x202A;
static const uint16_t REG_FREQ = 0x2044;
static const uint16_t REG_ENERGY = 0x101E;
static const double MIN_VALID_EPOCH = 1767225600.0;  // 2026-01-01 00:00:00 UTC, mốc để biết đã có giờ thật

enum Status {
  ST_OK = 0,
  ST_TIMEOUT,     // không có phản hồi
  ST_BAD_CRC,     // sai CRC
  ST_BAD_ADDR,    // phản hồi từ địa chỉ khác
  ST_EXCEPTION,   // đồng hồ báo lỗi Modbus
  ST_BAD_FORMAT,  // khung sai định dạng
  ST_BAD_VALUE    // giá trị NaN/vô cực hoặc tỉ số CT vô lý
};

inline const char* statusText(Status s) {
  switch (s) {
    case ST_OK: return "OK";
    case ST_TIMEOUT: return "Không có phản hồi từ đồng hồ";
    case ST_BAD_CRC: return "Sai CRC (kiểm tra dây A/B, baud, parity)";
    case ST_BAD_ADDR: return "Phản hồi từ địa chỉ khác";
    case ST_EXCEPTION: return "Đồng hồ báo lỗi Modbus";
    case ST_BAD_FORMAT: return "Phản hồi Modbus sai định dạng";
    case ST_BAD_VALUE: return "Dữ liệu đọc được không hợp lệ";
  }
  return "?";
}

inline uint16_t crc16(const uint8_t* d, size_t n) {
  uint16_t crc = 0xFFFF;
  for (size_t i = 0; i < n; i++) {
    crc ^= d[i];
    for (int k = 0; k < 8; k++) crc = (crc & 1) ? (uint16_t)((crc >> 1) ^ 0xA001) : (uint16_t)(crc >> 1);
  }
  return crc;
}

// Khung yêu cầu đọc: addr, 0x03, start(2), count(2), CRC(2, byte thấp trước). Trả về 8.
inline size_t buildReadRequest(uint8_t* out, uint8_t addr, uint16_t start, uint16_t count) {
  out[0] = addr;
  out[1] = 0x03;
  out[2] = (uint8_t)(start >> 8);
  out[3] = (uint8_t)(start & 0xFF);
  out[4] = (uint8_t)(count >> 8);
  out[5] = (uint8_t)(count & 0xFF);
  uint16_t c = crc16(out, 6);
  out[6] = (uint8_t)(c & 0xFF);
  out[7] = (uint8_t)(c >> 8);
  return 8;
}

// Độ dài khung đáp mong đợi khi đã biết ít nhất 2 byte đầu; 0 nếu chưa biết.
inline size_t expectedFrameLen(const uint8_t* buf, size_t have, uint16_t count) {
  if (have < 2) return 0;
  if (buf[1] & 0x80) return 5;  // khung ngoại lệ: addr, func|0x80, mã, CRC2
  return 5 + 2 * (size_t)count;
}

inline Status parseReadResponse(const uint8_t* f, size_t len, uint8_t addr, uint16_t count, uint16_t* regs,
                                uint8_t* excCode) {
  if (len < 5) return ST_TIMEOUT;
  uint16_t crc = crc16(f, len - 2);
  uint16_t got = (uint16_t)(f[len - 2] | (f[len - 1] << 8));
  if (crc != got) return ST_BAD_CRC;
  if (f[0] != addr) return ST_BAD_ADDR;
  if (f[1] & 0x80) {
    if (excCode) *excCode = f[2];
    return ST_EXCEPTION;
  }
  if (f[1] != 0x03 || f[2] != (uint8_t)(count * 2) || len != (size_t)(5 + 2 * count)) return ST_BAD_FORMAT;
  for (uint16_t i = 0; i < count; i++) regs[i] = (uint16_t)((f[3 + 2 * i] << 8) | f[4 + 2 * i]);
  return ST_OK;
}

inline float regsToFloat(uint16_t hi, uint16_t lo, bool swapWords) {
  if (swapWords) {
    uint16_t t = hi;
    hi = lo;
    lo = t;
  }
  uint32_t u = ((uint32_t)hi << 16) | lo;
  float f;
  memcpy(&f, &u, sizeof f);
  return f;
}

inline void floatToRegs(float v, uint16_t* hi, uint16_t* lo) {
  uint32_t u;
  memcpy(&u, &v, sizeof u);
  *hi = (uint16_t)(u >> 16);
  *lo = (uint16_t)(u & 0xFFFF);
}

// ---------------------------------------------------------------- đường truyền byte
struct ByteLink {
  virtual ~ByteLink() {}
  virtual void flushRx() = 0;
  virtual void write(const uint8_t* d, size_t n) = 0;
  virtual int readByte(uint32_t timeoutMs) = 0;  // -1 nếu hết giờ
  virtual void delayMs(uint32_t ms) = 0;
  virtual void reset() {}  // khởi tạo lại cổng khi lỗi kéo dài
};

struct Snapshot {
  float ua, ub, uc, ia, ib, ic, p_kw, pf, hz, kwh, ct_ratio;
  Snapshot() : ua(0), ub(0), uc(0), ia(0), ib(0), ic(0), p_kw(0), pf(0), hz(0), kwh(0), ct_ratio(1) {}
};

struct Options {
  uint8_t addr;
  bool scaleSecondary;  // nhân dòng, công suất với tỉ số CT (dữ liệu truyền thông là phía thứ cấp)
  bool scaleEnergy;     // nhân kWh với CT*PT (nếu đồng hồ trả kWh thứ cấp)
  bool swapWords;
  bool autoWordOrder;   // tự dò thứ tự word khi đọc tỉ số
  uint8_t retries;
  uint32_t firstByteTimeoutMs;
  uint32_t interByteTimeoutMs;
  Options()
      : addr(1), scaleSecondary(true), scaleEnergy(false), swapWords(false), autoWordOrder(true), retries(2),
        firstByteTimeoutMs(300), interByteTimeoutMs(30) {}
};

class Client {
 public:
  Client(ByteLink& link, const Options& o) : link_(link), o_(o), ct_(1.0f), pt_(1.0f), exc_(0) {}

  const Options& options() const { return o_; }
  float ctRatio() const { return ct_; }
  float ptRatio() const { return pt_; }
  uint8_t lastException() const { return exc_; }

  Status readRegisters(uint16_t start, uint16_t count, uint16_t* regs) {
    if (count == 0 || count > MAX_REGS) return ST_BAD_FORMAT;
    Status st = ST_TIMEOUT;
    for (uint8_t a = 0; a <= o_.retries; a++) {
      st = readOnce(start, count, regs);
      if (st == ST_OK) return st;
      link_.delayMs(50);
    }
    return st;
  }

  Status readRatios() {
    uint16_t r[2];
    Status st = readRegisters(REG_CT, 2, r);
    if (st != ST_OK) return st;
    if (r[0] < 1 || r[0] > 9999) return ST_BAD_VALUE;
    ct_ = (float)r[0];
    pt_ = r[1] ? (float)r[1] * 0.1f : 1.0f;
    if (o_.autoWordOrder) return detectWordOrder();
    return ST_OK;
  }

  // Đọc Ua, Ub, Uc theo hai thứ tự word, chọn thứ tự cho nhiều giá trị hợp lý hơn; hòa thì giữ thứ tự chuẩn.
  Status detectWordOrder() {
    uint16_t r[6];
    Status st = readRegisters(REG_V_BLOCK, 6, r);
    if (st != ST_OK) return st;
    int normal = 0, swapped = 0;
    for (int i = 0; i < 6; i += 2) {
      normal += plausibleVoltage(regsToFloat(r[i], r[i + 1], false)) ? 1 : 0;
      swapped += plausibleVoltage(regsToFloat(r[i], r[i + 1], true)) ? 1 : 0;
    }
    o_.swapWords = swapped > normal;
    return ST_OK;
  }

  Status readSnapshot(Snapshot& s) {
    uint16_t r[20];
    Status st = readRegisters(REG_V_BLOCK, 20, r);
    if (st != ST_OK) return st;
    float v[10];
    for (int i = 0; i < 10; i++) v[i] = regsToFloat(r[2 * i], r[2 * i + 1], o_.swapWords);
    float pf, hz, kwh;
    uint16_t r2[2];
    if ((st = readRegisters(REG_PF, 2, r2)) != ST_OK) return st;
    pf = regsToFloat(r2[0], r2[1], o_.swapWords);
    if ((st = readRegisters(REG_FREQ, 2, r2)) != ST_OK) return st;
    hz = regsToFloat(r2[0], r2[1], o_.swapWords);
    if ((st = readRegisters(REG_ENERGY, 2, r2)) != ST_OK) return st;
    kwh = regsToFloat(r2[0], r2[1], o_.swapWords);

    float ct = o_.scaleSecondary ? ct_ : 1.0f;
    float pt = o_.scaleSecondary ? pt_ : 1.0f;
    s.ua = v[0] * 0.1f * pt;
    s.ub = v[1] * 0.1f * pt;
    s.uc = v[2] * 0.1f * pt;
    s.ia = v[3] * 0.001f * ct;
    s.ib = v[4] * 0.001f * ct;
    s.ic = v[5] * 0.001f * ct;
    s.p_kw = v[6] * 0.1f * ct * pt / 1000.0f;
    s.pf = pf * 0.001f;
    s.hz = hz * 0.01f;
    s.kwh = kwh * (o_.scaleEnergy ? ct_ * pt_ : 1.0f);
    s.ct_ratio = ct_;
    const float all[10] = {s.ua, s.ub, s.uc, s.ia, s.ib, s.ic, s.p_kw, s.pf, s.hz, s.kwh};
    for (int i = 0; i < 10; i++)
      if (!isfinite(all[i])) return ST_BAD_VALUE;
    return ST_OK;
  }

  uint32_t okReads() const { return ok_; }
  uint32_t failedReads() const { return fail_; }

 private:
  static const uint16_t MAX_REGS = 60;

  // Điện áp ở đơn vị 0,1 V: lưới 230 V cho khoảng 2300. Chặn ngưỡng dưới để thứ tự word sai (cho ra số rất nhỏ như 2,0) không bị coi là hợp lý.
  static bool plausibleVoltage(float v) { return isfinite(v) && v >= 100.0f && v <= 30000.0f; }

  Status readOnce(uint16_t start, uint16_t count, uint16_t* regs) {
    uint8_t req[8];
    size_t n = buildReadRequest(req, o_.addr, start, count);
    link_.flushRx();
    link_.write(req, n);
    uint8_t buf[5 + 2 * MAX_REGS];
    size_t have = 0;
    for (;;) {
      int b = link_.readByte(have == 0 ? o_.firstByteTimeoutMs : o_.interByteTimeoutMs);
      if (b < 0) break;
      buf[have++] = (uint8_t)b;
      // Một số module RS485 tự đảo chiều trả lại (echo) đúng khung yêu cầu: bỏ nó đi.
      if (have == 8 && memcmp(buf, req, 8) == 0) {
        have = 0;
        continue;
      }
      size_t want = expectedFrameLen(buf, have, count);
      if (want && have >= want) break;
      if (have >= sizeof buf) break;
    }
    Status st = parseReadResponse(buf, have, o_.addr, count, regs, &exc_);
    if (st == ST_OK) ok_++;
    else fail_++;
    return st;
  }

  ByteLink& link_;
  Options o_;
  float ct_, pt_;
  uint8_t exc_;
  uint32_t ok_ = 0, fail_ = 0;
};

// ---------------------------------------------------------------- thống kê, demand 15 phút
// Cùng cách tính với StatsAccumulator trong app/session.py để số liệu hai nơi khớp nhau.
class StatsAccumulator {
 public:
  StatsAccumulator() { configure(5.0, 15.0, 0.0); }

  void configure(double intervalS, double demandMin, double thresholdKw) {
    if (intervalS < 1.0) intervalS = 1.0;
    interval_ = intervalS;
    gapMax_ = 3.0 * intervalS > 10.0 ? 3.0 * intervalS : 10.0;
    window_ = demandMin * 60.0;
    thr_ = thresholdKw;
    reset();
  }

  void reset() {
    n_ = 0;
    haveLast_ = false;
    peakKw_ = 0;
    kwhInt_ = 0;
    covered_ = 0;
    above_ = 0;
    gaps_ = 0;
    peakDemand_ = 0;
    havePeakDemand_ = false;
    demandReady_ = false;
    demand_ = 0;
    head_ = cnt_ = 0;
    sum_ = 0;
  }

  void add(double t, double pKw) {
    if (haveLast_) {
      double dt = t - lastT_;
      if (dt <= 0) return;
      if (dt <= gapMax_) {
        kwhInt_ += (lastP_ + pKw) / 2.0 * dt / 3600.0;
        covered_ += dt;
        if (demandReady_ && thr_ > 0 && demand_ > thr_) above_ += dt;
      } else {
        gaps_++;
        head_ = cnt_ = 0;
        sum_ = 0;
      }
    }
    haveLast_ = true;
    lastT_ = t;
    lastP_ = pKw;
    n_++;
    if (pKw >= peakKw_) {
      peakKw_ = pKw;
      peakKwT_ = t;
    }
    if (cnt_ == CAP) {  // đầy: bỏ mẫu cũ nhất (chỉ xảy ra nếu chu kỳ < 0,9 s)
      sum_ -= p_[head_];
      head_ = (head_ + 1) % CAP;
      cnt_--;
    }
    size_t idx = (head_ + cnt_) % CAP;
    t_[idx] = t;
    p_[idx] = (float)pKw;
    cnt_++;
    sum_ += (float)pKw;
    while (cnt_ > 0 && t - t_[head_] > window_) {
      sum_ -= p_[head_];
      head_ = (head_ + 1) % CAP;
      cnt_--;
    }
    if (cnt_ > 0 && t - t_[head_] >= window_ * 0.95) {
      demand_ = sum_ / (double)cnt_;
      demandReady_ = true;
      if (!havePeakDemand_ || demand_ > peakDemand_) {
        peakDemand_ = demand_;
        havePeakDemand_ = true;
      }
    } else {
      demandReady_ = false;
    }
  }

  uint32_t samples() const { return n_; }
  double peakKw() const { return peakKw_; }
  double kwhIntegral() const { return kwhInt_; }
  double coveredS() const { return covered_; }
  double aboveS() const { return above_; }
  uint32_t gaps() const { return gaps_; }
  bool demandReady() const { return demandReady_; }
  double demandNow() const { return demand_; }
  bool havePeakDemand() const { return havePeakDemand_; }
  double peakDemand() const { return peakDemand_; }
  double threshold() const { return thr_; }

 private:
  static const size_t CAP = 1024;
  double interval_, gapMax_, window_, thr_;
  uint32_t n_, gaps_;
  bool haveLast_, demandReady_, havePeakDemand_;
  double lastT_ = 0, lastP_ = 0, peakKw_ = 0, peakKwT_ = 0, kwhInt_ = 0, covered_ = 0, above_ = 0;
  double demand_ = 0, peakDemand_ = 0, sum_ = 0;
  double t_[CAP];
  float p_[CAP];
  size_t head_ = 0, cnt_ = 0;
};

// ---------------------------------------------------------------- thời gian, tên file, CSV
struct DateTime {
  int year, mon, day, hour, min, sec;
};

// Đổi epoch (UTC) sang giờ địa phương theo độ lệch múi giờ (giây). Không dùng time.h.
inline void epochToDateTime(double epoch, int32_t tzOffsetS, DateTime& d) {
  int64_t secs = (int64_t)floor(epoch) + tzOffsetS;
  int64_t days = secs / 86400;
  int64_t rem = secs % 86400;
  if (rem < 0) {
    rem += 86400;
    days--;
  }
  d.hour = (int)(rem / 3600);
  d.min = (int)((rem % 3600) / 60);
  d.sec = (int)(rem % 60);
  days += 719468;
  int64_t era = (days >= 0 ? days : days - 146096) / 146097;
  int64_t doe = days - era * 146097;
  int64_t yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
  int64_t y = yoe + era * 400;
  int64_t doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
  int64_t mp = (5 * doy + 2) / 153;
  int64_t dd = doy - (153 * mp + 2) / 5 + 1;
  int64_t m = mp < 10 ? mp + 3 : mp - 9;
  if (m <= 2) y++;
  d.year = (int)y;
  d.mon = (int)m;
  d.day = (int)dd;
}

inline int formatDateTime(char* buf, size_t n, const DateTime& d) {
  return snprintf(buf, n, "%04d-%02d-%02d %02d:%02d:%02d", d.year, d.mon, d.day, d.hour, d.min, d.sec);
}

// "/du_lieu_YYYY-MM-DD.csv" (mỗi ngày một file)
inline int fileNameForDate(char* buf, size_t n, const DateTime& d) {
  return snprintf(buf, n, "/du_lieu_%04d-%02d-%02d.csv", d.year, d.mon, d.day);
}

// Chỉ cho tải đúng hai kiểu tên file, chặn mọi đường dẫn lạ.
inline bool isSafeDownloadName(const char* n) {
  if (!n) return false;
  if (strcmp(n, "loi.log") == 0) return true;
  if (strlen(n) != 22 || strncmp(n, "du_lieu_", 8) != 0 || strcmp(n + 18, ".csv") != 0) return false;
  for (int i = 8; i < 18; i++) {
    if (i == 12 || i == 15) {
      if (n[i] != '-') return false;
    } else if (n[i] < '0' || n[i] > '9') {
      return false;
    }
  }
  return true;
}

inline const char* csvBom() { return "\xEF\xBB\xBF"; }

// Tiêu đề trùng 12 cột đầu của app PC (HEADER trong app/session.py), thêm 2 cột cuối.
inline int formatCsvHeader(char* buf, size_t n, char delim) {
  static const char* cols[] = {"Thời gian", "P (kW)", "Điện năng (kWh)", "Ia (A)", "Ib (A)", "Ic (A)", "Ua (V)",
                               "Ub (V)", "Uc (V)", "PF", "Tần số (Hz)", "Nhãn", "P TB 15 phút (kW)", "Vượt ngưỡng"};
  size_t pos = 0;
  for (size_t i = 0; i < sizeof cols / sizeof cols[0]; i++) {
    int w = snprintf(buf + pos, pos < n ? n - pos : 0, "%s%c", cols[i], i + 1 < sizeof cols / sizeof cols[0] ? delim : '\r');
    if (w < 0) return -1;
    pos += (size_t)w;
  }
  if (pos + 2 > n) return -1;
  buf[pos++] = '\n';
  buf[pos] = 0;
  return (int)pos;
}

// Bỏ ký tự phá cấu trúc CSV; cắt không làm gãy ký tự UTF-8.
inline void sanitizeLabel(char* dst, size_t n, const char* src) {
  if (n == 0) return;
  size_t o = 0;
  bool truncated = false;
  for (; src && *src; src++) {
    unsigned char c = (unsigned char)*src;
    if (c == ',' || c == ';' || c == '"' || c < 0x20) c = ' ';
    if (c == ' ' && (o == 0 || dst[o - 1] == ' ')) continue;
    if (o + 1 >= n) {
      truncated = true;
      break;
    }
    dst[o++] = (char)c;
  }
  if (truncated && (((unsigned char)*src) & 0xC0) == 0x80) {  // đang cắt giữa một ký tự nhiều byte
    while (o > 0 && (((unsigned char)dst[o - 1]) & 0xC0) == 0x80) o--;
    if (o > 0 && (((unsigned char)dst[o - 1]) & 0xC0) == 0xC0) o--;
  }
  while (o > 0 && dst[o - 1] == ' ') o--;
  dst[o] = 0;
}

inline void fmtNum(char* out, size_t n, double v, int digits, char decimal) {
  snprintf(out, n, "%.*f", digits, v);
  if (decimal != '.')
    for (char* p = out; *p; p++)
      if (*p == '.') *p = decimal;
}

// Một dòng dữ liệu (kết thúc \r\n). demandReady=false thì để trống cột P TB 15 phút.
inline int formatCsvRow(char* buf, size_t n, const DateTime& dt, const Snapshot& s, const char* label,
                        bool demandReady, double demand, bool over, char delim, char decimal) {
  char ts[24], f[10][20], dm[20];
  formatDateTime(ts, sizeof ts, dt);
  fmtNum(f[0], sizeof f[0], s.p_kw, 3, decimal);
  fmtNum(f[1], sizeof f[1], s.kwh, 2, decimal);
  fmtNum(f[2], sizeof f[2], s.ia, 2, decimal);
  fmtNum(f[3], sizeof f[3], s.ib, 2, decimal);
  fmtNum(f[4], sizeof f[4], s.ic, 2, decimal);
  fmtNum(f[5], sizeof f[5], s.ua, 1, decimal);
  fmtNum(f[6], sizeof f[6], s.ub, 1, decimal);
  fmtNum(f[7], sizeof f[7], s.uc, 1, decimal);
  fmtNum(f[8], sizeof f[8], s.pf, 3, decimal);
  fmtNum(f[9], sizeof f[9], s.hz, 2, decimal);
  if (demandReady) fmtNum(dm, sizeof dm, demand, 3, decimal);
  else dm[0] = 0;
  char lab[48];
  sanitizeLabel(lab, sizeof lab, label);
  return snprintf(buf, n, "%s%c%s%c%s%c%s%c%s%c%s%c%s%c%s%c%s%c%s%c%s%c%s%c%s%c%d\r\n", ts, delim, f[0], delim, f[1],
                  delim, f[2], delim, f[3], delim, f[4], delim, f[5], delim, f[6], delim, f[7], delim, f[8], delim,
                  f[9], delim, lab, delim, dm, delim, over ? 1 : 0);
}

// ---------------------------------------------------------------- hàng đợi ghi (chờ có giờ hoặc thẻ SD lỗi)
struct PendingRow {
  uint32_t ms;  // millis() lúc đo, để suy ra giờ thật sau khi đồng bộ
  Snapshot snap;
  char label[40];
  float demand;
  bool demandReady;
  bool over;
};

template <size_t N>
class PendingQueue {
 public:
  PendingQueue() : head_(0), count_(0), dropped_(0) {}
  void push(const PendingRow& r) {
    if (count_ == N) {
      head_ = (head_ + 1) % N;
      count_--;
      dropped_++;
    }
    rows_[(head_ + count_) % N] = r;
    count_++;
  }
  bool empty() const { return count_ == 0; }
  size_t size() const { return count_; }
  uint32_t dropped() const { return dropped_; }
  const PendingRow& front() const { return rows_[head_]; }
  void pop() {
    if (count_) {
      head_ = (head_ + 1) % N;
      count_--;
    }
  }

 private:
  PendingRow rows_[N];
  size_t head_, count_;
  uint32_t dropped_;
};

// Giờ thật của một mẫu đã xếp hàng: giờ hiện tại trừ khoảng millis đã trôi (đúng cả khi millis tràn số).
inline double epochOfSample(double nowEpoch, uint32_t nowMs, uint32_t sampleMs) {
  return nowEpoch - (double)(uint32_t)(nowMs - sampleMs) / 1000.0;
}

// ---------------------------------------------------------------- đèn báo (tận dụng đèn trên ESP32-CAM)
struct Health {
  bool sdError, meterError, over, timeValid;
};
struct LedOut {
  bool white, red;
};

// Đèn đỏ nhỏ (GPIO33): còn sống, nháy 1 lần mỗi 2 s; nháy đôi nếu chưa có giờ.
// Đèn flash trắng (GPIO4): chỉ sáng khi có sự cố, ưu tiên: lỗi SD > mất đồng hồ > vượt ngưỡng.
inline LedOut ledFor(uint32_t ms, const Health& h) {
  LedOut o;
  uint32_t c2 = ms % 2000;
  o.red = h.timeValid ? (c2 < 80) : (c2 < 80 || (c2 >= 240 && c2 < 320));
  if (h.sdError) o.white = (ms % 400) < 200;                           // nháy nhanh 2,5 Hz
  else if (h.meterError) o.white = (c2 < 100) || (c2 >= 250 && c2 < 350);  // hai nháy mỗi 2 s
  else if (h.over) o.white = (ms % 1000) < 500;                       // nháy chậm 1 Hz
  else o.white = false;
  return o;
}

}  // namespace dtsu
