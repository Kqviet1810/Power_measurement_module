// Bộ đo công suất tiêu thụ: ESP32-CAM (đã tháo camera) đọc CHINT DTSU666 qua RS485.
//
//  - Ghi CSV mỗi ngày một file vào thẻ SD (cùng định dạng với app PC, mở được bằng app và Excel)
//  - Xem, cài đặt, đổi WiFi, tải file từ trang web chính qua MQTT (remote_core.h); DevLink nạp firmware từ xa
//  - Trang web trong bộ đo chỉ để nối/đổi WiFi
//  - Đèn báo dùng luôn đèn trên ESP32-CAM: đèn đỏ nhỏ (GPIO33) và đèn flash trắng (GPIO4)
//
// Board trong Arduino IDE: "ESP32 Dev Module" (PSRAM: Disabled, Partition Scheme: Minimal SPIFFS), core esp32 của Espressif 2.0.17 hoặc 3.x.
// Không cần thư viện ngoài. Chi tiết đấu dây và cách dùng: xem ../README.md
#include <Arduino.h>
#include <Preferences.h>
#include <DNSServer.h>
#include <SD_MMC.h>
#include <Update.h>
#include <WebServer.h>
#include <WiFi.h>
#include <esp_ota_ops.h>
#include <esp_system.h>
#include <esp_task_wdt.h>
#include <sys/time.h>
#include <time.h>

#include "dtsu_core.h"
#include "logger_app.h"
#include "mqtt_lite.h"
#include "secure.h"
#include "pages.h"
#include "usb_cmd.h"
#include "remote_core.h"

// Khoá phát triển (nạp firmware từ xa) nằm trong devkey.h, không đưa lên git: tools/dev/devlink.mjs setup
#if defined(__has_include)
#if __has_include("devkey.h")
#include "devkey.h"
#endif
#endif
#ifndef DEV_KEY
#define DEV_KEY ""
#endif

// ------------------------------------------------------------------ cấu hình phần cứng
static const int PIN_RS485_RX = 13;   // chân nhận; nhãn TXD/RXD trên một số module ghi ngược, không đọc được thì đổi chéo hai dây
static const int PIN_RS485_TX = 16;   // chân phát (PSRAM phải tắt)
static const int PIN_FLASH_LED = 4;   // đèn flash trắng
static const int PIN_RED_LED = 33;    // đèn đỏ nhỏ, sáng khi chân ở mức THẤP
static const char* AP_SSID = "BoDoCongSuat";
// Mật khẩu thiết bị: mã hoá số liệu gửi đi, đồng thời là mật khẩu WiFi riêng (tối thiểu 8 ký tự).
// Đặt đơn giản theo yêu cầu người dùng; ai đoán được thì đọc được số liệu, muốn kín hơn hãy đổi ở đây.
static const char* DEVICE_PASS = "12345678";
static const uint32_t WDT_SECONDS = 60;

// ------------------------------------------------------------------ cài đặt lưu trong flash
struct Config {
  logger::Settings s;
  uint32_t baud = 9600;
  String wifiSsid;
  String wifiPass;
  uint8_t broker = 1;  // 0 = tắt, 1 = HiveMQ, 2 = EMQX (máy chủ MQTT công cộng để xem từ xa)
  String devId;        // 8 ký tự ngẫu nhiên, nằm trong mã QR
  String devPass;      // = DEVICE_PASS
};

static const char* const SITE_URL = "https://kqviet1810.github.io/Power_measurement_module/";
static const char* brokerHost(uint8_t b) { return b == 2 ? "broker.emqx.io" : "broker.hivemq.com"; }

static Config cfg;
static Preferences prefs;
static DNSServer dns;
static bool portal = false;  // đang phát WiFi riêng và dẫn mọi địa chỉ về trang Cài đặt
static const char* const FW_VERSION = __DATE__ " " __TIME__;

// Nhật ký gần nhất giữ trong RAM để DevLink đọc từ xa; total là số byte đã ghi từ lúc bật.
static struct {
  char buf[3072];
  uint32_t total = 0;
  void add(const char* s, size_t n) {
    for (size_t i = 0; i < n; i++) buf[total++ % sizeof buf] = s[i];
  }
} logRing;

static void logLine(const char* fmt, ...) __attribute__((format(printf, 1, 2)));
static void logLine(const char* fmt, ...) {
  char line[220];
  va_list a;
  va_start(a, fmt);
  int n = vsnprintf(line, sizeof line - 1, fmt, a);
  va_end(a);
  if (n <= 0) return;
  if (n > (int)sizeof line - 2) n = (int)sizeof line - 2;
  Serial.println(line);
  line[n++] = '\n';
  logRing.add(line, (size_t)n);
}

static void loadConfig() {
  prefs.begin("pwr", true);
  cfg.s.addr = (uint8_t)prefs.getUInt("addr", 1);
  cfg.baud = prefs.getUInt("baud", 9600);
  cfg.s.intervalS = prefs.getUInt("intv", 5);
  cfg.s.thresholdKw = prefs.getFloat("thr", 0);
  cfg.s.demandMin = prefs.getFloat("dmin", 15);
  cfg.s.scaleSecondary = prefs.getBool("ss", true);
  cfg.s.scaleEnergy = prefs.getBool("se", false);
  cfg.s.swapWords = prefs.getBool("sw", false);
  cfg.s.excelVn = prefs.getBool("excel", true);
  cfg.wifiSsid = prefs.getString("wssid", "");
  cfg.wifiPass = prefs.getString("wpass", "");
  cfg.broker = (uint8_t)prefs.getUInt("mq", 1);
  cfg.devId = prefs.getString("devid", "");
  cfg.devPass = DEVICE_PASS;
  prefs.end();
  if (cfg.broker > 2) cfg.broker = 1;
  if (cfg.devId.length() != 8) {  // lần đầu: tạo mã ngẫu nhiên (bỏ các ký tự dễ nhầm 0/O, 1/I)
    static const char alpha[] = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";
    char id[9];
    for (int i = 0; i < 8; i++) id[i] = alpha[esp_random() % 32];
    id[8] = 0;
    cfg.devId = id;
    prefs.begin("pwr", false);
    prefs.putString("devid", cfg.devId);
    prefs.end();
  }
  if (cfg.s.addr < 1 || cfg.s.addr > 247) cfg.s.addr = 1;
  if (cfg.baud != 2400 && cfg.baud != 4800 && cfg.baud != 9600 && cfg.baud != 19200) cfg.baud = 9600;
}

static void saveConfig() {
  prefs.begin("pwr", false);
  prefs.putUInt("addr", cfg.s.addr);
  prefs.putUInt("baud", cfg.baud);
  prefs.putUInt("intv", cfg.s.intervalS);
  prefs.putFloat("thr", cfg.s.thresholdKw);
  prefs.putFloat("dmin", cfg.s.demandMin);
  prefs.putBool("ss", cfg.s.scaleSecondary);
  prefs.putBool("se", cfg.s.scaleEnergy);
  prefs.putBool("sw", cfg.s.swapWords);
  prefs.putBool("excel", cfg.s.excelVn);
  prefs.putString("wssid", cfg.wifiSsid);
  prefs.putString("wpass", cfg.wifiPass);
  prefs.putUInt("mq", cfg.broker);
  prefs.end();
}

// Đổi WiFi an toàn: nhớ mạng cũ; nếu mạng mới không vào được thì startWifi() tự quay về mạng cũ.
static void stageWifi(const char* ssid, const char* pass) {
  String oldSsid = cfg.wifiSsid, oldPass = cfg.wifiPass;
  bool changed = strcmp(cfg.wifiSsid.c_str(), ssid) != 0;
  // để trống mật khẩu khi giữ nguyên tên mạng = giữ mật khẩu cũ
  if (pass[0] || changed) cfg.wifiPass = pass;
  cfg.wifiSsid = ssid;
  prefs.begin("pwr", false);
  if (oldSsid.length() > 0) {
    prefs.putString("ossid", oldSsid);
    prefs.putString("opass", oldPass);
    prefs.putBool("wtry", true);
  }
  prefs.end();
  saveConfig();
}

static void scheduleRestart(uint32_t inMs);

// ------------------------------------------------------------------ giao diện phần cứng cho logic chính
static void rs485Begin();  // định nghĩa sau khi đã có cấu hình (baud)

class SerialLink : public dtsu::ByteLink {
 public:
  void flushRx() override {
    while (Serial2.available()) Serial2.read();
  }
  void write(const uint8_t* d, size_t n) override {
    Serial2.write(d, n);
    Serial2.flush();  // chờ phát xong rồi module tự đảo sang chiều nhận
  }
  int readByte(uint32_t timeoutMs) override {
    uint32_t t0 = millis();
    while (!Serial2.available()) {
      if (millis() - t0 >= timeoutMs) return -1;
      delay(1);
    }
    return Serial2.read();
  }
  void delayMs(uint32_t ms) override { delay(ms); }
  void reset() override { rs485Begin(); }
};

class SdStorage : public logger::Storage {
 public:
  bool mount() {
    // GPIO13 là DAT3 của khe thẻ: SD_MMC 1-bit ép chân này lên mức cao, nên phải gắn lại UART sau khi khởi động thẻ
    SD_MMC.end();
    // 1-bit để không dùng chân GPIO4 (đèn flash) và GPIO12/13.
    mounted_ = SD_MMC.begin("/sdcard", true) && SD_MMC.cardType() != CARD_NONE;
    rs485Begin();
    pinMode(PIN_FLASH_LED, OUTPUT);
    digitalWrite(PIN_FLASH_LED, LOW);
    if (mounted_) refreshFree();
    return mounted_;
  }
  bool ready() override { return mounted_; }
  bool remount() override { return mount(); }
  int32_t size(const char* path) override {
    if (!mounted_) return -1;
    File f = SD_MMC.open(path, FILE_READ);
    if (!f) return -1;
    int32_t n = (int32_t)f.size();
    f.close();
    return n;
  }
  bool append(const char* path, const char* data, size_t n) override {
    if (strcmp(path, "/loi.log") == 0) logRing.add(data, n);
    if (!mounted_) return false;
    File f = SD_MMC.open(path, FILE_APPEND);  // mở-ghi-đóng mỗi lần để mất điện không mất dữ liệu cũ
    if (!f) {
      mounted_ = false;
      return false;
    }
    size_t w = f.write((const uint8_t*)data, n);
    f.close();
    if (w != n) {
      mounted_ = false;
      return false;
    }
    return true;
  }
  int32_t freeMB() override { return freeMb_; }
  void refreshFree() {
    if (!mounted_) {
      freeMb_ = -1;
      return;
    }
    uint64_t t = SD_MMC.totalBytes(), u = SD_MMC.usedBytes();  // chậm với thẻ lớn nên chỉ gọi thưa
    freeMb_ = (int32_t)((t - u) / (1024ULL * 1024ULL));
  }

 private:
  bool mounted_ = false;
  int32_t freeMb_ = -1;
};

class BoardClock : public logger::Clock {
 public:
  uint32_t millis() override { return ::millis(); }
  double epoch() override {
    struct timeval tv;
    gettimeofday(&tv, NULL);
    return (double)tv.tv_sec + (double)tv.tv_usec / 1e6;
  }
  void setEpoch(double e) override {
    struct timeval tv;
    tv.tv_sec = (time_t)e;
    tv.tv_usec = (suseconds_t)((e - floor(e)) * 1e6);
    settimeofday(&tv, NULL);
  }
};

class BoardLeds : public logger::Leds {
 public:
  void white(bool on) override { digitalWrite(PIN_FLASH_LED, on ? HIGH : LOW); }
  void red(bool on) override { digitalWrite(PIN_RED_LED, on ? LOW : HIGH); }
};

static SerialLink rsLink;
static SdStorage sd;
static BoardClock bclock;
static BoardLeds leds;
static logger::PowerLogger* app = NULL;
static WebServer server(80);

static bool ntpStarted = false;
static uint32_t lastWifiTry = 0, lastFreeCheck = 0, lastPrint = 0;
static bool staConfigured = false;

// ------------------------------------------------------------------ trang web
// ------------------------------------------------------------------ gửi số liệu ra ngoài qua MQTT
// ESP32 tự gửi lên máy chủ MQTT công cộng (cổng 1883); trang web trên GitHub Pages nhận qua WebSocket.
class WifiNet : public mqtt::Net {
 public:
  bool open(const char* host, uint16_t port) override {
    c_.stop();
    if (!c_.connect(host, port, 2000)) return false;
    c_.setNoDelay(true);
    return true;
  }
  void close() override { c_.stop(); }
  bool isOpen() override { return c_.connected(); }
  bool write(const uint8_t* d, size_t n) override { return c_.write(d, n) == n; }
  int read() override { return c_.available() ? c_.read() : -1; }

 private:
  WiFiClient c_;
};

static uint32_t restartAt = 0;
static void scheduleRestart(uint32_t inMs) {
  restartAt = millis() + inMs;
  if (restartAt == 0) restartAt = 1;
}

static bool otaActive = false, pendingVerify = false;

// Danh sách mạng 2,4 GHz quanh bộ đo: [{"s":"tên","r":-60},...]
static String scanJson() {
  if (WiFi.status() != WL_CONNECTED) WiFi.disconnect();  // đang cố nối mạng cũ thì không quét được
  int n = WiFi.scanNetworks();
  String out = "[";
  int count = 0;
  for (int i = 0; i < n && count < 15; i++) {
    String name = WiFi.SSID(i);
    if (name.length() == 0) continue;
    char esc[100];
    usbcmd::jsonEscape(name.c_str(), esc, sizeof esc);
    String key = String("{\"s\":\"") + esc + "\",";
    if (out.indexOf(key) >= 0) continue;  // nhiều trạm phát cùng tên: giữ trạm đầu
    out += (count++ ? "," : "") + key + "\"r\":" + String(WiFi.RSSI(i)) + "}";
    esp_task_wdt_reset();
  }
  WiFi.scanDelete();
  return out + "]";
}

static const char* resetReasonText();

class BoardHost : public remote::Host {
 public:
  const char* info(remote::Reply& r) override {
    bool up = WiFi.status() == WL_CONNECTED;
    r.str("fw", FW_VERSION);
    r.str("ssid", cfg.wifiSsid.c_str());
    r.str("ip", up ? WiFi.localIP().toString().c_str() : "");
    r.num("rssi", up ? WiFi.RSSI() : 0);
    r.num("up", millis() / 1000);
    r.num("heap", ESP.getFreeHeap());
    r.str("reset", resetReasonText());
    r.num("meter_ok", app->meterError() ? 0 : 1);
    r.str("meter_err", app->meterError() ? app->lastErrorText() : "");
    r.num("errs", app->readErrors());
    r.num("rows", app->rowsLogged());
    r.num("sd_ok", sd.ready() ? 1 : 0);
    r.num("free_mb", sd.freeMB());
    r.num("pending", pendingVerify ? 1 : 0);
    return NULL;
  }
  const char* getSettings(remote::Reply& r) override {
    r.num("thr", cfg.s.thresholdKw);
    r.num("dmin", cfg.s.demandMin);
    r.num("intv", cfg.s.intervalS);
    r.num("addr", cfg.s.addr);
    r.num("baud", cfg.baud);
    r.num("excel", cfg.s.excelVn);
    r.num("ss", cfg.s.scaleSecondary);
    r.num("se", cfg.s.scaleEnergy);
    r.num("sw", cfg.s.swapWords);
    r.num("mq", cfg.broker);
    return NULL;
  }
  const char* setSettings(const remote::Request& q, remote::Reply&) override {
    double thr = q.num("thr", cfg.s.thresholdKw), dmin = q.num("dmin", cfg.s.demandMin), intv = q.num("intv", cfg.s.intervalS);
    double addr = q.num("addr", cfg.s.addr), baud = q.num("baud", cfg.baud), mqv = q.num("mq", cfg.broker);
    if (!(thr >= 0 && thr <= 1e6 && dmin >= 1 && dmin <= 60 && intv >= 2 && intv <= 3600 && addr >= 1 && addr <= 247))
      return "Giá trị không hợp lệ";
    if (baud != 2400 && baud != 4800 && baud != 9600 && baud != 19200) return "Baud không hợp lệ";
    if (mqv != 1 && mqv != 2) return "Không được tắt xem từ xa khi đang chỉnh từ xa";
    cfg.s.thresholdKw = (float)thr;
    cfg.s.demandMin = (float)dmin;
    cfg.s.intervalS = (uint32_t)intv;
    cfg.s.addr = (uint8_t)addr;
    cfg.baud = (uint32_t)baud;
    cfg.broker = (uint8_t)mqv;
    cfg.s.excelVn = q.num("excel", cfg.s.excelVn) != 0;
    cfg.s.scaleSecondary = q.num("ss", cfg.s.scaleSecondary) != 0;
    cfg.s.scaleEnergy = q.num("se", cfg.s.scaleEnergy) != 0;
    cfg.s.swapWords = q.num("sw", cfg.s.swapWords) != 0;
    saveConfig();
    scheduleRestart(1500);
    return NULL;
  }
  const char* scan(remote::Reply& r) override {
    String list = scanJson();
    r.raw(",\"nets\":");
    r.raw(list.c_str());
    return NULL;
  }
  const char* setWifi(const remote::Request& q, remote::Reply&) override {
    char ssid[33] = "", pass[64] = "";
    if (!q.get("ssid", ssid, sizeof ssid) || !ssid[0]) return "Tên WiFi không hợp lệ";
    if (q.has("pass") && !q.get("pass", pass, sizeof pass)) return "Mật khẩu WiFi quá dài";
    if (pass[0] && strlen(pass) < 8) return "Mật khẩu WiFi phải từ 8 ký tự";
    stageWifi(ssid, pass);
    scheduleRestart(1500);
    return NULL;
  }
  const char* restart(remote::Reply&) override {
    scheduleRestart(1000);
    return NULL;
  }
  const char* setTime(double epoch, remote::Reply&) override { return app->setTime(epoch) ? NULL : "Giờ không hợp lệ"; }
  const char* listFiles(remote::Reply& r) override {
    if (!sd.ready()) return "Thẻ SD chưa sẵn sàng";
    File root = SD_MMC.open("/");
    for (File f = root.openNextFile(); f; f = root.openNextFile()) {
      String n = f.name();
      int sl = n.lastIndexOf('/');
      if (sl >= 0) n = n.substring(sl + 1);
      if (!f.isDirectory() && dtsu::isSafeDownloadName(n.c_str())) {
        char line[80];
        int w = snprintf(line, sizeof line, "%s %u\n", n.c_str(), (unsigned)f.size());
        if (w > 0 && r.binLen + (size_t)w <= r.binCap) {
          memcpy(r.bin + r.binLen, line, (size_t)w);
          r.binLen += (size_t)w;
        }
      }
      f.close();
      esp_task_wdt_reset();
    }
    root.close();
    return NULL;
  }
  const char* readFile(const char* name, uint32_t off, size_t len, remote::Reply& r) override {
    if (!dtsu::isSafeDownloadName(name)) return "Tên file không hợp lệ";
    if (!sd.ready()) return "Thẻ SD chưa sẵn sàng";
    String path = String("/") + name;
    File f = SD_MMC.open(path.c_str(), FILE_READ);
    if (!f) return "Không có file";
    r.num("size", f.size());
    if (off < f.size() && f.seek(off)) r.binLen = f.read(r.bin, len < r.binCap ? len : r.binCap);
    f.close();
    return NULL;
  }
  const char* readLog(uint32_t from, remote::Reply& r) override {
    uint32_t oldest = logRing.total > sizeof logRing.buf ? logRing.total - (uint32_t)sizeof logRing.buf : 0;
    if (from < oldest || from > logRing.total) from = oldest;
    while (from < logRing.total && r.binLen < r.binCap) r.bin[r.binLen++] = (uint8_t)logRing.buf[from++ % sizeof logRing.buf];
    r.num("next", from);
    return NULL;
  }
  const char* rs485(const uint8_t* tx, size_t n, remote::Reply& r) override {
    rsLink.flushRx();
    if (n) rsLink.write(tx, n);
    for (int c = rsLink.readByte(500); c >= 0 && r.binLen < 256; c = rsLink.readByte(50)) r.bin[r.binLen++] = (uint8_t)c;
    return NULL;
  }
  const char* removeFile(const char* name, remote::Reply&) override {
    if (!dtsu::isSafeDownloadName(name)) return "Tên file không hợp lệ";
    String path = String("/") + name;
    return sd.ready() && SD_MMC.remove(path.c_str()) ? NULL : "Không xoá được";
  }
  const char* otaBegin(uint32_t size, const char* md5, remote::Reply&) override {
    if (otaActive) Update.abort();
    otaActive = false;
    if (!Update.begin(size)) return Update.errorString();
    Update.setMD5(md5);
    otaActive = true;
    logLine("Bắt đầu nạp firmware %u byte", (unsigned)size);
    return NULL;
  }
  const char* otaData(uint32_t off, const uint8_t* d, size_t n, remote::Reply& r) override {
    if (!otaActive) return "Chưa bắt đầu nạp";
    if (off == Update.progress()) {
      if (Update.write(const_cast<uint8_t*>(d), n) != n) {
        otaActive = false;
        return Update.errorString();
      }
    }  // khối gửi lại do mất trả lời: chỉ báo vị trí đang chờ
    r.num("next", Update.progress());
    return NULL;
  }
  const char* otaEnd(remote::Reply&) override {
    if (!otaActive) return "Chưa bắt đầu nạp";
    otaActive = false;
    if (!Update.end()) return Update.errorString();
    logLine("Nạp xong, khởi động vào bản mới");
    scheduleRestart(1500);
    return NULL;
  }
  const char* otaConfirm(remote::Reply&) override {
    if (pendingVerify && esp_ota_mark_app_valid_cancel_rollback() != ESP_OK) return "Không xác nhận được";
    pendingVerify = false;
    logLine("Đã xác nhận giữ bản đang chạy");
    return NULL;
  }
  uint32_t random32() override { return esp_random(); }
};

static BoardHost boardHost;
static remote::Server rpc(boardHost);
static void sendRes(const uint8_t* d, size_t n);

class CmdHandler : public mqtt::Handler {
 public:
  void onMessage(const char*, const uint8_t* p, size_t n) override {
    static uint8_t out[remote::MAX_PACKET];
    size_t m = rpc.handle(p, n, out, sizeof out);
    if (m) sendRes(out, m);
  }
};

static WifiNet wnet;
static CmdHandler cmdHandler;
static mqtt::Client mq(wnet, cmdHandler);
static char topicLive[40], topicOnline[40], topicReq[40], topicRes[40];
static bool mqttOn = false;
static uint32_t lastMqttPub = 0;
static void sendRes(const uint8_t* d, size_t n) { mq.publishBytes(topicRes, d, n, false, millis()); }

static String remoteLink() { return String(SITE_URL) + "#id=" + cfg.devId + (cfg.broker == 2 ? "&b=emqx" : ""); }
static String prettyId() { return cfg.devId.substring(0, 4) + "-" + cfg.devId.substring(4); }

static void setupMqtt() {
  if (cfg.broker == 0 || !staConfigured) return;
  snprintf(topicLive, sizeof topicLive, "vtb669/%s/live", cfg.devId.c_str());
  snprintf(topicOnline, sizeof topicOnline, "vtb669/%s/online", cfg.devId.c_str());
  snprintf(topicReq, sizeof topicReq, "vtb669/%s/req", cfg.devId.c_str());
  snprintf(topicRes, sizeof topicRes, "vtb669/%s/res", cfg.devId.c_str());
  char cid[24];
  snprintf(cid, sizeof cid, "vtb669-%s", cfg.devId.c_str());
  rpc.begin(cfg.devId.c_str(), cfg.devPass.c_str(), DEV_KEY);
  mq.config(brokerHost(cfg.broker), 1883, cid, topicOnline, topicReq);
  mqttOn = true;
}

static void mqttPump() {
  if (!mqttOn || WiFi.status() != WL_CONNECTED) return;
  uint32_t now = millis();
  mq.loop(now);
  if (mq.connected() && now - lastMqttPub >= 3000) {
    lastMqttPub = now;
    char buf[1100];
    size_t len = app->liveJson(buf, sizeof buf);
    if (len && len < sizeof buf) {
      static uint8_t sealed[sizeof buf + secure::OVERHEAD];
      uint8_t nonce[secure::NONCE_LEN];
      for (size_t i = 0; i < sizeof nonce; i++) nonce[i] = (uint8_t)esp_random();
      size_t m = secure::seal(rpc.userKeys(), nonce, buf, len, sealed, sizeof sealed);
      if (m) mq.publishBytes(topicLive, sealed, m, true, now);
    }
  }
}

static void sendText(int code, const char* text) { server.send(code, "text/plain; charset=utf-8", text); }

static void handleLive() {
  char buf[1100];
  size_t n = app->liveJson(buf, sizeof buf);
  server.sendHeader("Cache-Control", "no-store");
  server.sendHeader("Access-Control-Allow-Origin", "*");  // cho trang xem tĩnh (file://) gọi vào
  server.send(200, "application/json; charset=utf-8", n ? buf : "{}");
}

static void handleSetTime() {
  double e = server.arg("epoch").toDouble();
  if (app->setTime(e)) sendText(200, "Đã đặt giờ");
  else sendText(400, "Giờ không hợp lệ");
}

static String htmlEscape(const String& s) {
  String o;
  for (size_t i = 0; i < s.length(); i++) {
    char c = s[i];
    if (c == '&') o += "&amp;";
    else if (c == '<') o += "&lt;";
    else if (c == '>') o += "&gt;";
    else if (c == '"') o += "&quot;";
    else o += c;
  }
  return o;
}

static void handleConfigGet() {
  String h(PAGE_CONFIG);
  h.replace("@@ID@@", prettyId());
  h.replace("@@LINK@@", remoteLink());
  h.replace("@@SSID@@", htmlEscape(cfg.wifiSsid));  // thay sau cùng: tên mạng là dữ liệu của người dùng
  server.send(200, "text/html; charset=utf-8", h);
}

// danh sách mạng cho trang WiFi
static void handleScan() {
  String out = scanJson();
  lastWifiTry = millis();
  server.sendHeader("Cache-Control", "no-store");
  server.send(200, "application/json; charset=utf-8", out);
}

static void handleConfigPost() {
  String ssid = server.arg("wssid"), pass = server.arg("wpass");
  if (ssid.length() == 0 || ssid.length() > 32 || pass.length() > 63) return sendText(400, "Tên hoặc mật khẩu WiFi không hợp lệ");
  stageWifi(ssid.c_str(), pass.c_str());
  String page(PAGE_SAVED);
  page.replace("@@LINK@@", remoteLink());
  page.replace("@@SSID@@", htmlEscape(cfg.wifiSsid));
  server.send(200, "text/html; charset=utf-8", page);
  scheduleRestart(1500);
}

static void setupWeb() {
  server.on("/", HTTP_GET, handleConfigGet);
  server.on("/api/live", HTTP_GET, handleLive);
  server.on("/api/scan", HTTP_GET, handleScan);
  server.on("/settime", HTTP_POST, handleSetTime);
  server.on("/config", HTTP_GET, handleConfigGet);
  server.on("/config", HTTP_POST, handleConfigPost);
  // đang phát WiFi riêng: mọi địa chỉ lạ (kể cả phép thử Internet của điện thoại) đều dẫn về trang Cài đặt,
  // nhờ vậy điện thoại tự bật trang này lên sau khi nối WiFi
  server.onNotFound([]() {
    if (!portal) return sendText(404, "Không tìm thấy");
    server.sendHeader("Location", "http://192.168.4.1/config", true);
    server.send(302, "text/plain", "");
  });
  server.begin();
}

// ------------------------------------------------------------------ WiFi, giờ, watchdog
static void startNtp() {
  configTime(0, 0, "pool.ntp.org", "time.google.com", "vn.pool.ntp.org");  // múi giờ do logic chính cộng (UTC+7)
  ntpStarted = true;
}

// Chờ tối đa 20 giây; vẫn đo trong lúc chờ.
static bool joinWifi() {
  WiFi.begin(cfg.wifiSsid.c_str(), cfg.wifiPass.c_str());
  uint32_t t0 = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - t0 < 20000) {
    delay(100);
    app->tick();
    esp_task_wdt_reset();
  }
  return WiFi.status() == WL_CONNECTED;
}

static void startWifi() {
  WiFi.persistent(false);
  WiFi.setHostname("vtb669-power");
  staConfigured = cfg.wifiSsid.length() > 0;
  if (staConfigured) {
    WiFi.mode(WIFI_STA);
    bool ok = joinWifi();
    prefs.begin("pwr", true);
    bool trying = prefs.getBool("wtry", false);
    String oldSsid = prefs.getString("ossid", ""), oldPass = prefs.getString("opass", "");
    prefs.end();
    if (trying) {
      if (!ok && oldSsid.length() > 0) {
        logLine("Không vào được WiFi mới, quay về mạng cũ");
        cfg.wifiSsid = oldSsid;
        cfg.wifiPass = oldPass;
        saveConfig();
        WiFi.disconnect();
        joinWifi();
      }
      prefs.begin("pwr", false);
      prefs.putBool("wtry", false);
      prefs.end();
    }
  }
  if (staConfigured && WiFi.status() == WL_CONNECTED) {
    startNtp();
    logLine("WiFi: %s", WiFi.localIP().toString().c_str());
  } else {
    if (staConfigured) WiFi.disconnect();  // đang nối dở thì không đổi được cấu hình; 30 giây sau thử lại
    WiFi.mode(staConfigured ? WIFI_AP_STA : WIFI_AP);
    WiFi.softAP(AP_SSID, cfg.devPass.c_str());
    portal = dns.start(53, "*", WiFi.softAPIP());
    lastWifiTry = millis();
    logLine("WiFi riêng '%s', mở http://%s/", AP_SSID, WiFi.softAPIP().toString().c_str());
  }
}

static void wifiMaintain() {
  if (!staConfigured) return;
  uint32_t now = millis();
  if (WiFi.status() == WL_CONNECTED) {
    if (!ntpStarted) startNtp();
  } else if (now - lastWifiTry > 30000 && !(portal && WiFi.softAPgetStationNum())) {  // đừng làm chập chờn khi có người đang cài
    lastWifiTry = now;
    WiFi.reconnect();
  }
}

static void startWatchdog() {
#if defined(ESP_ARDUINO_VERSION_MAJOR) && ESP_ARDUINO_VERSION_MAJOR >= 3
  esp_task_wdt_config_t c;
  c.timeout_ms = WDT_SECONDS * 1000;
  c.idle_core_mask = 0;
  c.trigger_panic = true;
  if (esp_task_wdt_init(&c) == ESP_ERR_INVALID_STATE) esp_task_wdt_reconfigure(&c);
#else
  esp_task_wdt_init(WDT_SECONDS, true);
#endif
  esp_task_wdt_add(NULL);
}

static const char* resetReasonText() {
  switch (esp_reset_reason()) {
    case ESP_RST_POWERON: return "bật nguồn";
    case ESP_RST_SW: return "khởi động lại bằng phần mềm";
    case ESP_RST_PANIC: return "lỗi chương trình";
    case ESP_RST_INT_WDT:
    case ESP_RST_TASK_WDT:
    case ESP_RST_WDT: return "watchdog";
    case ESP_RST_BROWNOUT: return "sụt áp nguồn";
    case ESP_RST_EXT: return "nút reset";
    default: return "khác";
  }
}

// Sau khi nạp từ xa, bản mới phải được DevLink xác nhận; không thì quay về bản cũ (cũng tự quay về nếu nó treo).
extern "C" bool verifyRollbackLater() { return true; }
static const uint32_t CONFIRM_WITHIN_MS = 600000;

// ------------------------------------------------------------------ setup / loop
// ------------------------------------------------------------------ cổng USB (Serial): trang web đọc qua Web Serial
// Mỗi 2 giây gửi một dòng "@LIVE {json}"; nhận lệnh "@MARK tên mốc" từ trang web.
static void usbSendNet() {
  bool up = staConfigured && WiFi.status() == WL_CONNECTED;
  char ssid[100];
  usbcmd::jsonEscape(cfg.wifiSsid.c_str(), ssid, sizeof ssid);
  Serial.printf("@NET {\"id\":\"%s\",\"broker\":%u,\"ssid\":\"%s\",\"connected\":%d,\"ip\":\"%s\",\"ap\":\"%s\",\"pass\":\"%s\"}\n", cfg.devId.c_str(),
                (unsigned)cfg.broker, ssid, up ? 1 : 0, up ? WiFi.localIP().toString().c_str() : "", AP_SSID, cfg.devPass.c_str());
}

static void usbCommand(const char* line) {
  if (strncmp(line, "@MARK ", 6) == 0 && line[6]) {
    app->markLabel(line + 6);
  } else if (strcmp(line, "@INFO") == 0) {
    usbSendNet();
  } else if (strncmp(line, "@WIFI ", 6) == 0) {
    char ssid[33], pass[64];
    if (!usbcmd::parseWifi(line + 6, ssid, pass)) {
      Serial.println("@WIFIERR Tên hoặc mật khẩu WiFi không hợp lệ");
      return;
    }
    stageWifi(ssid, pass);
    Serial.println("@WIFIOK");
    scheduleRestart(800);
  }
}

static void usbPump(uint32_t now) {
  static uint32_t lastLive = 0;
  static char cmd[220];
  static size_t cn = 0;
  while (Serial.available()) {
    int c = Serial.read();
    if (c < 0) break;
    if (c == '\n' || c == '\r') {
      cmd[cn] = 0;
      usbCommand(cmd);
      cn = 0;
    } else if (cn < sizeof cmd - 1) {
      cmd[cn++] = (char)c;
    }
  }
  if (now - lastLive >= 2000) {
    lastLive = now;
    char buf[1100];
    if (app->liveJson(buf, sizeof buf)) {
      Serial.print("@LIVE ");
      Serial.println(buf);
    }
  }
}

static void rs485Begin() {
  Serial2.end();
  Serial2.setRxBufferSize(256);
  Serial2.begin(cfg.baud, SERIAL_8N1, PIN_RS485_RX, PIN_RS485_TX);
}

void setup() {
  Serial.begin(115200);
  pinMode(PIN_FLASH_LED, OUTPUT);
  pinMode(PIN_RED_LED, OUTPUT);
  digitalWrite(PIN_FLASH_LED, LOW);
  digitalWrite(PIN_RED_LED, HIGH);
  // tự kiểm tra đèn khi bật nguồn: đèn flash sáng ngắn, đèn đỏ nháy 3 lần
  digitalWrite(PIN_FLASH_LED, HIGH);
  delay(150);
  digitalWrite(PIN_FLASH_LED, LOW);
  for (int i = 0; i < 3; i++) {
    digitalWrite(PIN_RED_LED, LOW);
    delay(100);
    digitalWrite(PIN_RED_LED, HIGH);
    delay(100);
  }

  loadConfig();
  sd.mount();
  logLine("Thẻ SD: %s", sd.ready() ? "sẵn sàng" : "KHÔNG DÙNG ĐƯỢC (cần thẻ FAT32)");

  app = new logger::PowerLogger(rsLink, sd, bclock, leds, cfg.s);
  startWatchdog();
  app->begin(resetReasonText());
  esp_ota_img_states_t st;
  pendingVerify = esp_ota_get_state_partition(esp_ota_get_running_partition(), &st) == ESP_OK && st == ESP_OTA_IMG_PENDING_VERIFY;
  logLine("Bản %s, khởi động: %s%s", FW_VERSION, resetReasonText(), pendingVerify ? " (chờ xác nhận)" : "");
  startWifi();
  setupWeb();
  setupMqtt();
  logLine("Mã thiết bị: %s  (xem từ xa: %s)", prettyId().c_str(), remoteLink().c_str());
  Serial.printf("Mật khẩu thiết bị (in dưới mã QR, cũng là mật khẩu WiFi %s): %s\n", AP_SSID, cfg.devPass.c_str());
  Serial.println("Sẵn sàng.");
}

void loop() {
  esp_task_wdt_reset();
  app->tick();
  if (portal) dns.processNextRequest();
  server.handleClient();
  wifiMaintain();
  mqttPump();

  uint32_t now = millis();
  if (now - lastFreeCheck > 300000) {  // 5 phút cập nhật dung lượng trống
    lastFreeCheck = now;
    if (sd.ready()) sd.refreshFree();
  }
  if (now - lastPrint > 10000) {
    lastPrint = now;
    const dtsu::Snapshot& s = app->last();
    logLine("%s | P=%.2f kW  I=%.1f/%.1f/%.1f A  U=%.0f/%.0f/%.0f V  kWh=%.1f | dòng=%u lỗi=%u", app->statusText(),
                  s.p_kw, s.ia, s.ib, s.ic, s.ua, s.ub, s.uc, s.kwh, (unsigned)app->rowsLogged(), (unsigned)app->readErrors());
  }
  usbPump(now);
  if (app->needsRestart() && !restartAt && !otaActive) {
    logLine("Đồng hồ lỗi quá 10 phút, khởi động lại bộ đo");
    scheduleRestart(500);
  }
  if (pendingVerify && now > CONFIRM_WITHIN_MS) esp_ota_mark_app_invalid_rollback_and_reboot();
  if (restartAt && (int32_t)(now - restartAt) >= 0) ESP.restart();
  delay(2);
}
