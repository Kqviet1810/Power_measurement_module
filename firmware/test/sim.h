// sim.h - Môi trường giả lập chạy trên PC: đồng hồ DTSU666 giả, thẻ SD giả (thư mục), đồng hồ thời gian
// giả (millis tràn số sau 4 giây mô phỏng), đèn ghi nhận.
#pragma once
#include <dirent.h>
#include <sys/stat.h>

#include <deque>
#include <vector>
#include <functional>
#include <random>
#include <string>

#include "../esp32_power_logger/logger_app.h"

struct FakeClock : logger::Clock {
  uint64_t realMs = 0;
  uint32_t bias;
  bool timeSet = false;
  double epochAtSet = 0;
  uint64_t msAtSet = 0;
  explicit FakeClock(uint32_t b = 0xFFFFF000u) : bias(b) {}
  uint32_t millis() override { return (uint32_t)(realMs + bias); }
  double epoch() override { return timeSet ? epochAtSet + (double)(realMs - msAtSet) / 1000.0 : 0.0; }
  void setEpoch(double e) override {
    timeSet = true;
    epochAtSet = e;
    msAtSet = realMs;
  }
  void advance(uint32_t ms) { realMs += ms; }
  double simSeconds() const { return (double)realMs / 1000.0; }
};

struct SimMeter : dtsu::ByteLink {
  FakeClock& clk;
  std::deque<uint8_t> rx;
  bool connected = true, echo = false, swapWords = false, nanMode = false, wrongAddr = false;
  double crcErrRate = 0, timeoutRate = 0;
  int crcErrNext = 0, dropNext = 0, exceptionNext = 0;
  uint16_t ct = 80;
  uint8_t addr = 1;
  double kwh = 1234.5;
  double lastEnergyS = 0;
  double truthKw = 0, truthIa = 0;
  uint32_t requests = 0;
  std::function<double(double)> powerKwAt;
  std::mt19937 rng;

  explicit SimMeter(FakeClock& c, unsigned seed = 1) : clk(c), rng(seed) {
    powerKwAt = [](double t) {
      double ramp = t / 90.0 > 1.0 ? 1.0 : t / 90.0;
      return 5.0 + 110.0 * ramp;
    };
  }

  double rnd() { return std::uniform_real_distribution<double>(0, 1)(rng); }

  void flushRx() override { rx.clear(); }
  void delayMs(uint32_t ms) override { clk.advance(ms); }

  void put(uint16_t* mem, int base, uint16_t reg, double value) {
    uint16_t hi, lo;
    dtsu::floatToRegs((float)value, &hi, &lo);
    if (swapWords) {
      uint16_t t = hi;
      hi = lo;
      lo = t;
    }
    mem[reg - base] = hi;
    mem[reg - base + 1] = lo;
  }

  void write(const uint8_t* d, size_t n) override {
    clk.advance(2 + (uint32_t)n);  // thời gian phát
    requests++;
    if (!connected || n != 8) return;
    if (dtsu::crc16(d, 6) != (uint16_t)(d[6] | (d[7] << 8))) return;
    if (d[0] != addr || d[1] != 0x03) return;
    if (dropNext > 0) {
      dropNext--;
      return;
    }
    if (timeoutRate > 0 && rnd() < timeoutRate) return;
    uint16_t start = (uint16_t)((d[2] << 8) | d[3]), count = (uint16_t)((d[4] << 8) | d[5]);
    clk.advance(15);  // thời gian đồng hồ xử lý
    if (echo)
      for (size_t i = 0; i < n; i++) rx.push_back(d[i]);

    std::vector<uint8_t> f;
    if (exceptionNext > 0) {
      exceptionNext--;
      f = {addr, 0x83, 0x02};
    } else {
      double t = clk.simSeconds();
      double p = powerKwAt(t);
      kwh += p * (t - lastEnergyS) / 3600.0;
      lastEnergyS = t;
      double u = 230.0, pf = 0.96;
      double ip = p * 1000.0 / (3 * u * pf);
      truthKw = p;
      truthIa = ip;
      // vùng nhớ 0x2000..0x2050, 0x1000..0x1030, 0..8
      uint16_t m2[0x60] = {0}, m1[0x40] = {0}, m0[0x10] = {0};
      m0[6] = ct;  // 0x0006: tỉ số CT (số nguyên)
      m0[7] = 10;  // 0x0007: tỉ số PT x 0,1
      for (int k = 0; k < 3; k++) put(m2, 0x2000, (uint16_t)(0x2006 + 2 * k), (u + (-0.8 + 0.8 * k)) * 10);
      for (int k = 0; k < 3; k++) put(m2, 0x2000, (uint16_t)(0x200C + 2 * k), ip * (1.0 + 0.01 * (k - 1)) / ct * 1000);
      put(m2, 0x2000, 0x2012, nanMode ? NAN : p * 1000.0 / ct * 10);
      for (int k = 0; k < 3; k++) put(m2, 0x2000, (uint16_t)(0x2014 + 2 * k), p * 1000.0 / 3 / ct * 10);
      put(m2, 0x2000, 0x202A, pf * 1000);
      put(m2, 0x2000, 0x2044, 5002);
      put(m1, 0x1000, 0x101E, kwh);
      f = {addr, 0x03, (uint8_t)(count * 2)};
      for (uint16_t i = 0; i < count; i++) {
        uint16_t r = (uint16_t)(start + i), v = 0;
        if (r < 0x10) v = m0[r];
        else if (r >= 0x1000 && r < 0x1040) v = m1[r - 0x1000];
        else if (r >= 0x2000 && r < 0x2060) v = m2[r - 0x2000];
        f.push_back((uint8_t)(v >> 8));
        f.push_back((uint8_t)(v & 0xFF));
      }
    }
    if (wrongAddr) f[0] = (uint8_t)(addr + 1);
    uint16_t c = dtsu::crc16(f.data(), f.size());
    f.push_back((uint8_t)(c & 0xFF));
    f.push_back((uint8_t)(c >> 8));
    if (crcErrNext > 0) {
      crcErrNext--;
      f.back() ^= 0x5A;
    } else if (crcErrRate > 0 && rnd() < crcErrRate) {
      f.back() ^= 0x5A;
    }
    for (uint8_t b : f) rx.push_back(b);
  }

  int readByte(uint32_t timeoutMs) override {
    if (rx.empty()) {
      clk.advance(timeoutMs);
      return -1;
    }
    clk.advance(1);
    uint8_t b = rx.front();
    rx.pop_front();
    return b;
  }
};

struct DirStorage : logger::Storage {
  std::string dir;
  bool present = true;    // thẻ đang cắm
  bool mounted = true;
  int failAppends = 0;
  bool cutNext = false;   // ghi dở dang rồi báo lỗi (mô phỏng mất điện giữa chừng)
  int remountCalls = 0;
  explicit DirStorage(const std::string& d) : dir(d) {}
  bool ready() override { return present && mounted; }
  bool remount() override {
    remountCalls++;
    mounted = present;
    return mounted;
  }
  int32_t size(const char* path) override {
    struct stat st;
    if (stat((dir + path).c_str(), &st) != 0) return -1;
    return (int32_t)st.st_size;
  }
  bool append(const char* path, const char* data, size_t n) override {
    if (!ready()) return false;
    if (failAppends > 0) {
      failAppends--;
      mounted = false;
      return false;
    }
    FILE* f = fopen((dir + path).c_str(), "ab");
    if (!f) {
      mounted = false;
      return false;
    }
    if (cutNext) {
      fwrite(data, 1, n / 2, f);
      fclose(f);
      cutNext = false;
      mounted = false;
      return false;
    }
    size_t w = fwrite(data, 1, n, f);
    fclose(f);
    return w == n;
  }
  int32_t freeMB() override { return 7000; }
};

struct LedRec : logger::Leds {
  bool w = false, r = false;
  void white(bool on) override { w = on; }
  void red(bool on) override { r = on; }
};

inline std::string readFile(const std::string& p) {
  std::string s;
  FILE* f = fopen(p.c_str(), "rb");
  if (!f) return s;
  char buf[4096];
  size_t n;
  while ((n = fread(buf, 1, sizeof buf, f)) > 0) s.append(buf, n);
  fclose(f);
  return s;
}

inline void writeFile(const std::string& p, const std::string& s) {
  FILE* f = fopen(p.c_str(), "wb");
  if (!f) return;
  fwrite(s.data(), 1, s.size(), f);
  fclose(f);
}

inline std::vector<std::string> splitLines(const std::string& s) {
  std::vector<std::string> out;
  size_t i = 0;
  while (i < s.size()) {
    size_t j = s.find('\n', i);
    if (j == std::string::npos) j = s.size();
    std::string line = s.substr(i, j - i);
    if (!line.empty() && line.back() == '\r') line.pop_back();
    out.push_back(line);
    i = j + 1;
  }
  return out;
}

inline std::vector<std::string> listDir(const std::string& d) {
  std::vector<std::string> v;
  DIR* dir = opendir(d.c_str());
  if (!dir) return v;
  while (struct dirent* e = readdir(dir)) {
    std::string n = e->d_name;
    if (n != "." && n != "..") v.push_back(n);
  }
  closedir(dir);
  return v;
}
