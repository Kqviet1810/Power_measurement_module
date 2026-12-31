// Lệnh từ xa cho web chính và DevLink, đi qua MQTT: vtb669/<mã>/req -> bộ đo -> vtb669/<mã>/res.
// Gói hai chiều đều mã hoá như secure.h. Khoá mở được gói quyết định quyền:
//   mật khẩu thiết bị  -> người dùng: xem thông tin, cài đặt, WiFi, khởi động lại, đọc file thẻ nhớ
//   khoá phát triển    -> toàn quyền: thêm nhật ký, gửi khung RS485 thô, xoá file, nạp firmware
// Bản rõ yêu cầu : các dòng "khoá=giá trị", một dòng trống, rồi dữ liệu nhị phân (nếu có).
// Bản rõ trả lời : một dòng JSON, dấu xuống dòng, rồi dữ liệu nhị phân (nếu có).
// Chống phát lại: mọi lệnh (trừ hello) phải mang đúng sid của lần khởi động này và seq lớn hơn lần trước.
// C++11 thuần, phần cứng đi qua giao diện Host nên kiểm thử được trên PC (../test/test_remote.cpp).
#pragma once
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "secure.h"

namespace remote {

static const size_t MAX_PACKET = 4560;  // gói mã hoá lớn nhất nhận/gửi
static const size_t MAX_CHUNK = 4096;   // khối nhị phân lớn nhất mỗi lệnh

struct Request {
  const char* head;  // "khoá=giá trị\n..." kết thúc bằng 0
  const uint8_t* body;
  size_t bodyLen;

  // chép giá trị của khoá vào out; false nếu không có
  bool get(const char* key, char* out, size_t cap) const {
    size_t kl = strlen(key);
    for (const char* p = head; *p;) {
      const char* end = strchr(p, '\n');
      size_t len = end ? (size_t)(end - p) : strlen(p);
      if (len > kl && p[kl] == '=' && memcmp(p, key, kl) == 0) {
        size_t n = len - kl - 1;
        if (n + 1 > cap) return false;
        memcpy(out, p + kl + 1, n);
        out[n] = 0;
        return true;
      }
      if (!end) break;
      p = end + 1;
    }
    return false;
  }
  bool has(const char* key) const {
    char b[96];
    return get(key, b, sizeof b);
  }
  double num(const char* key, double def) const {
    char b[32];
    if (!get(key, b, sizeof b) || !b[0]) return def;
    char* e = NULL;
    double v = strtod(b, &e);
    return e && *e == 0 ? v : def;
  }
};

// Câu trả lời: thêm trường JSON vào json, dữ liệu nhị phân vào bin.
struct Reply {
  char json[2200];
  size_t n;
  uint8_t* bin;
  size_t binLen, binCap;
  const char* error;

  void raw(const char* s) {
    size_t l = strlen(s);
    if (n + l < sizeof json) {
      memcpy(json + n, s, l + 1);
      n += l;
    }
  }
  void num(const char* key, double v) {
    char b[64];
    snprintf(b, sizeof b, ",\"%s\":%.10g", key, v);
    raw(b);
  }
  // chuỗi được thoát đúng JSON
  void quoted(const char* s) {
    raw("\"");
    for (; *s; s++) {
      unsigned char c = (unsigned char)*s;
      char b[8];
      if (c == '"' || c == '\\') snprintf(b, sizeof b, "\\%c", c);
      else if (c < 0x20) snprintf(b, sizeof b, "\\u%04x", c);
      else {
        b[0] = (char)c;
        b[1] = 0;
      }
      raw(b);
    }
    raw("\"");
  }
  void str(const char* key, const char* v) {
    raw(",\"");
    raw(key);
    raw("\":");
    quoted(v);
  }
};

// Phần cứng và cài đặt. Trả NULL nếu xong, hoặc câu báo lỗi.
struct Host {
  virtual ~Host() {}
  // người dùng
  virtual const char* info(Reply& r) = 0;
  virtual const char* getSettings(Reply& r) = 0;
  virtual const char* setSettings(const Request& q, Reply& r) = 0;
  virtual const char* scan(Reply& r) = 0;
  virtual const char* setWifi(const Request& q, Reply& r) = 0;
  virtual const char* restart(Reply& r) = 0;
  virtual const char* setTime(double epoch, Reply& r) = 0;
  virtual const char* listFiles(Reply& r) = 0;
  virtual const char* readFile(const char* name, uint32_t off, size_t len, Reply& r) = 0;
  // toàn quyền
  virtual const char* readLog(uint32_t from, Reply& r) = 0;
  virtual const char* rs485(const uint8_t* tx, size_t n, Reply& r) = 0;
  virtual const char* removeFile(const char* name, Reply& r) = 0;
  virtual const char* otaBegin(uint32_t size, const char* md5, Reply& r) = 0;
  virtual const char* otaData(uint32_t off, const uint8_t* d, size_t n, Reply& r) = 0;
  virtual const char* otaEnd(Reply& r) = 0;
  virtual const char* otaConfirm(Reply& r) = 0;
  virtual uint32_t random32() = 0;
};

class Server {
 public:
  explicit Server(Host& h) : h_(h) {}

  // devKey rỗng hoặc NULL: bản này không có quyền phát triển
  void begin(const char* id, const char* pass, const char* devKey) {
    secure::derive(id, pass, user_);
    hasDev_ = devKey && strlen(devKey) >= 16;
    if (hasDev_) secure::derive(id, devKey, dev_);
    snprintf(sid_, sizeof sid_, "%08x", (unsigned)h_.random32());
    lastSeq_[0] = lastSeq_[1] = 0;
  }
  const secure::Keys& userKeys() const { return user_; }
  const char* sid() const { return sid_; }

  // Xử lý một gói; ghi gói trả lời đã mã hoá vào out. Trả độ dài, 0 nếu gói không dành cho mình (im lặng).
  size_t handle(const uint8_t* pkt, size_t n, uint8_t* out, size_t cap) {
    if (n > MAX_PACKET) return 0;
    int len = -1;
    bool dev = false;
    if (hasDev_) {
      len = secure::open(dev_, pkt, n, plain_, sizeof plain_ - 1);
      dev = len >= 0;
    }
    if (len < 0) len = secure::open(user_, pkt, n, plain_, sizeof plain_ - 1);
    if (len < 0) return 0;  // sai khoá: không trả lời để không lộ gì
    plain_[len] = 0;

    size_t split = 0;
    while (split + 1 < (size_t)len && !(plain_[split] == '\n' && plain_[split + 1] == '\n')) split++;
    if (split + 1 >= (size_t)len) return 0;
    plain_[split] = 0;
    Request q;
    q.head = (const char*)plain_;
    q.body = plain_ + split + 2;
    q.bodyLen = (size_t)len - split - 2;

    char cmd[16] = "", rid[24] = "";
    q.get("cmd", cmd, sizeof cmd);
    if (!q.get("id", rid, sizeof rid)) return 0;

    Reply& r = reply_;  // để ngoài ngăn xếp (hơn 2 KB)
    r.n = 0;
    r.json[0] = 0;
    r.bin = bin_;
    r.binLen = 0;
    r.binCap = sizeof bin_;
    r.error = NULL;
    r.raw("{\"re\":");
    r.quoted(rid);
    size_t mark = r.n;

    const int role = dev ? 1 : 0;
    char sid[12] = "";
    if (strcmp(cmd, "hello") == 0) {
      r.str("sid", sid_);
      r.num("seq", lastSeq_[role]);
      r.num("dev", dev ? 1 : 0);
    } else if (!q.get("sid", sid, sizeof sid) || strcmp(sid, sid_) != 0) {
      r.error = "sid";
    } else if (!(q.num("seq", 0) > lastSeq_[role])) {
      r.error = "seq";
    } else {
      lastSeq_[role] = q.num("seq", 0);
      r.error = run(cmd, q, dev, r);
    }
    if (r.error) {
      r.n = mark;
      r.json[mark] = 0;
      r.binLen = 0;
      r.num("ok", 0);
      r.str("err", r.error);
    } else {
      r.num("ok", 1);
    }
    r.raw("}\n");

    if (r.n + r.binLen > sizeof plain_) return 0;
    memcpy(plain_, r.json, r.n);
    memcpy(plain_ + r.n, r.bin, r.binLen);
    uint8_t nonce[secure::NONCE_LEN];
    for (size_t i = 0; i < sizeof nonce; i++) nonce[i] = (uint8_t)h_.random32();
    return secure::seal(dev ? dev_ : user_, nonce, plain_, r.n + r.binLen, out, cap);
  }

 private:
  const char* run(const char* cmd, const Request& q, bool dev, Reply& r) {
    char name[48] = "", md5[40] = "";
    if (!strcmp(cmd, "info")) return h_.info(r);
    if (!strcmp(cmd, "get")) return h_.getSettings(r);
    if (!strcmp(cmd, "set")) return h_.setSettings(q, r);
    if (!strcmp(cmd, "scan")) return h_.scan(r);
    if (!strcmp(cmd, "wifi")) return h_.setWifi(q, r);
    if (!strcmp(cmd, "restart")) return h_.restart(r);
    if (!strcmp(cmd, "time")) return h_.setTime(q.num("epoch", 0), r);
    if (!strcmp(cmd, "ls")) return h_.listFiles(r);
    if (!strcmp(cmd, "read")) {
      if (!q.get("f", name, sizeof name)) return "Thiếu tên file";
      double off = q.num("off", 0), len = q.num("len", 2048);
      if (off < 0 || off > 4.0e9 || len < 1) return "Vị trí đọc không hợp lệ";
      return h_.readFile(name, (uint32_t)off, len > MAX_CHUNK ? MAX_CHUNK : (size_t)len, r);
    }
    if (!dev) return "Lệnh này cần khoá phát triển";
    if (!strcmp(cmd, "log")) return h_.readLog((uint32_t)q.num("from", 0), r);
    if (!strcmp(cmd, "rs485")) return h_.rs485(q.body, q.bodyLen, r);
    if (!strcmp(cmd, "rm")) {
      if (!q.get("f", name, sizeof name)) return "Thiếu tên file";
      return h_.removeFile(name, r);
    }
    if (!strcmp(cmd, "ota_begin")) {
      q.get("md5", md5, sizeof md5);
      double size = q.num("size", 0);
      if (size < 1 || size > 4.0e6 || strlen(md5) != 32) return "Kích thước hoặc mã kiểm không hợp lệ";
      return h_.otaBegin((uint32_t)size, md5, r);
    }
    if (!strcmp(cmd, "ota_data")) return h_.otaData((uint32_t)q.num("off", -1), q.body, q.bodyLen, r);
    if (!strcmp(cmd, "ota_end")) return h_.otaEnd(r);
    if (!strcmp(cmd, "ota_confirm")) return h_.otaConfirm(r);
    return "Lệnh không biết";
  }

  Host& h_;
  Reply reply_;
  secure::Keys user_, dev_;
  bool hasDev_ = false;
  char sid_[12] = "";
  double lastSeq_[2] = {0, 0};
  uint8_t plain_[MAX_PACKET];
  uint8_t bin_[MAX_CHUNK];
};

}  // namespace remote
