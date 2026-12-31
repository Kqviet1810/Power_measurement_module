// Lõi lệnh từ xa: quyền theo khoá, chống phát lại, phản hồi; gói mẫu do tools/dev/lib.mjs tạo.
#include <stdio.h>
#include <stdlib.h>
#include <string>

#include "remote_core.h"

static int checks = 0, fails = 0;
#define CHECK(c) do { checks++; if (!(c)) { fails++; printf("LỖI dòng %d: %s\n", __LINE__, #c); } } while (0)

static const char* const JS_PACKET = "4531000102030405060708090a0bcde443c6b69b584a30eb51494f2e40b4824b7371c75a8f52fa45eaf51e816a2dcc8079";

struct Fake : remote::Host {
  int restarts = 0, writes = 0, wifi = 0;
  uint32_t progress = 0;
  std::string ssid, pass;
  const char* info(remote::Reply& r) override { r.str("ssid", "a\"b\\c"); return NULL; }
  const char* getSettings(remote::Reply& r) override { r.num("thr", 12.5); return NULL; }
  const char* setSettings(const remote::Request& q, remote::Reply&) override { return q.num("thr", -1) >= 0 ? NULL : "sai"; }
  const char* scan(remote::Reply&) override { return NULL; }
  const char* setWifi(const remote::Request& q, remote::Reply&) override {
    char a[33], b[64] = "";
    if (!q.get("ssid", a, sizeof a)) return "thiếu";
    q.get("pass", b, sizeof b);
    ssid = a;
    pass = b;
    wifi++;
    return NULL;
  }
  const char* restart(remote::Reply&) override { restarts++; return NULL; }
  const char* setTime(double, remote::Reply&) override { return NULL; }
  const char* listFiles(remote::Reply&) override { return NULL; }
  const char* readFile(const char*, uint32_t off, size_t len, remote::Reply& r) override {
    r.num("size", 10000);
    for (size_t i = 0; i < len; i++) r.bin[r.binLen++] = (uint8_t)(off + i);
    return NULL;
  }
  const char* readLog(uint32_t, remote::Reply&) override { return NULL; }
  const char* rs485(const uint8_t*, size_t, remote::Reply&) override { return NULL; }
  const char* removeFile(const char*, remote::Reply&) override { return NULL; }
  const char* otaBegin(uint32_t, const char*, remote::Reply&) override { return NULL; }
  const char* otaData(uint32_t off, const uint8_t*, size_t n, remote::Reply& r) override {
    if (off == progress) { progress += (uint32_t)n; writes++; }
    r.num("next", progress);
    return NULL;
  }
  const char* otaEnd(remote::Reply&) override { return NULL; }
  const char* otaConfirm(remote::Reply&) override { return NULL; }
  uint32_t random32() override { return seed = seed * 1103515245u + 12345u; }
  uint32_t seed = 7;
};

static Fake host;
static remote::Server srv(host);
static secure::Keys userK, devK;

// gửi một yêu cầu, trả phần JSON của câu trả lời ("" nếu bộ đo im lặng)
static std::string send(const secure::Keys& k, const std::string& plain, std::string* bin = NULL) {
  static uint8_t pkt[remote::MAX_PACKET + 200], out[remote::MAX_PACKET], back[remote::MAX_PACKET];
  uint8_t nonce[secure::NONCE_LEN] = {1, 2, 3};
  size_t n = secure::seal(k, nonce, plain.data(), plain.size(), pkt, sizeof pkt);
  size_t m = srv.handle(pkt, n, out, sizeof out);
  if (!m) return "";
  int len = secure::open(k, out, m, back, sizeof back);
  if (len < 0) return "?";
  std::string s((const char*)back, (size_t)len);
  size_t nl = s.find('\n');
  if (bin) *bin = s.substr(nl + 1);
  return s.substr(0, nl);
}
static bool has(const std::string& s, const char* what) { return s.find(what) != std::string::npos; }
static std::string req(const char* cmd, int seq, const std::string& more = "", const std::string& body = "") {
  return std::string("cmd=") + cmd + "\nid=r1\nsid=" + srv.sid() + "\nseq=" + std::to_string(seq) + (more.empty() ? "" : "\n" + more) + "\n\n" + body;
}

int main() {
  srv.begin("TESTTEST", "12345678", "khoa-thu-nghiem-0123456789");
  secure::derive("TESTTEST", "12345678", userK);
  secure::derive("TESTTEST", "khoa-thu-nghiem-0123456789", devK);

  // gói do JavaScript tạo giải được bằng C++
  uint8_t pkt[200], plain[200];
  size_t n = strlen(JS_PACKET) / 2;
  for (size_t i = 0; i < n; i++) {
    char h[3] = {JS_PACKET[2 * i], JS_PACKET[2 * i + 1], 0};
    pkt[i] = (uint8_t)strtoul(h, NULL, 16);
  }
  int len = secure::open(devK, pkt, n, plain, sizeof plain);
  CHECK(len > 0 && std::string((char*)plain, (size_t)len) == "cmd=hello\nid=vec1\n\n");
  CHECK(secure::open(userK, pkt, n, plain, sizeof plain) < 0);
  pkt[n - 1] ^= 1;
  CHECK(secure::open(devK, pkt, n, plain, sizeof plain) < 0);

  std::string h = send(userK, "cmd=hello\nid=r0\n\n");
  CHECK(has(h, "\"ok\":1") && has(h, srv.sid()) && has(h, "\"dev\":0"));
  CHECK(has(send(devK, "cmd=hello\nid=r0\n\n"), "\"dev\":1"));

  // khoá lạ: im lặng
  secure::Keys wrong;
  secure::derive("TESTTEST", "99999999", wrong);
  CHECK(send(wrong, "cmd=hello\nid=r0\n\n") == "");
  CHECK(send(userK, "rác không có dòng trống") == "");

  CHECK(has(send(userK, req("info", 10)), "\"ssid\":\"a\\\"b\\\\c\""));
  CHECK(has(send(userK, req("restart", 10)), "\"err\":\"seq\""));   // phát lại gói cũ
  CHECK(host.restarts == 0);
  CHECK(has(send(userK, "cmd=restart\nid=r1\nsid=00000000\nseq=99\n\n"), "\"err\":\"sid\""));  // gói từ lần chạy trước
  CHECK(host.restarts == 0);
  CHECK(has(send(userK, req("restart", 11)), "\"ok\":1") && host.restarts == 1);
  CHECK(has(send(userK, req("wifi", 12, "ssid=Xuong A=1\npass=matkhau 123")), "\"ok\":1"));
  CHECK(host.ssid == "Xuong A=1" && host.pass == "matkhau 123");

  // người dùng không được làm việc của khoá phát triển
  const char* devOnly[] = {"log", "rs485", "rm", "ota_begin", "ota_data", "ota_end", "ota_confirm"};
  int seq = 20;
  for (const char* c : devOnly) CHECK(has(send(userK, req(c, seq++, "f=a.csv\noff=0")), "\"ok\":0"));
  CHECK(host.writes == 0);

  std::string bin;
  CHECK(has(send(userK, req("read", 40, "f=a.csv\noff=4\nlen=999999"), &bin), "\"size\":10000"));
  CHECK(bin.size() == remote::MAX_CHUNK && (uint8_t)bin[0] == 4);

  // số thứ tự của hai quyền độc lập; khối nạp 4 KB có byte 0 và xuống dòng; gửi lại không ghi hai lần
  std::string body(remote::MAX_CHUNK, '\0');
  body[1] = '\n';
  body[2] = '\n';
  CHECK(has(send(devK, req("ota_data", 1, "off=0", body)), "\"next\":4096"));
  CHECK(has(send(devK, req("ota_data", 2, "off=0", body)), "\"next\":4096"));
  CHECK(host.writes == 1);
  CHECK(has(send(devK, req("ota_begin", 3, "size=100\nmd5=ngan")), "\"ok\":0"));
  CHECK(has(send(devK, req("nope", 4)), "\"ok\":0"));

  // bản không có khoá phát triển: gói ký bằng khoá đó bị bỏ qua
  srv.begin("TESTTEST", "12345678", "");
  CHECK(send(devK, "cmd=hello\nid=r0\n\n") == "");

  printf("remote_core: %d kiểm tra, %d lỗi\n", checks, fails);
  return fails ? 1 : 0;
}
