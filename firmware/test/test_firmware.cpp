// Kiểm thử lõi và logic chính của firmware trên PC. Chạy: ./run_tests.sh
#include <math.h>
#include <iomanip>
#include <stdarg.h>
#include <stdlib.h>

#include <algorithm>
#include <map>
#include <memory>
#include <sstream>

#include "sim.h"

static int g_fail = 0, g_checks = 0;
static std::string g_section;

#define CHECK(cond, ...)                                                       \
  do {                                                                         \
    g_checks++;                                                                \
    if (!(cond)) {                                                             \
      g_fail++;                                                                \
      printf("  [FAIL] %s: %s:%d  %s  ", g_section.c_str(), __FILE__, __LINE__, #cond); \
      printf(__VA_ARGS__);                                                     \
      printf("\n");                                                            \
    }                                                                          \
  } while (0)

static bool near(double a, double b, double rel = 1e-5, double abs_ = 1e-6) {
  return fabs(a - b) <= abs_ + rel * fabs(b);
}

static void section(const char* name) {
  g_section = name;
  printf("== %s\n", name);
}

static const std::string OUT = "build/out/";
static const double T_1314 = 1798179245.0;  // 2026-12-25 13:14:05 +07
static const double T_2358 = 1798217880.0;  // 2026-12-25 23:58:00 +07

// ------------------------------------------------------------------ đối chiếu với dữ liệu chuẩn của app Python
static std::vector<std::string> tokens(const std::string& line) {
  std::vector<std::string> t;
  std::istringstream is(line);
  std::string w;
  while (is >> w) t.push_back(w);
  return t;
}

static void testGolden() {
  section("Đối chiếu dữ liệu chuẩn từ app Python");
  std::vector<std::string> lines = splitLines(readFile("build/golden.txt"));
  CHECK(lines.size() > 100, "golden.txt trống: chạy gen_golden.py trước");
  size_t i = 0;
  int cases = 0, streams = 0, tz = 0, reqs = 0, crcs = 0;
  while (i < lines.size()) {
    std::vector<std::string> t = tokens(lines[i]);
    if (t.empty()) {
      i++;
      continue;
    }
    if (t[0] == "CASE") {
      FakeClock clk;
      SimMeter meter(clk);
      std::map<int, int> regs;
      int ss = atoi(t[5].c_str()), se = atoi(t[6].c_str());
      double exp[10] = {0};
      i++;
      while (lines[i] != "END") {
        std::vector<std::string> u = tokens(lines[i]);
        if (u[0] == "REG") regs[atoi(u[1].c_str())] = atoi(u[2].c_str());
        if (u[0] == "EXP")
          for (int k = 0; k < 10; k++) exp[k] = atof(u[1 + k].c_str());
        i++;
      }
      // Đồng hồ giả trả đúng ảnh thanh ghi của Python
      struct ImgLink : dtsu::ByteLink {
        std::map<int, int>& r;
        std::deque<uint8_t> rx;
        explicit ImgLink(std::map<int, int>& m) : r(m) {}
        void flushRx() override { rx.clear(); }
        void delayMs(uint32_t) override {}
        void write(const uint8_t* d, size_t) override {
          uint16_t st = (uint16_t)((d[2] << 8) | d[3]), c = (uint16_t)((d[4] << 8) | d[5]);
          std::vector<uint8_t> f = {d[0], 3, (uint8_t)(2 * c)};
          for (uint16_t k = 0; k < c; k++) {
            int v = r.count(st + k) ? r[st + k] : 0;
            f.push_back((uint8_t)(v >> 8));
            f.push_back((uint8_t)(v & 255));
          }
          uint16_t cr = dtsu::crc16(f.data(), f.size());
          f.push_back((uint8_t)(cr & 255));
          f.push_back((uint8_t)(cr >> 8));
          for (uint8_t b : f) rx.push_back(b);
        }
        int readByte(uint32_t) override {
          if (rx.empty()) return -1;
          uint8_t b = rx.front();
          rx.pop_front();
          return b;
        }
      } link(regs);
      dtsu::Options o;
      o.scaleSecondary = ss != 0;
      o.scaleEnergy = se != 0;
      dtsu::Client cl(link, o);
      CHECK(cl.readRatios() == dtsu::ST_OK, "%s", t[1].c_str());
      dtsu::Snapshot s;
      CHECK(cl.readSnapshot(s) == dtsu::ST_OK, "%s", t[1].c_str());
      double got[10] = {s.ua, s.ub, s.uc, s.ia, s.ib, s.ic, s.p_kw, s.pf, s.hz, s.kwh};
      for (int k = 0; k < 10; k++)
        CHECK(near(got[k], exp[k], 2e-6, 1e-5), "%s trường %d: C++=%.9g Python=%.9g", t[1].c_str(), k, got[k], exp[k]);
      cases++;
    } else if (t[0] == "STREAM") {
      double interval = atof(t[2].c_str()), dm = atof(t[3].c_str()), thr = atof(t[4].c_str());
      dtsu::StatsAccumulator acc;
      acc.configure(interval, dm, thr);
      std::string csv = std::string(dtsu::csvBom());
      char hdr[400];
      dtsu::formatCsvHeader(hdr, sizeof hdr, ';');
      csv += hdr;
      i++;
      int idx = 0;
      while (lines[i] != "ENDSTREAM") {
        std::vector<std::string> u = tokens(lines[i]);
        if (u[0] == "S") {
          double tt = atof(u[1].c_str());
          dtsu::Snapshot s;
          s.p_kw = (float)atof(u[2].c_str());
          s.kwh = (float)atof(u[3].c_str());
          s.ia = (float)atof(u[4].c_str());
          s.ib = (float)atof(u[5].c_str());
          s.ic = (float)atof(u[6].c_str());
          s.ua = (float)atof(u[7].c_str());
          s.ub = (float)atof(u[8].c_str());
          s.uc = (float)atof(u[9].c_str());
          s.pf = (float)atof(u[10].c_str());
          s.hz = (float)atof(u[11].c_str());
          std::string lab = u[12] == "-" ? "" : u[12];
          acc.add(tt, atof(u[2].c_str()));
          std::vector<std::string> d = tokens(lines[i + 1]);
          bool expReady = d[1] != "none";
          CHECK(acc.demandReady() == expReady, "mẫu %d: sẵn sàng demand khác nhau", idx);
          if (expReady && acc.demandReady())
            CHECK(near(acc.demandNow(), atof(d[1].c_str()), 2e-5, 1e-4), "mẫu %d demand C++=%.6f Python=%s", idx,
                  acc.demandNow(), d[1].c_str());
          dtsu::DateTime dt;
          dtsu::epochToDateTime(tt, 7 * 3600, dt);
          char row[260];
          dtsu::formatCsvRow(row, sizeof row, dt, s, lab.c_str(), acc.demandReady(), acc.demandNow(), false, ';', ',');
          csv += row;
          idx++;
          i += 2;
        } else {
          i++;
        }
      }
      i++;  // ENDSTREAM
      std::string ex = lines[i - 2];
      (void)ex;
      // dòng EXPECT nằm ngay trước ENDSTREAM
      std::vector<std::string> e = tokens(lines[i - 2]);
      CHECK(e[0] == "EXPECT", "thiếu dòng EXPECT");
      for (size_t k = 1; k < e.size(); k++) {
        size_t eq = e[k].find('=');
        std::string key = e[k].substr(0, eq), val = e[k].substr(eq + 1);
        if (key == "peak_kw") CHECK(near(acc.peakKw(), atof(val.c_str()), 1e-9), "peak_kw");
        if (key == "kwh_int") CHECK(near(acc.kwhIntegral(), atof(val.c_str()), 1e-9), "kwh_int %.9g vs %s", acc.kwhIntegral(), val.c_str());
        if (key == "above_s") CHECK(near(acc.aboveS(), atof(val.c_str()), 1e-9, 1e-6), "above_s %.6f vs %s", acc.aboveS(), val.c_str());
        if (key == "gaps") CHECK((int)acc.gaps() == atoi(val.c_str()), "gaps");
        if (key == "n") CHECK((int)acc.samples() == atoi(val.c_str()), "n");
        if (key == "peak_demand") {
          if (val == "none") CHECK(!acc.havePeakDemand(), "peak_demand phải rỗng");
          else CHECK(near(acc.peakDemand(), atof(val.c_str()), 2e-5, 1e-4), "peak_demand %.6f vs %s", acc.peakDemand(), val.c_str());
        }
      }
      writeFile("build/stream_" + t[1] + ".csv", csv);
      streams++;
    } else if (t[0] == "TZ") {
      dtsu::DateTime dt;
      dtsu::epochToDateTime(atof(t[1].c_str()), 7 * 3600, dt);
      char buf[32];
      dtsu::formatDateTime(buf, sizeof buf, dt);
      std::string want = t[2] + " " + t[3];
      CHECK(want == buf, "epoch %s: C++=%s Python=%s", t[1].c_str(), buf, want.c_str());
      tz++;
      i++;
    } else if (t[0] == "REQ") {
      uint8_t req[8];
      dtsu::buildReadRequest(req, (uint8_t)atoi(t[1].c_str()), (uint16_t)atoi(t[2].c_str()), (uint16_t)atoi(t[3].c_str()));
      char hex[20];
      for (int k = 0; k < 8; k++) snprintf(hex + 2 * k, 3, "%02x", req[k]);
      CHECK(t[4] == hex, "khung yêu cầu C++=%s Python=%s", hex, t[4].c_str());
      reqs++;
      i++;
    } else if (t[0] == "CRC") {
      std::vector<uint8_t> b;
      for (size_t k = 0; k + 1 < t[1].size(); k += 2) b.push_back((uint8_t)strtol(t[1].substr(k, 2).c_str(), NULL, 16));
      char hex[8];
      snprintf(hex, sizeof hex, "%04x", dtsu::crc16(b.data(), b.size()));
      CHECK(t[2] == hex, "CRC %s", t[1].c_str());
      crcs++;
      i++;
    } else {
      i++;
    }
  }
  printf("  %d ca giải mã, %d chuỗi thống kê, %d phép đổi giờ, %d khung yêu cầu, %d CRC đã đối chiếu\n", cases, streams, tz,
         reqs, crcs);
  CHECK(cases == 15 && streams == 3 && tz == 300 && reqs == 5 && crcs == 3, "thiếu dữ liệu chuẩn");
}

// ------------------------------------------------------------------ lõi Modbus với các lỗi đường truyền
static void testClient() {
  section("Modbus: lỗi đường truyền");
  FakeClock clk;
  SimMeter m(clk);
  dtsu::Options o;
  dtsu::Client c(m, o);
  dtsu::Snapshot s;

  CHECK(c.readRatios() == dtsu::ST_OK, "đọc tỉ số");
  CHECK(near(c.ctRatio(), 80), "CT=80");
  clk.advance(200000);  // 200 s: tải đã lên 110 kW
  CHECK(c.readSnapshot(s) == dtsu::ST_OK, "đọc bình thường");
  CHECK(near(s.p_kw, m.truthKw, 2e-4, 1e-3), "P=%.3f thật=%.3f", s.p_kw, m.truthKw);
  CHECK(near(s.ia, m.truthIa * 0.99, 2e-3, 0.02), "Ia=%.3f thật=%.3f (pha A lệch 1%%)", s.ia, m.truthIa * 0.99);
  CHECK(near(s.ua, 229.2, 1e-3, 0.2) || near(s.ua, 230.0, 1e-3, 0.6), "Ua=%.2f", s.ua);
  CHECK(near(s.hz, 50.02, 1e-4, 0.01), "Hz=%.3f", s.hz);

  m.crcErrNext = 1;
  CHECK(c.readSnapshot(s) == dtsu::ST_OK, "sai CRC 1 lần thì đọc lại thành công");
  m.crcErrNext = 2;
  CHECK(c.readSnapshot(s) == dtsu::ST_OK, "sai CRC 2 lần vẫn qua nhờ thử lại (retries=2)");
  m.crcErrNext = 100;
  dtsu::Status st = c.readSnapshot(s);
  CHECK(st == dtsu::ST_BAD_CRC, "sai CRC liên tục -> ST_BAD_CRC, được %d", st);
  m.crcErrNext = 0;
  m.dropNext = 100;
  CHECK(c.readSnapshot(s) == dtsu::ST_TIMEOUT, "không phản hồi -> timeout");
  m.dropNext = 0;
  m.exceptionNext = 100;
  st = c.readSnapshot(s);
  CHECK(st == dtsu::ST_EXCEPTION && c.lastException() == 2, "ngoại lệ Modbus mã 2");
  m.exceptionNext = 0;
  m.wrongAddr = true;
  CHECK(c.readSnapshot(s) == dtsu::ST_BAD_ADDR, "sai địa chỉ");
  m.wrongAddr = false;
  m.nanMode = true;
  CHECK(c.readSnapshot(s) == dtsu::ST_BAD_VALUE, "giá trị NaN bị từ chối");
  m.nanMode = false;
  CHECK(c.readSnapshot(s) == dtsu::ST_OK, "hồi phục sau các lỗi");

  // echo: module RS485 tự đảo chiều trả lại khung yêu cầu
  m.echo = true;
  CHECK(c.readSnapshot(s) == dtsu::ST_OK, "có echo vẫn đọc đúng");
  CHECK(near(s.p_kw, m.truthKw, 2e-4, 1e-3), "P có echo");
  m.echo = false;

  // đồng hồ ngắt kết nối
  m.connected = false;
  CHECK(c.readSnapshot(s) == dtsu::ST_TIMEOUT, "ngắt kết nối");
  m.connected = true;

  // khung bị cụt giữa chừng
  struct Trunc : dtsu::ByteLink {
    std::deque<uint8_t> rx;
    void flushRx() override { rx.clear(); }
    void delayMs(uint32_t) override {}
    void write(const uint8_t*, size_t) override {
      rx = {1, 3, 4, 0x43, 0x6a};  // chỉ 5 byte của khung 9 byte
    }
    int readByte(uint32_t) override {
      if (rx.empty()) return -1;
      uint8_t b = rx.front();
      rx.pop_front();
      return b;
    }
  } tr;
  dtsu::Client c2(tr, o);
  uint16_t r[2];
  st = c2.readRegisters(0x0006, 2, r);
  CHECK(st == dtsu::ST_BAD_CRC || st == dtsu::ST_TIMEOUT, "khung cụt bị từ chối, được %d", st);

  // đảo word
  FakeClock clk2;
  SimMeter m2(clk2);
  m2.swapWords = true;
  dtsu::Client c3(m2, o);
  CHECK(c3.readRatios() == dtsu::ST_OK, "đọc tỉ số khi đảo word");
  clk2.advance(200000);
  CHECK(c3.readSnapshot(s) == dtsu::ST_OK, "đọc khi đảo word");
  CHECK(c3.options().swapWords, "tự dò ra đảo word");
  CHECK(near(s.p_kw, m2.truthKw, 2e-4, 1e-3), "P đảo word=%.3f thật=%.3f", s.p_kw, m2.truthKw);

  // tùy chọn nhân CT
  FakeClock clk3;
  SimMeter m3(clk3);
  dtsu::Options o2;
  o2.scaleSecondary = false;
  dtsu::Client c4(m3, o2);
  c4.readRatios();
  clk3.advance(200000);
  CHECK(c4.readSnapshot(s) == dtsu::ST_OK, "không nhân CT");
  CHECK(near(s.ia, m3.truthIa * 0.99 / 80.0, 2e-3, 0.005), "dòng thứ cấp khi không nhân CT: %.3f (mong đợi %.3f)", s.ia, m3.truthIa * 0.99 / 80.0);

  // tỉ số CT vô lý
  FakeClock clk4;
  SimMeter m4(clk4);
  m4.ct = 0;
  dtsu::Client c5(m4, o);
  CHECK(c5.readRatios() == dtsu::ST_BAD_VALUE, "CT=0 bị từ chối");
}

// ------------------------------------------------------------------ các hàm nhỏ
static bool validUtf8(const char* s) {
  const unsigned char* p = (const unsigned char*)s;
  while (*p) {
    int n = *p < 0x80 ? 0 : (*p >> 5) == 6 ? 1 : (*p >> 4) == 14 ? 2 : (*p >> 3) == 30 ? 3 : -1;
    if (n < 0) return false;
    p++;
    while (n--) {
      if ((*p & 0xC0) != 0x80) return false;
      p++;
    }
  }
  return true;
}

// đổi tỉ số CT trên đồng hồ lúc đang đo: dòng phải quy đổi theo tỉ số mới trong vòng khoảng một phút
static void testCtChange() {
  FakeClock clk;
  SimMeter meter(clk);
  char tmpl[] = "/tmp/vtb-ct-XXXXXX";
  DirStorage st(mkdtemp(tmpl));
  LedRec leds;
  logger::Settings set;
  logger::PowerLogger app(meter, st, clk, leds, set);
  app.begin("test");
  auto run = [&](int seconds) {
    for (int i = 0; i < seconds * 10; i++) {
      app.tick();
      clk.advance(100);
    }
  };
  run(20);
  CHECK(app.client().ctRatio() == 80, "CT ban đầu %.0f", (double)app.client().ctRatio());
  meter.ct = 40;
  run(70);
  CHECK(app.client().ctRatio() == 40 && app.last().ct_ratio == 40, "CT sau khi đổi %.0f", (double)app.client().ctRatio());
}

static void testSmall() {
  section("Hàm nhỏ: nhãn, tên file, hàng đợi, đèn");
  char lab[24];
  dtsu::sanitizeLabel(lab, sizeof lab, "  Gia nhiet, bat dau; \"x\"\r\n ");
  CHECK(strcmp(lab, "Gia nhiet bat dau x") == 0, "nhãn sạch: '%s'", lab);
  for (int n = 5; n < 30; n++) {
    char b[40];
    dtsu::sanitizeLabel(b, (size_t)n, "Giữ nhiệt ở 1200 độ để kiểm tra lâu dài");
    CHECK(validUtf8(b) && strlen(b) < (size_t)n, "cắt nhãn n=%d -> '%s'", n, b);
  }
  CHECK(dtsu::isSafeDownloadName("du_lieu_2026-12-25.csv"), "tên hợp lệ");
  CHECK(dtsu::isSafeDownloadName("loi.log"), "loi.log");
  CHECK(!dtsu::isSafeDownloadName("../du_lieu_2026-12-25.csv"), "chặn ..");
  CHECK(!dtsu::isSafeDownloadName("/du_lieu_2026-12-25.csv"), "chặn dấu /");
  CHECK(!dtsu::isSafeDownloadName("du_lieu_2026-12-2x.csv"), "chặn sai chữ số");
  CHECK(!dtsu::isSafeDownloadName("du_lieu_2026-12-25.csv.exe"), "chặn đuôi lạ");
  CHECK(!dtsu::isSafeDownloadName(""), "chặn rỗng");
  CHECK(!dtsu::isSafeDownloadName(NULL), "chặn NULL");

  dtsu::PendingQueue<4> q;
  for (int i = 0; i < 7; i++) {
    dtsu::PendingRow r = dtsu::PendingRow();
    r.ms = (uint32_t)i;
    q.push(r);
  }
  CHECK(q.size() == 4 && q.dropped() == 3 && q.front().ms == 3, "hàng đợi bỏ mẫu cũ nhất");
  CHECK(near(dtsu::epochOfSample(1000.0, 5, 0xFFFFFFF0u), 1000.0 - 21 / 1000.0, 1e-12, 1e-9), "millis tràn số");

  dtsu::Health h = {false, false, false, true};
  int redOn = 0, whiteOn = 0;
  for (uint32_t ms = 0; ms < 20000; ms += 10) {
    dtsu::LedOut o = dtsu::ledFor(ms, h);
    redOn += o.red;
    whiteOn += o.white;
  }
  CHECK(whiteOn == 0 && redOn > 0 && redOn < 200, "bình thường: chỉ đèn đỏ nháy nhẹ (red=%d white=%d)", redOn, whiteOn);
  h.meterError = true;
  whiteOn = 0;
  for (uint32_t ms = 0; ms < 20000; ms += 10) whiteOn += dtsu::ledFor(ms, h).white;
  CHECK(whiteOn > 0 && whiteOn < 1200, "mất đồng hồ: đèn trắng nháy đôi (%d)", whiteOn);
  h.sdError = true;
  int a = 0;
  for (uint32_t ms = 0; ms < 4000; ms += 10) a += dtsu::ledFor(ms, h).white;
  CHECK(a == 200, "lỗi SD ưu tiên cao nhất, nháy nhanh 50%%: %d", a);
  h.sdError = h.meterError = false;
  h.over = true;
  a = 0;
  for (uint32_t ms = 0; ms < 4000; ms += 10) a += dtsu::ledFor(ms, h).white;
  CHECK(a == 200, "vượt ngưỡng nháy chậm: %d", a);
}

// ------------------------------------------------------------------ chạy cả chương trình với phần cứng giả
struct Rig {
  std::string name, dir;
  FakeClock clk;
  SimMeter meter;
  DirStorage sd;
  LedRec leds;
  logger::Settings set;
  std::unique_ptr<logger::PowerLogger> app;
  long whiteOn = 0, redOn = 0, steps = 0;
  long whiteHist[2] = {0, 0};

  Rig(const std::string& n, const logger::Settings& s = logger::Settings(), unsigned seed = 1)
      : name(n), dir(OUT + n), clk(), meter(clk, seed), sd(OUT + n), set(s) {
    std::string cmd = "rm -rf '" + dir + "' && mkdir -p '" + dir + "'";
    if (system(cmd.c_str()) != 0) abort();
  }
  void start() {
    app.reset(new logger::PowerLogger(meter, sd, clk, leds, set));
    app->begin("test");
  }
  void run(double seconds, uint32_t stepMs = 50) {
    uint64_t end = clk.realMs + (uint64_t)(seconds * 1000);
    while (clk.realMs < end) {
      app->tick();
      steps++;
      whiteOn += leds.w;
      redOn += leds.r;
      clk.advance(stepMs);
    }
  }
  std::vector<std::string> csvFiles() {
    std::vector<std::string> v;
    for (const std::string& f : listDir(dir))
      if (f.compare(0, 8, "du_lieu_") == 0) v.push_back(f);
    std::sort(v.begin(), v.end());
    return v;
  }
  size_t dataRows(const std::string& file) {
    size_t n = 0;
    std::vector<std::string> l = splitLines(readFile(dir + "/" + file));
    for (size_t i = 1; i < l.size(); i++)
      if (count(l[i].begin(), l[i].end(), ';') >= 12) n++;
    return n;
  }
  void meta(const std::string& extra) { writeFile(dir + "/meta.txt", extra); }
};

static void testNormal() {
  section("Chạy 2 giờ bình thường (millis tràn số, ghi mỗi 5 s)");
  Rig r("normal");
  r.clk.setEpoch(T_1314);
  r.start();
  r.run(2 * 3600);
  std::vector<std::string> f = r.csvFiles();
  CHECK(f.size() == 1 && f[0] == "du_lieu_2026-12-25.csv", "một file ngày: %zu", f.size());
  if (f.empty()) { printf("  loi.log: %s\n", readFile(r.dir + "/loi.log").c_str()); printf("  rows=%u queued=%zu sdErr=%d meterErr=%d timeValid=%d\n", (unsigned)r.app->rowsLogged(), r.app->queued(), r.app->sdError(), r.app->meterError(), r.app->timeValid()); return; }
  size_t rows = r.dataRows(f[0]);
  CHECK(rows >= 1435 && rows <= 1445, "số dòng ≈ 1440, được %zu", rows);
  CHECK(r.app->rowsLogged() == rows, "đếm dòng khớp file");
  std::string txt = readFile(r.dir + "/" + f[0]);
  CHECK(txt.compare(0, 3, "\xEF\xBB\xBF") == 0, "có BOM UTF-8");
  size_t hdrs = 0, pos = 0;
  while ((pos = txt.find("Thời gian", pos)) != std::string::npos) {
    hdrs++;
    pos++;
  }
  CHECK(hdrs == 1, "đúng một dòng tiêu đề, được %zu", hdrs);
  CHECK(!r.app->sdError() && !r.app->meterError(), "không lỗi");
  CHECK(near(r.app->last().p_kw, r.meter.truthKw, 5e-4, 1e-2), "P cuối khớp đồng hồ giả: %.3f vs %.3f", r.app->last().p_kw, r.meter.truthKw);
  CHECK(r.whiteOn == 0, "đèn flash không sáng khi bình thường");
  CHECK(r.redOn > 0 && r.redOn < r.steps / 10, "đèn đỏ nháy nhẹ (%ld/%ld)", r.redOn, r.steps);
  CHECK(r.app->stats().demandReady(), "đã có demand 15 phút");
  char js[1200];
  size_t n = r.app->liveJson(js, sizeof js);
  CHECK(n > 100 && n < sizeof js, "JSON live dài %zu", n);
  writeFile(r.dir + "/live.json", js);
  std::ostringstream m;
  m << std::fixed << std::setprecision(3);
  m << "rows=" << rows << "\nkwh_delta=" << (r.meter.kwh - 1234.5) << "\nfiles=1\nt_first=" << T_1314
    << "\nt_last=" << (T_1314 + 7200) << "\n";
  r.meta(m.str());
}

static void testNoTime() {
  section("Chưa có giờ lúc khởi động, đặt giờ sau 2 phút (bù giờ cho mẫu đã xếp hàng)");
  Rig r("notime");
  r.start();
  r.run(120);
  CHECK(r.app->rowsLogged() == 0 && r.app->queued() >= 20, "chưa ghi gì, đang xếp hàng %zu", r.app->queued());
  CHECK(!r.app->timeValid(), "chưa có giờ");
  CHECK(strcmp(r.app->statusText(), "Chờ đồng bộ giờ") == 0, "trạng thái chờ giờ: %s", r.app->statusText());
  CHECK(!r.app->setTime(1000.0), "từ chối giờ vô lý");
  CHECK(r.app->setTime(T_1314), "nhận giờ hợp lệ");
  r.run(60);
  size_t rows = r.dataRows("du_lieu_2026-12-25.csv");
  CHECK(rows >= 34 && rows <= 38, "đã bù và ghi %zu dòng", rows);
  CHECK(r.app->queued() == 0, "hàng đợi đã sạch");
  std::vector<std::string> l = splitLines(readFile(r.dir + "/du_lieu_2026-12-25.csv"));
  CHECK(l.size() > 3 && l[1].compare(0, 17, "2026-12-25 13:12:") == 0 && atoi(l[1].substr(17, 2).c_str()) >= 3 &&
            atoi(l[1].substr(17, 2).c_str()) <= 6,
        "dòng đầu mang giờ bù (~13:12:05): %s", l.size() > 1 ? l[1].c_str() : "");
  std::ostringstream m;
  m << std::fixed << std::setprecision(3);
  m << "rows=" << rows << "\nfiles=1\nt_first=" << (T_1314 - 120) << "\nt_last=" << (T_1314 + 60) << "\n";
  r.meta(m.str());
}

static void testMeterDrop() {
  section("Mất kết nối đồng hồ 90 s rồi cắm lại");
  Rig r("meterdrop");
  r.clk.setEpoch(T_1314);
  r.start();
  r.run(300);
  size_t before = r.app->rowsLogged();
  r.meter.connected = false;
  long w0 = r.whiteOn;
  r.run(90);
  CHECK(r.app->meterError(), "báo mất đồng hồ");
  CHECK(strcmp(r.app->statusText(), "Mất kết nối đồng hồ") == 0, "trạng thái: %s", r.app->statusText());
  CHECK(r.whiteOn - w0 > 20, "đèn flash nháy báo lỗi (%ld bước)", r.whiteOn - w0);
  CHECK(r.app->rowsLogged() - before <= 4, "không ghi dòng giả khi mất kết nối: +%u", (unsigned)(r.app->rowsLogged() - before));
  r.meter.connected = true;
  r.run(60);
  CHECK(!r.app->meterError(), "hồi phục");
  CHECK(r.app->rowsLogged() - before >= 8, "tiếp tục ghi sau khi cắm lại");
  CHECK(r.app->stats().gaps() >= 1, "thống kê ghi nhận khoảng trống");
  std::string log = readFile(r.dir + "/loi.log");
  CHECK(log.find("Mất kết nối đồng hồ") != std::string::npos, "loi.log có dòng mất kết nối");
  CHECK(log.find("hoạt động trở lại") != std::string::npos, "loi.log có dòng hồi phục");
  CHECK(log.find("tỉ số CT=80") != std::string::npos, "đọc lại tỉ số CT sau khi hồi phục");
  std::ostringstream m;
  m << std::fixed << std::setprecision(3);
  m << "rows=" << r.app->rowsLogged() << "\nfiles=1\nallow_gap=1\n";
  r.meta(m.str());
}

static void testSdOut() {
  section("Rút thẻ SD 2 phút rồi cắm lại; rút 40 phút làm tràn hàng đợi");
  {
    Rig r("sdout");
    r.clk.setEpoch(T_1314);
    r.start();
    r.run(300);
    uint32_t rows0 = r.app->rowsLogged();
    r.sd.present = false;
    long w0 = r.whiteOn;
    r.run(120);
    CHECK(r.app->sdError(), "báo lỗi thẻ SD");
    CHECK(strcmp(r.app->statusText(), "Lỗi thẻ SD") == 0, "trạng thái: %s", r.app->statusText());
    CHECK(r.whiteOn - w0 > 800 && r.whiteOn - w0 < 1400, "đèn flash nháy nhanh (%ld/2400 bước)", r.whiteOn - w0);
    CHECK(r.app->queued() >= 20, "đang giữ %zu mẫu trong RAM", r.app->queued());
    r.sd.present = true;
    r.run(60);
    CHECK(!r.app->sdError(), "thẻ trở lại");
    CHECK(r.sd.remountCalls >= 1, "đã thử gắn lại thẻ");
    CHECK(r.app->queued() <= 1 && r.app->dropped() == 0, "đã ghi bù hết, không mất mẫu (hàng đợi %zu)", r.app->queued());
    std::vector<std::string> f = r.csvFiles();
    CHECK(r.dataRows(f[0]) == r.app->rowsLogged(), "số dòng khớp");
    CHECK(r.app->rowsLogged() - rows0 >= 34, "ghi bù đủ: +%u", (unsigned)(r.app->rowsLogged() - rows0));
    std::ostringstream m;
  m << std::fixed << std::setprecision(3);
    m << "rows=" << r.app->rowsLogged() << "\nfiles=1\nt_first=" << T_1314 << "\nt_last=" << (T_1314 + 480) << "\n";
    r.meta(m.str());
  }
  {
    Rig r("sdlong");
    r.clk.setEpoch(T_1314);
    r.start();
    r.run(120);
    r.sd.present = false;
    r.run(2400);
    r.sd.present = true;
    r.run(60);
    CHECK(r.app->dropped() > 100, "tràn hàng đợi 300 mẫu: bỏ %u mẫu cũ nhất", (unsigned)r.app->dropped());
    CHECK(r.app->queued() == 0, "ghi hết phần còn giữ");
    uint32_t polls = (uint32_t)((120 + 2400 + 60) / 5);
    CHECK(r.app->rowsLogged() + r.app->dropped() >= polls - 3 && r.app->rowsLogged() + r.app->dropped() <= polls + 3,
          "ghi %u + bỏ %u ≈ %u", (unsigned)r.app->rowsLogged(), (unsigned)r.app->dropped(), (unsigned)polls);
    std::ostringstream m;
  m << std::fixed << std::setprecision(3);
    m << "rows=" << r.app->rowsLogged() << "\nfiles=1\nallow_gap=1\n";
    r.meta(m.str());
  }
}

static void testPowerCut() {
  section("Mất điện giữa lúc ghi, khởi động lại ghi tiếp cùng file");
  Rig r("powercut");
  r.clk.setEpoch(T_1314);
  r.start();
  r.run(600);
  r.sd.cutNext = true;
  r.run(6);
  CHECK(r.app->sdError(), "lần ghi dở bị báo lỗi");
  uint32_t rowsBefore = r.app->rowsLogged();
  // khởi động lại: RAM mất, giờ chưa có, thẻ SD còn nguyên
  r.app.reset();
  r.sd.mounted = true;
  r.clk.timeSet = false;
  r.meter.rx.clear();
  r.start();
  r.run(30);
  CHECK(r.app->rowsLogged() == 0 && r.app->queued() > 0, "chờ giờ sau khi khởi động");
  r.app->setTime(T_1314 + 640);
  r.run(300);
  std::vector<std::string> f = r.csvFiles();
  CHECK(f.size() == 1, "vẫn một file");
  std::string txt = readFile(r.dir + "/" + f[0]);
  size_t hdrs = 0, pos = 0;
  while ((pos = txt.find("Thời gian", pos)) != std::string::npos) {
    hdrs++;
    pos++;
  }
  CHECK(hdrs == 1, "không lặp tiêu đề, được %zu", hdrs);
  std::vector<std::string> l = splitLines(txt);
  int bad = 0;
  for (size_t i = 1; i < l.size(); i++) {
    if (l[i].empty()) continue;
    if (count(l[i].begin(), l[i].end(), ';') < 12) bad++;
  }
  CHECK(bad == 1, "đúng 1 dòng dở dang do mất điện, được %d", bad);
  CHECK(r.dataRows(f[0]) >= rowsBefore + 50, "ghi tiếp được: %zu dòng hợp lệ", r.dataRows(f[0]));
  std::ostringstream m;
  m << std::fixed << std::setprecision(3);
  m << "rows=" << r.dataRows(f[0]) << "\nfiles=1\nallow_bad_line=1\nallow_gap=1\n";
  r.meta(m.str());
}

static void testMidnight() {
  section("Qua nửa đêm: tách file theo ngày");
  Rig r("midnight");
  r.clk.setEpoch(T_2358);
  r.start();
  r.run(300);
  std::vector<std::string> f = r.csvFiles();
  CHECK(f.size() == 2, "hai file ngày, được %zu", f.size());
  if (f.size() == 2) {
    CHECK(f[0] == "du_lieu_2026-12-25.csv" && f[1] == "du_lieu_2026-12-26.csv", "tên file: %s %s", f[0].c_str(), f[1].c_str());
    for (int i = 0; i < 2; i++) {
      std::string t = readFile(r.dir + "/" + f[i]);
      CHECK(t.compare(0, 3, "\xEF\xBB\xBF") == 0 && t.find("Thời gian") == 3, "file %d có tiêu đề", i);
    }
    CHECK(r.dataRows(f[0]) >= 22 && r.dataRows(f[0]) <= 25, "ngày 25 có %zu dòng (2 phút)", r.dataRows(f[0]));
    CHECK(r.dataRows(f[1]) >= 34 && r.dataRows(f[1]) <= 38, "ngày 26 có %zu dòng (3 phút)", r.dataRows(f[1]));
  }
  std::ostringstream m;
  m << std::fixed << std::setprecision(3);
  m << "rows=" << r.app->rowsLogged() << "\nfiles=2\n";
  r.meta(m.str());
}

static void testNoisy() {
  section("Nhiễu đường truyền 2 giờ: 3%% sai CRC, 2%% mất phản hồi");
  Rig r("noisy", logger::Settings(), 42);
  r.clk.setEpoch(T_1314);
  r.meter.crcErrRate = 0.03;
  r.meter.timeoutRate = 0.02;
  r.start();
  r.run(2 * 3600);
  size_t rows = r.dataRows("du_lieu_2026-12-25.csv");
  CHECK(rows >= 1400, "ghi được %zu/1440 dòng dù nhiễu", rows);
  CHECK(r.app->readErrors() < 30, "số lần đọc hỏng sau thử lại: %u", (unsigned)r.app->readErrors());
  CHECK(r.meter.requests > 5000, "đã gửi %u yêu cầu", (unsigned)r.meter.requests);
  std::ostringstream m;
  m << std::fixed << std::setprecision(3);
  m << "rows=" << rows << "\nfiles=1\nallow_gap=1\n";
  r.meta(m.str());
}

static void testThresholdAndLabel() {
  section("Ngưỡng 100 kW, nhãn mốc, chu kỳ 1 s bị nâng lên 2 s");
  logger::Settings s;
  s.thresholdKw = 100;
  s.intervalS = 1;
  Rig r("threshold", s);
  r.clk.setEpoch(T_1314);
  r.start();
  r.run(60);
  size_t rows = r.dataRows("du_lieu_2026-12-25.csv");
  CHECK(rows >= 28 && rows <= 32, "chu kỳ bị nâng lên 2 s: %zu dòng/60 s", rows);
  r.run(1500);
  CHECK(r.app->stats().demandReady(), "đã có demand");
  CHECK(r.app->stats().demandNow() > 100, "demand %.1f > 100", r.app->stats().demandNow());
  CHECK(strcmp(r.app->statusText(), "Vượt ngưỡng công suất") == 0, "trạng thái: %s", r.app->statusText());
  long w0 = r.whiteOn;
  r.run(20);
  CHECK(r.whiteOn - w0 > 150 && r.whiteOn - w0 < 250, "đèn flash nháy chậm 50%%: %ld/400", r.whiteOn - w0);
  uint32_t before = r.app->rowsLogged();
  r.app->markLabel("Giữ nhiệt, 1200 độ; \"ổn định\"");
  r.run(0.1);
  CHECK(r.app->rowsLogged() == before + 1, "nhãn ép đo ngay: +%u", (unsigned)(r.app->rowsLogged() - before));
  r.run(10);
  std::vector<std::string> l = splitLines(readFile(r.dir + "/du_lieu_2026-12-25.csv"));
  int labeled = 0, overFlag = 0, emptyDemand = 0;
  for (size_t i = 1; i < l.size(); i++) {
    std::vector<std::string> c;
    std::string cur;
    for (char ch : l[i]) {
      if (ch == ';') {
        c.push_back(cur);
        cur.clear();
      } else {
        cur += ch;
      }
    }
    c.push_back(cur);
    if (c.size() != 14) continue;
    if (!c[11].empty()) {
      labeled++;
      CHECK(c[11] == "Giữ nhiệt 1200 độ ổn định", "nhãn đã làm sạch: '%s'", c[11].c_str());
    }
    if (c[13] == "1") overFlag++;
    if (c[12].empty()) emptyDemand++;
  }
  CHECK(labeled == 1, "đúng một dòng có nhãn, được %d", labeled);
  CHECK(overFlag > 0, "có dòng cờ vượt ngưỡng");
  CHECK(emptyDemand > 100, "đầu phiên chưa đủ cửa sổ 15 phút nên cột demand để trống (%d)", emptyDemand);
  std::ostringstream m;
  m << std::fixed << std::setprecision(3);
  m << "rows=" << r.dataRows("du_lieu_2026-12-25.csv") << "\nfiles=1\nlabels=Giữ nhiệt 1200 độ ổn định\n";
  r.meta(m.str());
}

static void testExcelStyleAndEcho() {
  section("Kiểu CSV tiếng Anh (',' và '.') và module RS485 có echo, đồng hồ đảo word");
  logger::Settings s;
  s.excelVn = false;
  Rig r("english_echo", s);
  r.clk.setEpoch(T_1314);
  r.meter.echo = true;
  r.meter.swapWords = true;
  r.start();
  r.run(600);
  std::vector<std::string> l = splitLines(readFile(r.dir + "/du_lieu_2026-12-25.csv"));
  CHECK(l.size() > 100, "có dữ liệu");
  CHECK(l[0].find("Thời gian,P (kW)") == 3, "tiêu đề phân cách bằng dấu phẩy");
  CHECK(count(l[5].begin(), l[5].end(), ',') == 13, "dòng dữ liệu có 13 dấu phẩy: %ld", (long)count(l[5].begin(), l[5].end(), ','));
  CHECK(l[5].find('.') != std::string::npos, "thập phân là dấu chấm");
  CHECK(near(r.app->last().p_kw, r.meter.truthKw, 5e-4, 1e-2), "P đúng dù echo+đảo word: %.3f vs %.3f", r.app->last().p_kw, r.meter.truthKw);
  std::ostringstream m;
  m << std::fixed << std::setprecision(3);
  m << "rows=" << r.app->rowsLogged() << "\nfiles=1\n";
  r.meta(m.str());
}

int main() {
  setvbuf(stdout, NULL, _IONBF, 0);
  if (system("mkdir -p build/out") != 0) return 2;
  testGolden();
  testClient();
  testCtChange();
  testSmall();
  testNormal();
  testNoTime();
  testMeterDrop();
  testSdOut();
  testPowerCut();
  testMidnight();
  testNoisy();
  testThresholdAndLabel();
  testExcelStyleAndEcho();
  printf("\n%d phép kiểm, %d lỗi\n", g_checks, g_fail);
  return g_fail ? 1 : 0;
}
