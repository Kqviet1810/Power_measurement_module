// Bộ đo công suất tiêu thụ: ESP32-CAM (đã tháo camera) đọc CHINT DTSU666 qua RS485.
//
//  - Ghi CSV mỗi ngày một file vào thẻ SD (cùng định dạng với app PC, mở được bằng app và Excel)
//  - Trang web trên ESP32 để xem trực tiếp, đánh dấu mốc giai đoạn, tải file, đổi cài đặt
//  - Đèn báo dùng luôn đèn trên ESP32-CAM: đèn đỏ nhỏ (GPIO33) và đèn flash trắng (GPIO4)
//
// Board trong Arduino IDE: "ESP32 Dev Module" (PSRAM: Disabled), core esp32 của Espressif 2.0.17 hoặc 3.x.
// Không cần thư viện ngoài. Chi tiết đấu dây và cách dùng: xem ../README.md
#include <Arduino.h>
#include <Preferences.h>
#include <SD_MMC.h>
#include <WebServer.h>
#include <WiFi.h>
#include <esp_system.h>
#include <esp_task_wdt.h>
#include <sys/time.h>
#include <time.h>

#include "dtsu_core.h"
#include "logger_app.h"
#include "mqtt_lite.h"
#include "secure.h"
#include "usb_cmd.h"
#include "qr_js.h"

// ------------------------------------------------------------------ cấu hình phần cứng
static const int PIN_RS485_RX = 13;   // chân nhận; nhãn TXD/RXD trên một số module ghi ngược, không đọc được thì đổi chéo hai dây
static const int PIN_RS485_TX = 16;   // chân phát (PSRAM phải tắt)
static const int PIN_FLASH_LED = 4;   // đèn flash trắng
static const int PIN_RED_LED = 33;    // đèn đỏ nhỏ, sáng khi chân ở mức THẤP
static const char* AP_SSID = "BoDoCongSuat";
// mật khẩu WiFi riêng = mật khẩu thiết bị, mỗi bộ một mật khẩu (xem cfg.devPass)
static const uint32_t WDT_SECONDS = 60;

// ------------------------------------------------------------------ cài đặt lưu trong flash
struct Config {
  logger::Settings s;
  uint32_t baud = 9600;
  String wifiSsid;
  String wifiPass;
  uint8_t broker = 1;  // 0 = tắt, 1 = HiveMQ, 2 = EMQX (máy chủ MQTT công cộng để xem từ xa)
  String devId;        // 8 ký tự ngẫu nhiên, nằm trong mã QR
  String devPass;      // 10 ký tự ngẫu nhiên, in dưới mã QR: mã hoá số liệu gửi đi và làm mật khẩu WiFi riêng
};

static const char* const SITE_URL = "https://kqviet1810.github.io/Power_measurement_module/";
static const char* brokerHost(uint8_t b) { return b == 2 ? "broker.emqx.io" : "broker.hivemq.com"; }

static Config cfg;
static Preferences prefs;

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
  cfg.devPass = prefs.getString("dpass", "");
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
  if (cfg.devPass.length() != 10) {
    WiFi.mode(WIFI_STA);  // bật sóng trước để bộ sinh số ngẫu nhiên của chip có nhiễu thật
    static const char alpha[] = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";
    char pw[11];
    for (int i = 0; i < 10; i++) pw[i] = alpha[esp_random() % 32];
    pw[10] = 0;
    cfg.devPass = pw;
    prefs.begin("pwr", false);
    prefs.putString("dpass", cfg.devPass);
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

// ------------------------------------------------------------------ giao diện phần cứng cho logic chính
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
};

static void rs485Begin();  // định nghĩa sau khi đã có cấu hình (baud)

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
static uint32_t lastWifiTry = 0, lastFreeCheck = 0, lastPrint = 0, restartAt = 0;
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

class CmdHandler : public mqtt::Handler {
 public:
  void onMessage(const char*, const uint8_t* p, size_t n) override {
    if (n > 6 && memcmp(p, "mark:", 5) == 0) {
      char t[48];
      size_t m = n - 5 < sizeof t - 1 ? n - 5 : sizeof t - 1;
      memcpy(t, p + 5, m);
      t[m] = 0;
      app->markLabel(t);
    }
  }
};

static WifiNet wnet;
static CmdHandler cmdHandler;
static mqtt::Client mq(wnet, cmdHandler);
static char topicLive[40], topicOnline[40], topicCmd[40];
static bool mqttOn = false;
static secure::Keys mqttKeys;
static uint32_t lastMqttPub = 0;

static String remoteLink() { return String(SITE_URL) + "#id=" + cfg.devId + (cfg.broker == 2 ? "&b=emqx" : ""); }
static String prettyId() { return cfg.devId.substring(0, 4) + "-" + cfg.devId.substring(4); }

static void setupMqtt() {
  if (cfg.broker == 0 || !staConfigured) return;
  snprintf(topicLive, sizeof topicLive, "vtb669/%s/live", cfg.devId.c_str());
  snprintf(topicOnline, sizeof topicOnline, "vtb669/%s/online", cfg.devId.c_str());
  snprintf(topicCmd, sizeof topicCmd, "vtb669/%s/cmd", cfg.devId.c_str());
  char cid[24];
  snprintf(cid, sizeof cid, "vtb669-%s", cfg.devId.c_str());
  secure::derive(cfg.devId.c_str(), cfg.devPass.c_str(), mqttKeys);
  mq.config(brokerHost(cfg.broker), 1883, cid, topicOnline, topicCmd);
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
      size_t m = secure::seal(mqttKeys, nonce, buf, len, sealed, sizeof sealed);
      if (m) mq.publishBytes(topicLive, sealed, m, true, now);
    }
  }
}

static const char PAGE_HOME[] = R"HTML(<!doctype html><html lang="vi"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Bộ đo công suất tiêu thụ</title>
<style>
body{font-family:system-ui,sans-serif;margin:0;background:#f4f5f7;color:#1c1f24}
@media(prefers-color-scheme:dark){body{background:#15171a;color:#e6e8eb}.c{background:#20242a!important}}
header{padding:14px 16px;font-weight:600}#msg{padding:10px 16px;font-weight:600}
.ok{background:#d9f2e3;color:#0b5b2b}.bad{background:#fbdcdc;color:#8a1111}
.big{font-size:56px;font-weight:700;padding:8px 16px 0}.big small{font-size:20px;font-weight:400}
.g{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:10px;padding:12px 16px}
.c{background:#fff;border-radius:10px;padding:10px 12px}.c b{display:block;font-size:20px}.c span{font-size:12px;opacity:.7}
.row{padding:6px 16px;display:flex;gap:8px;flex-wrap:wrap}
input,button{font-size:16px;padding:10px 12px;border-radius:8px;border:1px solid #9994}button{background:#1f6feb;color:#fff;border:0}
a{color:#1f6feb}
</style></head><body>
<header>Bộ đo công suất tiêu thụ <span id="time" style="font-weight:400;opacity:.7"></span></header>
<div id="msg" class="bad">Đang kết nối...</div>
<div class="row">Mã thiết bị: <b>@@ID@@</b> &nbsp;<a href="@@LINK@@">Xem từ xa</a></div>
<div class="row" style="flex-direction:column;align-items:flex-start;gap:6px"><canvas id="qr" width="1" height="1" style="width:190px;height:190px;image-rendering:pixelated;border-radius:8px"></canvas>
<small>Quét mã QR bằng camera điện thoại (máy khác) để xem từ xa. Cần có Internet. Muốn xem còn phải nhập mật khẩu thiết bị in trên nhãn.</small></div>
<div class="big"><span id="p">--</span> <small>kW</small></div>
<div class="g">
<div class="c"><span>Trung bình 15 phút</span><b id="avg">--</b></div>
<div class="c"><span>Điện năng đồng hồ (kWh)</span><b id="kwh">--</b></div>
<div class="c"><span>Dòng Ia / Ib / Ic (A)</span><b id="i">--</b></div>
<div class="c"><span>Điện áp Ua / Ub / Uc (V)</span><b id="u">--</b></div>
<div class="c"><span>PF / Tần số (Hz)</span><b id="pf">--</b></div>
<div class="c"><span>Đỉnh từ lúc bật (kW)</span><b id="peak">--</b></div>
<div class="c"><span>Số dòng đã ghi / lỗi đọc</span><b id="rows">--</b></div>
<div class="c"><span>Thẻ SD trống (MB)</span><b id="free">--</b></div>
</div>
<div class="row"><input id="lab" maxlength="30" placeholder="Tên mốc, ví dụ: Giữ nhiệt 1200"><button onclick="mark()">Đánh dấu mốc</button></div>
<div class="row"><button onclick="setTime()">Đặt giờ theo điện thoại/máy tính</button></div>
<div class="row"><a href="/files">Tải dữ liệu</a> &nbsp; <a href="/config">Cài đặt</a></div>
<script>@@QRJS@@
try{QR.draw(document.getElementById("qr"),"@@LINK@@",8)}catch(e){}
const $=id=>document.getElementById(id),f=(v,d)=>Number(v).toFixed(d);
async function tick(){try{const j=await (await fetch('/api/live',{cache:'no-store'})).json();
$('p').textContent=j.have?f(j.p,1):'--';$('avg').textContent=j.avg_ready?f(j.avg,1)+' kW':'chưa đủ 15 phút';
$('kwh').textContent=j.have?f(j.kwh,1):'--';$('i').textContent=f(j.ia,0)+' / '+f(j.ib,0)+' / '+f(j.ic,0);
$('u').textContent=f(j.ua,0)+' / '+f(j.ub,0)+' / '+f(j.uc,0);$('pf').textContent=f(j.pf,2)+' / '+f(j.hz,2);
$('peak').textContent=f(j.peak,1);$('rows').textContent=j.rows+' / '+j.errs;$('free').textContent=j.free_mb<0?'--':j.free_mb;
$('time').textContent=j.time||'(chưa có giờ)';$('msg').textContent=j.msg+(j.queued?' - đang giữ '+j.queued+' mẫu chờ ghi':'');
$('msg').className=(j.meter_ok&&j.sd_ok&&!j.over)?'ok':'bad';}
catch(e){$('msg').textContent='Mất kết nối tới thiết bị';$('msg').className='bad'}}
const post=(u,b)=>fetch(u,{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded'},body:b}).then(r=>r.text());
function setTime(){post('/settime','epoch='+Math.floor(Date.now()/1000)).then(t=>{alert(t);tick()})}
function mark(){const t=$('lab').value.trim();if(!t)return;post('/mark','text='+encodeURIComponent(t)).then(t=>{alert(t);$('lab').value='';tick()})}
setInterval(tick,2000);tick();
</script></body></html>)HTML";

static void sendText(int code, const char* text) { server.send(code, "text/plain; charset=utf-8", text); }

static void handleLive() {
  char buf[1100];
  size_t n = app->liveJson(buf, sizeof buf);
  server.sendHeader("Cache-Control", "no-store");
  server.sendHeader("Access-Control-Allow-Origin", "*");  // cho trang xem tĩnh (file://) gọi vào
  server.send(200, "application/json; charset=utf-8", n ? buf : "{}");
}

static void handleMark() {
  String t = server.arg("text");
  if (t.length() == 0) return sendText(400, "Thiếu tên mốc");
  app->markLabel(t.c_str());
  sendText(200, "Đã gắn mốc vào dòng dữ liệu kế tiếp");
}

static void handleSetTime() {
  double e = server.arg("epoch").toDouble();
  if (app->setTime(e)) sendText(200, "Đã đặt giờ");
  else sendText(400, "Giờ không hợp lệ");
}

static void handleFiles() {
  server.setContentLength(CONTENT_LENGTH_UNKNOWN);
  server.send(200, "text/html; charset=utf-8", "");
  server.sendContent(
      "<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
      "<body style='font-family:system-ui;padding:16px'><h3>Dữ liệu trên thẻ SD</h3><ul>");
  if (!sd.ready()) {
    server.sendContent("<li>Thẻ SD chưa sẵn sàng</li>");
  } else {
    File root = SD_MMC.open("/");
    for (File f = root.openNextFile(); f; f = root.openNextFile()) {
      String n = f.name();
      int sl = n.lastIndexOf('/');
      if (sl >= 0) n = n.substring(sl + 1);
      if (!f.isDirectory() && dtsu::isSafeDownloadName(n.c_str()))
        server.sendContent("<li><a href=\"/download?f=" + n + "\">" + n + "</a> " + String((uint32_t)(f.size() / 1024)) +
                           " KB</li>");
      f.close();
      esp_task_wdt_reset();
    }
    root.close();
  }
  server.sendContent("</ul><a href=/>Quay lại</a></body>");
  server.sendContent("");
}

static void handleDownload() {
  String n = server.arg("f");
  if (!dtsu::isSafeDownloadName(n.c_str())) return sendText(400, "Tên file không hợp lệ");
  if (!sd.ready()) return sendText(503, "Thẻ SD chưa sẵn sàng");
  String path = "/" + n;
  File f = SD_MMC.open(path.c_str(), FILE_READ);
  if (!f) return sendText(404, "Không có file");
  server.setContentLength(f.size());
  server.sendHeader("Content-Disposition", "attachment; filename=" + n);
  server.send(200, n.endsWith(".csv") ? "text/csv; charset=utf-8" : "text/plain; charset=utf-8", "");
  WiFiClient c = server.client();
  uint8_t buf[1024];
  while (f.available() && c.connected()) {
    size_t r = f.read(buf, sizeof buf);
    if (r == 0) break;
    c.write(buf, r);
    app->tick();  // vẫn đo trong lúc truyền file lớn
    esp_task_wdt_reset();
  }
  f.close();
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
  String h =
      "<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
      "<body style='font-family:system-ui;padding:16px;max-width:520px'><h3>Cài đặt</h3>"
      "<form method=post action=/config>";
  h += "Địa chỉ Modbus của đồng hồ<br><input name=addr type=number min=1 max=247 value=" + String(cfg.s.addr) + "><br><br>";
  h += "Tốc độ baud (phải khớp đồng hồ)<br><select name=baud>";
  const uint32_t bauds[] = {2400, 4800, 9600, 19200};
  for (size_t i = 0; i < 4; i++)
    h += "<option" + String(cfg.baud == bauds[i] ? " selected" : "") + ">" + String(bauds[i]) + "</option>";
  h += "</select><br><br>";
  h += "Chu kỳ ghi (giây, 2-3600)<br><input name=intv type=number min=2 max=3600 value=" + String(cfg.s.intervalS) + "><br><br>";
  h += "Công suất được phép của điện lực, kW (0 = tắt cảnh báo)<br><input name=thr type=number step=0.1 min=0 value=" +
       String(cfg.s.thresholdKw, 1) + "><br><br>";
  h += "Cửa sổ trung bình trượt (phút)<br><input name=dmin type=number step=1 min=1 max=60 value=" + String(cfg.s.demandMin, 0) + "><br><br>";
  h += "<label><input type=checkbox name=excel value=1" + String(cfg.s.excelVn ? " checked" : "") +
       "> File CSV kiểu Excel tiếng Việt (cột ; thập phân ,)</label><br><br>";
  h += "<b>Nâng cao</b><br><label><input type=checkbox name=ss value=1" + String(cfg.s.scaleSecondary ? " checked" : "") +
       "> Nhân dòng và công suất với tỉ số CT</label><br>";
  h += "<label><input type=checkbox name=se value=1" + String(cfg.s.scaleEnergy ? " checked" : "") +
       "> Nhân kWh với tỉ số CT</label><br>";
  h += "<label><input type=checkbox name=sw value=1" + String(cfg.s.swapWords ? " checked" : "") +
       "> Ép đảo thứ tự word (tắt tự dò)</label><br><br>";
  h += "<b>Xem từ xa qua Internet</b> (mã thiết bị: " + prettyId() + ")<br><select name=mq>";
  h += "<option value=1" + String(cfg.broker == 1 ? " selected" : "") + ">HiveMQ (mặc định)</option>";
  h += "<option value=2" + String(cfg.broker == 2 ? " selected" : "") + ">EMQX</option>";
  h += "<option value=0" + String(cfg.broker == 0 ? " selected" : "") + ">Tắt (chỉ xem trong mạng WiFi)</option></select><br><br>";
  h += "<b>WiFi nhà máy (để lấy giờ từ internet)</b><br>Tên WiFi<br><input name=wssid value=\"" + htmlEscape(cfg.wifiSsid) +
       "\"><br>Mật khẩu (để trống nếu giữ nguyên)<br><input name=wpass type=password><br><br>";
  h += "<button style='font-size:16px;padding:10px 16px'>Lưu và khởi động lại</button></form>";
  h += "<p><a href=/>Quay lại</a></p></body>";
  server.send(200, "text/html; charset=utf-8", h);
}

static void handleConfigPost() {
  long addr = server.arg("addr").toInt(), baud = server.arg("baud").toInt(), intv = server.arg("intv").toInt();
  float thr = server.arg("thr").toFloat(), dmin = server.arg("dmin").toFloat();
  if (addr < 1 || addr > 247 || intv < 2 || intv > 3600 || thr < 0 || dmin < 1 || dmin > 60) return sendText(400, "Giá trị không hợp lệ");
  if (baud != 2400 && baud != 4800 && baud != 9600 && baud != 19200) return sendText(400, "Baud không hợp lệ");
  cfg.s.addr = (uint8_t)addr;
  cfg.baud = (uint32_t)baud;
  cfg.s.intervalS = (uint32_t)intv;
  cfg.s.thresholdKw = thr;
  cfg.s.demandMin = dmin;
  cfg.s.excelVn = server.hasArg("excel");
  cfg.s.scaleSecondary = server.hasArg("ss");
  cfg.s.scaleEnergy = server.hasArg("se");
  cfg.s.swapWords = server.hasArg("sw");
  cfg.broker = (uint8_t)server.arg("mq").toInt();
  if (cfg.broker > 2) cfg.broker = 1;
  cfg.wifiSsid = server.arg("wssid");
  if (server.arg("wpass").length() > 0) cfg.wifiPass = server.arg("wpass");
  saveConfig();
  server.send(200, "text/html; charset=utf-8",
              "<meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
              "<body style='font-family:system-ui;padding:16px'>Đã lưu. Thiết bị đang khởi động lại, đợi khoảng 20 giây rồi "
              "<a href=/>mở lại trang</a>.</body>");
  restartAt = millis() + 1500;
  if (restartAt == 0) restartAt = 1;
}

static void setupWeb() {
  server.on("/", HTTP_GET, []() {
    String h(PAGE_HOME);
    h.replace("@@ID@@", prettyId());
    h.replace("@@QRJS@@", QR_JS);
    h.replace("@@LINK@@", remoteLink());
    server.send(200, "text/html; charset=utf-8", h);
  });
  server.on("/api/live", HTTP_GET, handleLive);
  server.on("/files", HTTP_GET, handleFiles);
  server.on("/download", HTTP_GET, handleDownload);
  server.on("/mark", HTTP_POST, handleMark);
  server.on("/settime", HTTP_POST, handleSetTime);
  server.on("/config", HTTP_GET, handleConfigGet);
  server.on("/config", HTTP_POST, handleConfigPost);
  server.onNotFound([]() { sendText(404, "Không tìm thấy"); });
  server.begin();
}

// ------------------------------------------------------------------ WiFi, giờ, watchdog
static void startNtp() {
  configTime(0, 0, "pool.ntp.org", "time.google.com", "vn.pool.ntp.org");  // múi giờ do logic chính cộng (UTC+7)
  ntpStarted = true;
}

static void startWifi() {
  WiFi.persistent(false);
  WiFi.setHostname("vtb669-power");
  staConfigured = cfg.wifiSsid.length() > 0;
  if (staConfigured) {
    WiFi.mode(WIFI_STA);
    WiFi.begin(cfg.wifiSsid.c_str(), cfg.wifiPass.c_str());
    uint32_t t0 = millis();
    while (WiFi.status() != WL_CONNECTED && millis() - t0 < 15000) {
      delay(100);
      app->tick();  // vẫn đo trong lúc chờ WiFi
      esp_task_wdt_reset();
    }
  }
  if (staConfigured && WiFi.status() == WL_CONNECTED) {
    startNtp();
    Serial.printf("WiFi nhà máy: %s\n", WiFi.localIP().toString().c_str());
  } else {
    WiFi.mode(staConfigured ? WIFI_AP_STA : WIFI_AP);
    WiFi.softAP(AP_SSID, cfg.devPass.c_str());
    if (staConfigured) WiFi.begin(cfg.wifiSsid.c_str(), cfg.wifiPass.c_str());
    Serial.printf("WiFi riêng '%s', mở http://%s/\n", AP_SSID, WiFi.softAPIP().toString().c_str());
  }
}

static void wifiMaintain() {
  if (!staConfigured) return;
  uint32_t now = millis();
  if (WiFi.status() == WL_CONNECTED) {
    if (!ntpStarted) startNtp();
  } else if (now - lastWifiTry > 30000) {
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
    // để trống mật khẩu khi giữ nguyên tên mạng = giữ mật khẩu cũ (giống trang Cài đặt)
    if (pass[0] || strcmp(cfg.wifiSsid.c_str(), ssid) != 0) cfg.wifiPass = pass;
    cfg.wifiSsid = ssid;
    saveConfig();
    Serial.println("@WIFIOK");
    restartAt = millis() + 800;
    if (restartAt == 0) restartAt = 1;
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
  Serial.printf("Thẻ SD: %s\n", sd.ready() ? "sẵn sàng" : "KHÔNG DÙNG ĐƯỢC (cần thẻ FAT32)");

  app = new logger::PowerLogger(rsLink, sd, bclock, leds, cfg.s);
  startWatchdog();
  app->begin(resetReasonText());
  startWifi();
  setupWeb();
  setupMqtt();
  Serial.printf("Mã thiết bị: %s  (xem từ xa: %s)\n", prettyId().c_str(), remoteLink().c_str());
  Serial.printf("Mật khẩu thiết bị (in dưới mã QR, cũng là mật khẩu WiFi %s): %s\n", AP_SSID, cfg.devPass.c_str());
  Serial.println("Sẵn sàng.");
}

void loop() {
  esp_task_wdt_reset();
  app->tick();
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
    Serial.printf("%s | P=%.2f kW  I=%.1f/%.1f/%.1f A  U=%.0f/%.0f/%.0f V  kWh=%.1f | dòng=%u lỗi=%u\n", app->statusText(),
                  s.p_kw, s.ia, s.ib, s.ic, s.ua, s.ub, s.uc, s.kwh, (unsigned)app->rowsLogged(), (unsigned)app->readErrors());
  }
  usbPump(now);
  if (restartAt && (int32_t)(now - restartAt) >= 0) ESP.restart();
  delay(2);
}
