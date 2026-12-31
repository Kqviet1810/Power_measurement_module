// Máy khách MQTT 3.1.1 tối giản, không phụ thuộc thư viện ngoài, chỉ dùng QoS 0.
// Đủ cho: kết nối (có tin "di chúc" để báo thiết bị mất kết nối), gửi tin có giữ lại (retain),
// đăng ký một chủ đề nhận lệnh, giữ kết nối bằng PINGREQ, tự nối lại có giãn cách.
// Lõi C++11 thuần, nối mạng qua giao diện Net nên chạy được trên PC để kiểm thử.
#pragma once
#include <stddef.h>
#include <stdint.h>
#include <string.h>

namespace mqtt {

struct Net {
  virtual ~Net() {}
  virtual bool open(const char* host, uint16_t port) = 0;  // có thể chặn tối đa vài giây
  virtual void close() = 0;
  virtual bool isOpen() = 0;
  virtual bool write(const uint8_t* d, size_t n) = 0;
  virtual int read() = 0;  // -1 nếu chưa có byte nào
};

struct Handler {
  virtual ~Handler() {}
  virtual void onMessage(const char* topic, const uint8_t* payload, size_t n) = 0;
};

// ------------------------------------------------------------------ mã hoá gói tin (hàm thuần)
inline size_t putVarLen(uint8_t* o, size_t v) {
  size_t n = 0;
  do {
    uint8_t b = (uint8_t)(v % 128);
    v /= 128;
    if (v) b |= 0x80;
    o[n++] = b;
  } while (v);
  return n;
}

inline size_t putStr(uint8_t* o, const char* s) {
  size_t l = strlen(s);
  o[0] = (uint8_t)(l >> 8);
  o[1] = (uint8_t)(l & 0xFF);
  memcpy(o + 2, s, l);
  return l + 2;
}

// Trả 0 nếu bộ đệm không đủ chỗ.
inline size_t buildConnect(uint8_t* buf, size_t cap, const char* clientId, uint16_t keepAliveS, const char* willTopic,
                           const char* willMsg) {
  size_t idl = strlen(clientId);
  size_t wtl = willTopic ? strlen(willTopic) : 0, wml = willMsg ? strlen(willMsg) : 0;
  size_t rem = 10 + 2 + idl + (willTopic ? 2 + wtl + 2 + wml : 0);
  if (rem + 5 > cap) return 0;
  size_t n = 0;
  buf[n++] = 0x10;
  n += putVarLen(buf + n, rem);
  n += putStr(buf + n, "MQTT");
  buf[n++] = 4;  // MQTT 3.1.1
  buf[n++] = (uint8_t)(0x02 | (willTopic ? (0x04 | 0x20) : 0));  // clean session; di chúc, giữ lại, QoS 0
  buf[n++] = (uint8_t)(keepAliveS >> 8);
  buf[n++] = (uint8_t)(keepAliveS & 0xFF);
  n += putStr(buf + n, clientId);
  if (willTopic) {
    n += putStr(buf + n, willTopic);
    buf[n++] = (uint8_t)(wml >> 8);
    buf[n++] = (uint8_t)(wml & 0xFF);
    memcpy(buf + n, willMsg, wml);
    n += wml;
  }
  return n;
}

inline size_t buildPublish(uint8_t* buf, size_t cap, const char* topic, const uint8_t* payload, size_t pn, bool retain) {
  size_t tl = strlen(topic);
  size_t rem = 2 + tl + pn;
  if (rem + 5 > cap) return 0;
  size_t n = 0;
  buf[n++] = (uint8_t)(0x30 | (retain ? 1 : 0));
  n += putVarLen(buf + n, rem);
  n += putStr(buf + n, topic);
  memcpy(buf + n, payload, pn);
  return n + pn;
}

inline size_t buildSubscribe(uint8_t* buf, size_t cap, uint16_t packetId, const char* topic) {
  size_t tl = strlen(topic);
  size_t rem = 2 + 2 + tl + 1;
  if (rem + 5 > cap) return 0;
  size_t n = 0;
  buf[n++] = 0x82;
  n += putVarLen(buf + n, rem);
  buf[n++] = (uint8_t)(packetId >> 8);
  buf[n++] = (uint8_t)(packetId & 0xFF);
  n += putStr(buf + n, topic);
  buf[n++] = 0;  // QoS 0
  return n;
}

inline size_t buildPing(uint8_t* buf) {
  buf[0] = 0xC0;
  buf[1] = 0;
  return 2;
}

// ------------------------------------------------------------------ máy khách
class Client {
 public:
  Client(Net& net, Handler& h) : net_(net), h_(h) {}

  void config(const char* host, uint16_t port, const char* clientId, const char* statusTopic, const char* cmdTopic) {
    strncpy(host_, host, sizeof host_ - 1);
    host_[sizeof host_ - 1] = 0;
    port_ = port;
    strncpy(id_, clientId, sizeof id_ - 1);
    id_[sizeof id_ - 1] = 0;
    strncpy(status_, statusTopic, sizeof status_ - 1);
    status_[sizeof status_ - 1] = 0;
    strncpy(cmd_, cmdTopic, sizeof cmd_ - 1);
    cmd_[sizeof cmd_ - 1] = 0;
  }

  bool connected() const { return state_ == CONNECTED; }
  uint32_t connectCount() const { return connects_; }

  // Gửi tin QoS 0. Trả false nếu chưa kết nối hoặc ghi lỗi (khi đó tự ngắt để nối lại).
  bool publish(const char* topic, const char* payload, bool retain, uint32_t nowMs) {
    return publishBytes(topic, (const uint8_t*)payload, strlen(payload), retain, nowMs);
  }
  bool publishBytes(const char* topic, const uint8_t* payload, size_t n, bool retain, uint32_t nowMs) {
    if (state_ != CONNECTED) return false;
    size_t len = buildPublish(tx_, sizeof tx_, topic, payload, n, retain);
    if (!len) return false;
    return send(len, nowMs);
  }

  void loop(uint32_t nowMs) {
    if (state_ == IDLE) {
      if (!started_ || (int32_t)(nowMs - retryAt_) >= 0) connectNow(nowMs);
      return;
    }
    if (!net_.isOpen()) {
      drop(nowMs);
      return;
    }
    // đọc tối đa một lượng byte mỗi vòng để không chiếm chu trình đo
    for (int i = 0; i < 2048; i++) {
      int c = net_.read();
      if (c < 0) break;
      lastRx_ = nowMs;
      feed((uint8_t)c, nowMs);
      if (state_ == IDLE) return;
    }
    if (state_ == WAIT_CONNACK) {
      if (nowMs - connectSent_ > 5000) drop(nowMs);
      return;
    }
    // giữ kết nối: hỏi thăm khi lâu không nghe gì từ máy chủ
    if (nowMs - lastRx_ > 30000 && nowMs - lastPing_ > 30000) {
      uint8_t p[2];
      size_t n = buildPing(p);
      lastPing_ = nowMs;
      if (!net_.write(p, n)) {
        drop(nowMs);
        return;
      }
    }
    if (nowMs - lastRx_ > 95000) drop(nowMs);  // máy chủ im quá lâu
  }

 private:
  enum State { IDLE, WAIT_CONNACK, CONNECTED };

  void connectNow(uint32_t nowMs) {
    started_ = true;
    if (!net_.open(host_, port_)) {
      failed(nowMs);
      return;
    }
    size_t len = buildConnect(tx_, sizeof tx_, id_, 60, status_, "offline");
    if (!len || !net_.write(tx_, len)) {
      net_.close();
      failed(nowMs);
      return;
    }
    state_ = WAIT_CONNACK;
    connectSent_ = nowMs;
    lastRx_ = nowMs;
    lastTx_ = nowMs;
    lastPing_ = nowMs;
    rxState_ = H_BYTE;
  }

  void failed(uint32_t nowMs) {
    state_ = IDLE;
    uint32_t wait = backoffS_ * 1000u;
    if (backoffS_ < 60) backoffS_ = backoffS_ * 2 > 60 ? 60 : backoffS_ * 2;
    retryAt_ = nowMs + wait;
  }

  void drop(uint32_t nowMs) {
    net_.close();
    failed(nowMs);
  }

  bool send(size_t len, uint32_t nowMs) {
    if (!net_.write(tx_, len)) {
      drop(nowMs);
      return false;
    }
    lastTx_ = nowMs;
    return true;
  }

  void feed(uint8_t b, uint32_t nowMs) {
    switch (rxState_) {
      case H_BYTE:
        hdr_ = b;
        remLen_ = 0;
        mult_ = 1;
        rxState_ = H_LEN;
        break;
      case H_LEN:
        remLen_ += (size_t)(b & 0x7F) * mult_;
        mult_ *= 128;
        if (b & 0x80) {
          if (mult_ > 128u * 128u * 128u) rxState_ = H_BYTE;  // độ dài hỏng, bỏ gói
          break;
        }
        got_ = 0;
        if (remLen_ == 0) {
          packet(nowMs);
          rxState_ = H_BYTE;
        } else {
          rxState_ = H_BODY;
        }
        break;
      case H_BODY:
        if (got_ < sizeof rx_) rx_[got_] = b;  // gói quá lớn thì chỉ giữ phần đầu và bỏ qua
        got_++;
        if (got_ >= remLen_) {
          if (remLen_ <= sizeof rx_) packet(nowMs);
          rxState_ = H_BYTE;
        }
        break;
    }
  }

  void packet(uint32_t nowMs) {
    uint8_t type = hdr_ >> 4;
    if (type == 2) {  // CONNACK
      if (remLen_ >= 2 && rx_[1] == 0) {
        state_ = CONNECTED;
        backoffS_ = 5;
        connects_++;
        size_t len = buildSubscribe(tx_, sizeof tx_, 1, cmd_);
        if (len) send(len, nowMs);
        if (state_ == CONNECTED) publish(status_, "online", true, nowMs);
      } else {
        drop(nowMs);
      }
    } else if (type == 3) {  // PUBLISH
      if (remLen_ < 2) return;
      size_t tl = ((size_t)rx_[0] << 8) | rx_[1];
      if (2 + tl > remLen_ || tl >= sizeof topicBuf_) return;
      uint8_t qos = (hdr_ >> 1) & 3;
      size_t off = 2 + tl + (qos ? 2 : 0);
      if (off > remLen_) return;
      memcpy(topicBuf_, rx_ + 2, tl);
      topicBuf_[tl] = 0;
      h_.onMessage(topicBuf_, rx_ + off, remLen_ - off);
    }
    // SUBACK (9) và PINGRESP (13) không cần xử lý riêng, đã tính vào lastRx_
  }

  Net& net_;
  Handler& h_;
  char host_[64] = "";
  char id_[40] = "";
  char status_[64] = "";
  char cmd_[64] = "";
  uint16_t port_ = 1883;

  State state_ = IDLE;
  bool started_ = false;
  uint32_t retryAt_ = 0, connectSent_ = 0, lastRx_ = 0, lastTx_ = 0, lastPing_ = 0, connects_ = 0;
  uint32_t backoffS_ = 5;

  enum RxState { H_BYTE, H_LEN, H_BODY };
  RxState rxState_ = H_BYTE;
  uint8_t hdr_ = 0;
  size_t remLen_ = 0, got_ = 0;
  uint32_t mult_ = 1;
  uint8_t rx_[4608];  // đủ một khối firmware 4 KB đã mã hoá
  char topicBuf_[96];
  uint8_t tx_[4608];
};

}  // namespace mqtt
