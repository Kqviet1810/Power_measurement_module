// Kiểm thử máy khách MQTT tối giản (mqtt_lite.h) bằng mạng giả và máy chủ giả. Chạy: ./run_tests.sh
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>

#include <deque>
#include <string>
#include <vector>

#include "../esp32_power_logger/mqtt_lite.h"

static int g_fail = 0, g_checks = 0;
#define CHECK(cond, ...)                                                      \
  do {                                                                        \
    g_checks++;                                                               \
    if (!(cond)) {                                                            \
      g_fail++;                                                               \
      printf("  [FAIL] %s:%d  %s  ", __FILE__, __LINE__, #cond);              \
      printf(__VA_ARGS__);                                                    \
      printf("\n");                                                           \
    }                                                                         \
  } while (0)

typedef std::vector<uint8_t> Bytes;
static Bytes B(std::initializer_list<int> l) {
  Bytes b;
  for (int x : l) b.push_back((uint8_t)x);
  return b;
}
static Bytes S(const char* s) { return Bytes(s, s + strlen(s)); }
static Bytes cat(Bytes a, const Bytes& b) {
  a.insert(a.end(), b.begin(), b.end());
  return a;
}

struct FakeNet : mqtt::Net {
  bool openOk = true, isOpen_ = false, writeOk = true;
  int opens = 0;
  Bytes sent;
  std::deque<uint8_t> inbox;
  bool open(const char*, uint16_t) override {
    opens++;
    isOpen_ = openOk;
    return openOk;
  }
  void close() override { isOpen_ = false; }
  bool isOpen() override { return isOpen_; }
  bool write(const uint8_t* d, size_t n) override {
    if (!writeOk) return false;
    sent.insert(sent.end(), d, d + n);
    return true;
  }
  int read() override {
    if (inbox.empty()) return -1;
    int c = inbox.front();
    inbox.pop_front();
    return c;
  }
  void deliver(const Bytes& b) { inbox.insert(inbox.end(), b.begin(), b.end()); }
  // tách các gói đã gửi: mỗi phần tử là toàn bộ gói
  std::vector<Bytes> packets() {
    std::vector<Bytes> v;
    size_t i = 0;
    while (i < sent.size()) {
      size_t j = i + 1, rem = 0, mult = 1;
      while (j < sent.size()) {
        uint8_t b = sent[j++];
        rem += (size_t)(b & 0x7F) * mult;
        mult *= 128;
        if (!(b & 0x80)) break;
      }
      v.push_back(Bytes(sent.begin() + i, sent.begin() + std::min(sent.size(), j + rem)));
      i = j + rem;
    }
    return v;
  }
};

struct Rec : mqtt::Handler {
  std::vector<std::pair<std::string, std::string>> got;
  void onMessage(const char* t, const uint8_t* p, size_t n) override { got.push_back({t, std::string((const char*)p, n)}); }
};

static Bytes connack(int rc = 0) { return B({0x20, 0x02, 0x00, rc}); }
static Bytes pubIn(const char* topic, const std::string& payload) {
  size_t rem = 2 + strlen(topic) + payload.size();
  Bytes b;
  b.push_back(0x30);
  uint8_t v[4];
  size_t n = mqtt::putVarLen(v, rem);
  b.insert(b.end(), v, v + n);
  b.push_back((uint8_t)(strlen(topic) >> 8));
  b.push_back((uint8_t)strlen(topic));
  b.insert(b.end(), topic, topic + strlen(topic));
  b.insert(b.end(), payload.begin(), payload.end());
  return b;
}

static void testEncoders() {
  uint8_t buf[2000];
  // độ dài biến đổi theo chuẩn MQTT
  uint8_t v[4];
  CHECK(mqtt::putVarLen(v, 127) == 1 && v[0] == 0x7F, "127");
  CHECK(mqtt::putVarLen(v, 128) == 2 && v[0] == 0x80 && v[1] == 0x01, "128");
  CHECK(mqtt::putVarLen(v, 16383) == 2 && v[0] == 0xFF && v[1] == 0x7F, "16383");
  CHECK(mqtt::putVarLen(v, 16384) == 3 && v[0] == 0x80 && v[1] == 0x80 && v[2] == 0x01, "16384");
  // CONNECT: viết tay theo đặc tả MQTT 3.1.1
  size_t n = mqtt::buildConnect(buf, sizeof buf, "ab", 60, "w", "off");
  Bytes want = B({0x10, 0x16, 0x00, 0x04, 'M', 'Q', 'T', 'T', 0x04, 0x26, 0x00, 0x3C, 0x00, 0x02, 'a', 'b', 0x00, 0x01, 'w',
                  0x00, 0x03, 'o', 'f', 'f'});
  CHECK(Bytes(buf, buf + n) == want, "CONNECT sai");
  n = mqtt::buildConnect(buf, sizeof buf, "ab", 30, NULL, NULL);
  want = B({0x10, 0x0E, 0x00, 0x04, 'M', 'Q', 'T', 'T', 0x04, 0x02, 0x00, 0x1E, 0x00, 0x02, 'a', 'b'});
  CHECK(Bytes(buf, buf + n) == want, "CONNECT không di chúc sai");
  CHECK(mqtt::buildConnect(buf, 10, "ab", 60, "w", "off") == 0, "bộ đệm nhỏ phải trả 0");
  // PUBLISH có giữ lại và không giữ lại
  n = mqtt::buildPublish(buf, sizeof buf, "a/b", (const uint8_t*)"hi", 2, true);
  CHECK(Bytes(buf, buf + n) == B({0x31, 0x07, 0x00, 0x03, 'a', '/', 'b', 'h', 'i'}), "PUBLISH retain sai");
  n = mqtt::buildPublish(buf, sizeof buf, "a/b", (const uint8_t*)"hi", 2, false);
  CHECK(buf[0] == 0x30, "PUBLISH không retain");
  // PUBLISH lớn: độ dài 2 byte
  std::string big(300, 'x');
  n = mqtt::buildPublish(buf, sizeof buf, "t", (const uint8_t*)big.data(), big.size(), false);
  CHECK(n == 1 + 2 + 2 + 1 + 300 && buf[1] == (0x80 | ((303) % 128)) && buf[2] == 303 / 128, "độ dài PUBLISH lớn");
  n = mqtt::buildSubscribe(buf, sizeof buf, 1, "a/b");
  CHECK(Bytes(buf, buf + n) == B({0x82, 0x08, 0x00, 0x01, 0x00, 0x03, 'a', '/', 'b', 0x00}), "SUBSCRIBE sai");
  n = mqtt::buildPing(buf);
  CHECK(n == 2 && buf[0] == 0xC0 && buf[1] == 0, "PINGREQ");
}

static void testClientFlow(uint32_t t0) {
  FakeNet net;
  Rec rec;
  mqtt::Client c(net, rec);
  c.config("broker.test", 1883, "vtb-ABCD", "vtb669/ABCD/online", "vtb669/ABCD/cmd");
  uint32_t t = t0;
  c.loop(t);
  CHECK(net.opens == 1 && !c.connected(), "phải mở kết nối và chờ CONNACK");
  std::vector<Bytes> p = net.packets();
  CHECK(p.size() == 1 && p[0][0] == 0x10, "gói đầu là CONNECT");
  CHECK(!c.publish("x", "y", false, t), "chưa kết nối thì không gửi được");
  net.sent.clear();
  net.deliver(connack());
  t += 50;
  c.loop(t);
  CHECK(c.connected() && c.connectCount() == 1, "đã kết nối");
  p = net.packets();
  CHECK(p.size() == 2 && p[0][0] == 0x82 && p[1][0] == 0x31, "sau CONNACK: SUBSCRIBE rồi PUBLISH online (retain)");
  CHECK(p.size() == 2 && p[1] == cat(B({0x31, 0x1A, 0x00, 0x12}), cat(S("vtb669/ABCD/online"), S("online"))), "tin online sai");
  net.sent.clear();
  CHECK(c.publish("vtb669/ABCD/live", "{\"p\":1}", true, t), "publish");
  p = net.packets();
  CHECK(p.size() == 1 && p[0][0] == 0x31, "publish có retain");
  // nhận lệnh, kể cả bị chia nhỏ từng byte
  Bytes in = pubIn("vtb669/ABCD/cmd", "mark:Giữ nhiệt 1200");
  for (size_t i = 0; i < in.size(); i++) {
    net.inbox.push_back(in[i]);
    t += 5;
    c.loop(t);
  }
  CHECK(rec.got.size() == 1 && rec.got[0].first == "vtb669/ABCD/cmd" && rec.got[0].second == "mark:Giữ nhiệt 1200", "nhận lệnh");
  // gói quá lớn bị bỏ, gói sau vẫn đọc đúng
  net.deliver(pubIn("vtb669/ABCD/cmd", std::string(6000, 'z')));
  net.deliver(pubIn("vtb669/ABCD/cmd", "mark:B"));
  for (int i = 0; i < 4; i++) {  // mỗi vòng loop chỉ đọc tối đa 2048 byte
    t += 5;
    c.loop(t);
  }
  CHECK(rec.got.size() == 2 && rec.got[1].second == "mark:B", "gói lớn phải bị bỏ và gói sau vẫn nhận được (có %zu)", rec.got.size());
  // đáp SUBACK/PINGRESP không làm gì xấu
  net.deliver(B({0x90, 0x03, 0x00, 0x01, 0x00}));
  net.deliver(B({0xD0, 0x00}));
  t += 5;
  c.loop(t);
  CHECK(c.connected() && rec.got.size() == 2, "SUBACK/PINGRESP");
  // yên lặng 31 giây -> PINGREQ
  net.sent.clear();
  t += 31000;
  c.loop(t);
  p = net.packets();
  CHECK(p.size() == 1 && p[0] == B({0xC0, 0x00}), "phải gửi PINGREQ");
  net.deliver(B({0xD0, 0x00}));
  t += 100;
  c.loop(t);
  CHECK(c.connected(), "có PINGRESP thì giữ kết nối");
  // máy chủ im > 95 s -> ngắt
  t += 96000;
  c.loop(t);
  CHECK(!c.connected() && !net.isOpen_, "im quá lâu phải ngắt");
  // nối lại sau 5 s, không sớm hơn
  int opens = net.opens;
  t += 4000;
  c.loop(t);
  CHECK(net.opens == opens, "chưa tới hạn nối lại");
  t += 1500;
  c.loop(t);
  CHECK(net.opens == opens + 1, "phải nối lại sau ~5 s");
}

static void testBackoffAndErrors() {
  FakeNet net;
  Rec rec;
  mqtt::Client c(net, rec);
  c.config("broker.test", 1883, "id", "s", "c");
  net.openOk = false;
  uint32_t t = 1000;
  uint32_t waits[] = {5, 10, 20, 40, 60, 60};
  c.loop(t);
  CHECK(net.opens == 1, "lần đầu");
  for (uint32_t w : waits) {
    int o = net.opens;
    t += w * 1000 - 1;
    c.loop(t);
    CHECK(net.opens == o, "chưa tới hạn %us", w);
    t += 1;
    c.loop(t);
    CHECK(net.opens == o + 1, "phải thử lại sau %us", w);
  }
  // CONNACK bị từ chối
  net.openOk = true;
  t += 60000;
  c.loop(t);
  net.deliver(connack(5));
  t += 10;
  c.loop(t);
  CHECK(!c.connected(), "CONNACK từ chối phải ngắt");
  // không nhận CONNACK trong 5 s
  t += 60000;
  c.loop(t);
  t += 5100;
  c.loop(t);
  CHECK(!c.connected() && !net.isOpen_, "quá hạn chờ CONNACK");
  // ghi lỗi khi đang kết nối
  t += 60000;
  c.loop(t);
  net.deliver(connack());
  t += 10;
  c.loop(t);
  CHECK(c.connected(), "kết nối lại được");
  net.writeOk = false;
  CHECK(!c.publish("a", "b", false, t) && !c.connected(), "ghi lỗi phải ngắt");
  // sau khi nối lại thành công, thời gian chờ về 5 s
  net.writeOk = true;
  t += 60000;
  c.loop(t);
  net.deliver(connack());
  t += 10;
  c.loop(t);
  CHECK(c.connected(), "nối lại");
  net.isOpen_ = false;  // mất socket
  t += 10;
  c.loop(t);
  int o = net.opens;
  t += 5001;
  c.loop(t);
  CHECK(net.opens == o + 1, "sau lần thành công, chờ lại 5 s");
  // gói rác không làm sập
  net.deliver(B({0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0x30, 0x00, 0x30, 0x01, 0x00, 0x30, 0x02, 0x00, 0x09, 'x'}));
  for (int i = 0; i < 3; i++) {
    t += 10;
    c.loop(t);
  }
  CHECK(true, "gói rác");
}

int main() {
  printf("== MQTT: mã hoá gói tin\n");
  testEncoders();
  printf("== MQTT: luồng kết nối, nhận lệnh, giữ kết nối\n");
  testClientFlow(1000);
  testClientFlow(0xFFFFFF00u);  // millis tràn số giữa chừng
  printf("== MQTT: nối lại, lỗi, gói rác\n");
  testBackoffAndErrors();
  printf("\n%d phép kiểm MQTT, %d lỗi\n", g_checks, g_fail);
  return g_fail ? 1 : 0;
}
