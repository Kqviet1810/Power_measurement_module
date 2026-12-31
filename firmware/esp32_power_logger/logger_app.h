// logger_app.h - Logic chính của bộ ghi công suất, độc lập phần cứng.
// Phần cứng (UART, thẻ SD, đồng hồ, đèn) được đưa vào qua các giao diện bên dưới nên cả chương trình
// chạy thử được trên PC với đồng hồ giả, thẻ SD giả (xem ../test).
#pragma once
#include "dtsu_core.h"

namespace logger {

struct Storage {
  virtual ~Storage() {}
  virtual bool ready() = 0;      // thẻ đang gắn và dùng được
  virtual bool remount() = 0;    // thử gắn lại
  virtual int32_t size(const char* path) = 0;  // -1 nếu chưa có file
  virtual bool append(const char* path, const char* data, size_t n) = 0;  // tự tạo file; mở-ghi-đóng mỗi lần
  virtual int32_t freeMB() = 0;  // -1 nếu không biết
};

struct Clock {
  virtual ~Clock() {}
  virtual uint32_t millis() = 0;
  virtual double epoch() = 0;  // giây từ 1970 (UTC); nhỏ hơn MIN_VALID_EPOCH nghĩa là chưa có giờ thật
  virtual void setEpoch(double e) = 0;
};

struct Leds {
  virtual ~Leds() {}
  virtual void white(bool on) = 0;  // đèn flash GPIO4
  virtual void red(bool on) = 0;    // đèn đỏ nhỏ GPIO33
};

struct Settings {
  uint8_t addr;
  uint32_t intervalS;     // chu kỳ ghi, giây (2..3600)
  float thresholdKw;      // 0 = tắt cảnh báo
  float demandMin;        // cửa sổ trượt, phút
  bool scaleSecondary, scaleEnergy, swapWords;
  int32_t tzOffsetS;
  bool excelVn;           // true: phân cột ';' thập phân ',' (Excel tiếng Việt)
  Settings()
      : addr(1), intervalS(5), thresholdKw(0), demandMin(15), scaleSecondary(true), scaleEnergy(false),
        swapWords(false), tzOffsetS(7 * 3600), excelVn(true) {}
};

class PowerLogger {
 public:
  PowerLogger(dtsu::ByteLink& link, Storage& st, Clock& clk, Leds& leds, const Settings& s)
      : link_(link), st_(st), clk_(clk), leds_(leds), set_(s), client_(link, makeOptions(s)) {
    clampSettings();
    stats_.configure((double)set_.intervalS, (double)set_.demandMin, (double)set_.thresholdKw);
  }

  void begin(const char* resetReason) {
    lastMs_ = clk_.millis();
    nextPollMs_ = lastMs_;
    started_ = true;
    sdError_ = !st_.ready();
    lastMountTryMs_ = lastMs_;
    char m[80];
    snprintf(m, sizeof m, "Khởi động (%s), chu kỳ %us", resetReason ? resetReason : "?", (unsigned)set_.intervalS);
    logEvent(m);
  }

  // Gọi thường xuyên từ loop().
  void tick() {
    if (!started_) return;
    uint32_t ms = clk_.millis();
    mono_ += (uint32_t)(ms - lastMs_);
    lastMs_ = ms;

    if (sdError_ && (uint32_t)(ms - lastMountTryMs_) >= 10000) {
      lastMountTryMs_ = ms;
      if (st_.remount()) {
        headerOk_ = false;
        sdError_ = !st_.ready();
      }
    }
    if (force_ || (int32_t)(ms - nextPollMs_) >= 0) {
      force_ = false;
      poll(ms);
      uint32_t step = set_.intervalS * 1000u;
      nextPollMs_ += step;
      if ((int32_t)(clk_.millis() - nextPollMs_) > (int32_t)step) nextPollMs_ = clk_.millis() + step;
    }
    flushQueue(clk_.millis());
    updateLeds(clk_.millis());
  }

  // Gắn nhãn (mốc giai đoạn lò) vào dòng dữ liệu kế tiếp và đo ngay.
  void markLabel(const char* text) {
    dtsu::sanitizeLabel(label_, sizeof label_, text);
    force_ = true;
  }

  bool setTime(double epoch) {
    if (epoch < dtsu::MIN_VALID_EPOCH || epoch > 4102444800.0) return false;
    clk_.setEpoch(epoch);
    return true;
  }

  // ---- trạng thái cho trang web
  bool sdError() const { return sdError_; }
  bool meterError() const { return meterError_; }
  bool timeValid() { return clk_.epoch() >= dtsu::MIN_VALID_EPOCH; }
  uint32_t rowsLogged() const { return rows_; }
  uint32_t readErrors() const { return readErrs_; }
  size_t queued() const { return q_.size(); }
  uint32_t dropped() const { return q_.dropped(); }
  bool haveLast() const { return haveLast_; }
  const dtsu::Snapshot& last() const { return last_; }
  const dtsu::StatsAccumulator& stats() const { return stats_; }
  const dtsu::Client& client() const { return client_; }
  const Settings& settings() const { return set_; }
  const char* lastErrorText() const { return dtsu::statusText(lastStatus_); }
  // Đã từng đọc được mà nay lỗi liên tục quá 10 phút: nên khởi động lại cả bộ. Chưa đọc được lần nào thì không
  // (đồng hồ tắt hẳn thì khởi động lại cũng vô ích, tránh khởi động lặp).
  bool needsRestart() const { return haveLast_ && meterError_ && mono_ - lastOkMono_ > RESTART_AFTER_MS; }

  const char* statusText() {
    if (sdError_) return "Lỗi thẻ SD";
    if (meterError_) return "Mất kết nối đồng hồ";
    if (!haveLast_) return "Đang khởi động";
    if (!timeValid()) return "Chờ đồng bộ giờ";
    if (over_) return "Vượt ngưỡng công suất";
    return "Đang đo bình thường";
  }

  size_t liveJson(char* buf, size_t n) {
    dtsu::DateTime dt;
    char ts[24] = "";
    double e = clk_.epoch();
    if (e >= dtsu::MIN_VALID_EPOCH) {
      dtsu::epochToDateTime(e, set_.tzOffsetS, dt);
      dtsu::formatDateTime(ts, sizeof ts, dt);
    }
    const dtsu::Snapshot& s = last_;
    int w = snprintf(buf, n,
                     "{\"time\":\"%s\",\"p\":%.3f,\"kwh\":%.2f,\"ia\":%.2f,\"ib\":%.2f,\"ic\":%.2f,"
                     "\"ua\":%.1f,\"ub\":%.1f,\"uc\":%.1f,\"pf\":%.3f,\"hz\":%.2f,"
                     "\"avg\":%.3f,\"avg_ready\":%d,\"peak\":%.3f,\"peak_avg\":%.3f,\"thr\":%.1f,\"over\":%d,"
                     "\"meter_ok\":%d,\"sd_ok\":%d,\"time_ok\":%d,\"have\":%d,\"rows\":%u,\"errs\":%u,"
                     "\"queued\":%u,\"dropped\":%u,\"ct\":%.0f,\"free_mb\":%d,\"up\":%u,\"age\":%u,\"msg\":\"%s\"}",
                     ts, s.p_kw, s.kwh, s.ia, s.ib, s.ic, s.ua, s.ub, s.uc, s.pf, s.hz, stats_.demandNow(),
                     stats_.demandReady() ? 1 : 0, stats_.peakKw(), stats_.peakDemand(), (double)set_.thresholdKw,
                     over_ ? 1 : 0, meterError_ ? 0 : 1, sdError_ ? 0 : 1, e >= dtsu::MIN_VALID_EPOCH ? 1 : 0,
                     haveLast_ ? 1 : 0, (unsigned)rows_, (unsigned)readErrs_, (unsigned)q_.size(),
                     (unsigned)q_.dropped(), (double)client_.ctRatio(), (int)st_.freeMB(), (unsigned)(mono_ / 1000),
                     haveLast_ ? (unsigned)((mono_ - lastOkMono_) / 1000) : 0u, statusText());
    return w < 0 ? 0 : (size_t)w;
  }

 private:
  static const uint32_t REINIT_EVERY = 12;
  static const uint32_t RATIO_EVERY_MS = 60000;
  static const uint64_t RESTART_AFTER_MS = 600000;

  static dtsu::Options makeOptions(const Settings& s) {
    dtsu::Options o;
    o.addr = s.addr;
    o.scaleSecondary = s.scaleSecondary;
    o.scaleEnergy = s.scaleEnergy;
    o.swapWords = s.swapWords;
    o.autoWordOrder = !s.swapWords;  // người dùng ép đảo word thì không tự dò
    return o;
  }

  void clampSettings() {
    if (set_.intervalS < 2) set_.intervalS = 2;
    if (set_.intervalS > 3600) set_.intervalS = 3600;
    if (set_.demandMin < 1) set_.demandMin = 1;
    if (set_.thresholdKw < 0) set_.thresholdKw = 0;
  }

  void logEvent(const char* msg) {
    if (!st_.ready()) return;
    char line[160];
    double e = clk_.epoch();
    int n;
    if (e >= dtsu::MIN_VALID_EPOCH) {
      dtsu::DateTime dt;
      char ts[24];
      dtsu::epochToDateTime(e, set_.tzOffsetS, dt);
      dtsu::formatDateTime(ts, sizeof ts, dt);
      n = snprintf(line, sizeof line, "%s;%s\r\n", ts, msg);
    } else {
      n = snprintf(line, sizeof line, "T+%us;%s\r\n", (unsigned)(mono_ / 1000), msg);
    }
    if (n > 0) st_.append("/loi.log", line, (size_t)(n < (int)sizeof line ? n : (int)sizeof line - 1));
  }

  void poll(uint32_t ms) {
    dtsu::Status st = dtsu::ST_OK;
    if (!ratiosOk_) {
      st = client_.readRatios();
      if (st == dtsu::ST_OK) {
        ratiosOk_ = true;
        lastRatioMs_ = ms;
        char m[100];
        snprintf(m, sizeof m, "Đã đọc tỉ số CT=%.0f, đảo word=%d", (double)client_.ctRatio(),
                 client_.options().swapWords ? 1 : 0);
        logEvent(m);
      }
    }
    else if ((uint32_t)(ms - lastRatioMs_) >= RATIO_EVERY_MS) {
      // tỉ số CT có thể được cài lại trên đồng hồ trong lúc đang đo; đọc hỏng thì giữ số cũ
      float old = client_.ctRatio();
      if (client_.readRatios() == dtsu::ST_OK) {
        lastRatioMs_ = ms;
        if (client_.ctRatio() != old) {
          char m[80];
          snprintf(m, sizeof m, "Tỉ số CT đổi từ %.0f thành %.0f", (double)old, (double)client_.ctRatio());
          logEvent(m);
        }
      }
    }
    dtsu::Snapshot s;
    if (ratiosOk_) st = client_.readSnapshot(s);
    if (st == dtsu::ST_OK) {
      if (fails_ >= 3) {
        char m[80];
        snprintf(m, sizeof m, "Đồng hồ hoạt động trở lại sau %u lần lỗi", (unsigned)fails_);
        logEvent(m);
      }
      fails_ = 0;
      meterError_ = false;
      last_ = s;
      haveLast_ = true;
      lastOkMono_ = mono_;
      stats_.add((double)mono_ / 1000.0, s.p_kw);
      over_ = stats_.threshold() > 0 && stats_.demandReady() && stats_.demandNow() > stats_.threshold();
      dtsu::PendingRow r;
      r.ms = ms;
      r.snap = s;
      snprintf(r.label, sizeof r.label, "%s", label_);
      label_[0] = 0;
      r.demand = (float)stats_.demandNow();
      r.demandReady = stats_.demandReady();
      r.over = over_;
      q_.push(r);
    } else {
      readErrs_++;
      fails_++;
      lastStatus_ = st;
      if (fails_ % REINIT_EVERY == 0) {  // cổng RS485 có thể bị treo: khởi tạo lại
        link_.reset();
        if (fails_ == REINIT_EVERY) logEvent("Khởi tạo lại cổng RS485 do lỗi liên tục");
      }
      if (fails_ == 3) {
        meterError_ = true;
        ratiosOk_ = false;  // đọc lại tỉ số CT khi đồng hồ trở lại
        over_ = false;
        char m[120];
        snprintf(m, sizeof m, "Mất kết nối đồng hồ: %s", dtsu::statusText(st));
        logEvent(m);
      }
    }
  }

  bool ensureHeader(const char* path) {
    if (headerOk_ && strcmp(path, curPath_) == 0) return true;
    int32_t sz = st_.size(path);
    if (sz <= 0) {
      char hdr[400];
      size_t pos = 0;
      const char* bom = dtsu::csvBom();
      memcpy(hdr, bom, 3);
      pos = 3;
      int h = dtsu::formatCsvHeader(hdr + pos, sizeof hdr - pos, set_.excelVn ? ';' : ',');
      if (h <= 0) return false;
      pos += (size_t)h;
      if (!st_.append(path, hdr, pos)) return false;
      leadNl_ = false;
    } else if (firstFileThisBoot_) {
      leadNl_ = true;  // lần ghi đầu sau khởi động vào file có sẵn: xuống dòng phòng dòng cuối bị cụt do mất điện
    }
    firstFileThisBoot_ = false;
    snprintf(curPath_, sizeof curPath_, "%s", path);
    headerOk_ = true;
    return true;
  }

  // Ghi lỗi: chờ 10 s rồi mới thử gắn lại thẻ; lần ghi sau xuống dòng trước phòng file còn dòng cụt.
  void sdFail(uint32_t ms) {
    if (!sdError_) lastMountTryMs_ = ms;
    sdError_ = true;
    headerOk_ = false;
    leadNl_ = true;
  }

  void flushQueue(uint32_t ms) {
    int budget = 10;
    while (!q_.empty() && budget-- > 0) {
      double e = clk_.epoch();
      if (e < dtsu::MIN_VALID_EPOCH) break;  // chờ có giờ thật rồi bù giờ cho các mẫu đã xếp hàng
      if (!st_.ready()) {
        sdFail(ms);
        break;
      }
      const dtsu::PendingRow& r = q_.front();
      double t = dtsu::epochOfSample(e, ms, r.ms);
      dtsu::DateTime dt;
      dtsu::epochToDateTime(t, set_.tzOffsetS, dt);
      char path[40];
      dtsu::fileNameForDate(path, sizeof path, dt);
      if (!ensureHeader(path)) {
        sdFail(ms);
        break;
      }
      char row[240];
      int n = 0;
      if (leadNl_) row[n++] = '\n';
      int w = dtsu::formatCsvRow(row + n, sizeof row - (size_t)n, dt, r.snap, r.label, r.demandReady, r.demand,
                                 r.over, set_.excelVn ? ';' : ',', set_.excelVn ? ',' : '.');
      if (w <= 0) {
        q_.pop();
        continue;
      }
      n += w;
      if (!st_.append(path, row, (size_t)n)) {
        sdFail(ms);
        break;
      }
      leadNl_ = false;
      sdError_ = false;
      q_.pop();
      rows_++;
    }
  }

  void updateLeds(uint32_t ms) {
    dtsu::Health h;
    h.sdError = sdError_;
    h.meterError = meterError_;
    h.over = over_;
    h.timeValid = clk_.epoch() >= dtsu::MIN_VALID_EPOCH;
    dtsu::LedOut o = dtsu::ledFor(ms, h);
    leds_.white(o.white);
    leds_.red(o.red);
  }

  dtsu::ByteLink& link_;
  Storage& st_;
  Clock& clk_;
  Leds& leds_;
  Settings set_;
  dtsu::Client client_;
  dtsu::StatsAccumulator stats_;
  dtsu::PendingQueue<300> q_;

  bool started_ = false, force_ = false;
  uint32_t lastMs_ = 0, nextPollMs_ = 0, lastMountTryMs_ = 0;
  uint64_t mono_ = 0, lastOkMono_ = 0;
  bool sdError_ = false, meterError_ = false, over_ = false, ratiosOk_ = false, haveLast_ = false;
  bool headerOk_ = false, leadNl_ = false, firstFileThisBoot_ = true;
  uint32_t fails_ = 0, rows_ = 0, readErrs_ = 0, lastRatioMs_ = 0;
  dtsu::Status lastStatus_ = dtsu::ST_OK;
  dtsu::Snapshot last_;
  char label_[40] = "";
  char curPath_[40] = "";
};

}  // namespace logger
