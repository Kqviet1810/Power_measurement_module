// Mã hoá số liệu gửi qua máy chủ MQTT công cộng bằng mật khẩu thiết bị (in dưới mã QR).
// Không có mật khẩu thì người nghe trên máy chủ chỉ thấy byte ngẫu nhiên, và không giả được số liệu.
//   khoá:  h = SHA256("vtb669:<mã>:<mật khẩu>"), lặp 20000 lần h = SHA256(h || mật khẩu)
//          khoá mã = HMAC(h,"enc"), khoá xác thực = HMAC(h,"mac")
//   gói:   'E' '1' | nonce 12 byte | bản mã | 16 byte đầu của HMAC(khoá xác thực, nonce || bản mã)
//   bản mã = bản rõ XOR chuỗi HMAC(khoá mã, nonce || số thứ tự khối 4 byte big-endian)
// docs/index.html (khối SEC) giải đúng định dạng này; hai bên có chung véc-tơ kiểm thử.
#pragma once
#include <stddef.h>
#include <stdint.h>
#include <string.h>

namespace secure {

struct Sha256 {
  uint32_t h[8];
  uint8_t buf[64];
  size_t used;
  uint64_t total;
  Sha256() { reset(); }
  void reset() {
    static const uint32_t init[8] = {0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19};
    memcpy(h, init, sizeof h);
    used = 0;
    total = 0;
  }
  static uint32_t rot(uint32_t x, int n) { return (x >> n) | (x << (32 - n)); }
  void block(const uint8_t* p) {
    static const uint32_t k[64] = {
        0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
        0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
        0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
        0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
        0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
        0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
        0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
        0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2};
    uint32_t w[64];
    for (int i = 0; i < 16; i++)
      w[i] = ((uint32_t)p[4 * i] << 24) | ((uint32_t)p[4 * i + 1] << 16) | ((uint32_t)p[4 * i + 2] << 8) | p[4 * i + 3];
    for (int i = 16; i < 64; i++) {
      uint32_t s0 = rot(w[i - 15], 7) ^ rot(w[i - 15], 18) ^ (w[i - 15] >> 3);
      uint32_t s1 = rot(w[i - 2], 17) ^ rot(w[i - 2], 19) ^ (w[i - 2] >> 10);
      w[i] = w[i - 16] + s0 + w[i - 7] + s1;
    }
    uint32_t a = h[0], b = h[1], c = h[2], d = h[3], e = h[4], f = h[5], g = h[6], x = h[7];
    for (int i = 0; i < 64; i++) {
      uint32_t t1 = x + (rot(e, 6) ^ rot(e, 11) ^ rot(e, 25)) + ((e & f) ^ (~e & g)) + k[i] + w[i];
      uint32_t t2 = (rot(a, 2) ^ rot(a, 13) ^ rot(a, 22)) + ((a & b) ^ (a & c) ^ (b & c));
      x = g; g = f; f = e; e = d + t1; d = c; c = b; b = a; a = t1 + t2;
    }
    h[0] += a; h[1] += b; h[2] += c; h[3] += d; h[4] += e; h[5] += f; h[6] += g; h[7] += x;
  }
  void add(const void* data, size_t n) {
    const uint8_t* p = (const uint8_t*)data;
    total += n;
    while (n) {
      size_t m = 64 - used < n ? 64 - used : n;
      memcpy(buf + used, p, m);
      used += m;
      p += m;
      n -= m;
      if (used == 64) {
        block(buf);
        used = 0;
      }
    }
  }
  void finish(uint8_t out[32]) {
    uint64_t bits = total * 8;
    uint8_t one = 0x80, zero = 0, len[8];
    add(&one, 1);
    while (used != 56) add(&zero, 1);
    for (int i = 0; i < 8; i++) len[i] = (uint8_t)(bits >> (56 - 8 * i));
    add(len, 8);
    for (int i = 0; i < 32; i++) out[i] = (uint8_t)(h[i / 4] >> (24 - 8 * (i % 4)));
  }
};

// HMAC-SHA256 của (a || b); khoá không quá 64 byte
inline void hmac(const uint8_t* key, size_t kn, const void* a, size_t an, const void* b, size_t bn, uint8_t out[32]) {
  uint8_t pad[64], inner[32];
  for (size_t i = 0; i < 64; i++) pad[i] = (uint8_t)((i < kn ? key[i] : 0) ^ 0x36);
  Sha256 s;
  s.add(pad, 64);
  s.add(a, an);
  s.add(b, bn);
  s.finish(inner);
  for (size_t i = 0; i < 64; i++) pad[i] ^= 0x36 ^ 0x5c;
  s.reset();
  s.add(pad, 64);
  s.add(inner, 32);
  s.finish(out);
}

struct Keys {
  uint8_t enc[32];
  uint8_t mac[32];
};

static const int KDF_ROUNDS = 20000;
static const size_t NONCE_LEN = 12, TAG_LEN = 16, OVERHEAD = 2 + NONCE_LEN + TAG_LEN;

inline void derive(const char* id, const char* pass, Keys& k) {
  uint8_t h[32];
  Sha256 s;
  s.add("vtb669:", 7);
  s.add(id, strlen(id));
  s.add(":", 1);
  s.add(pass, strlen(pass));
  s.finish(h);
  for (int i = 0; i < KDF_ROUNDS; i++) {
    s.reset();
    s.add(h, 32);
    s.add(pass, strlen(pass));
    s.finish(h);
  }
  hmac(h, 32, "enc", 3, "", 0, k.enc);
  hmac(h, 32, "mac", 3, "", 0, k.mac);
}

// Đóng gói n byte bản rõ vào out (cần n + OVERHEAD byte). nonce phải ngẫu nhiên, không lặp lại. Trả độ dài gói, 0 nếu thiếu chỗ.
inline size_t seal(const Keys& k, const uint8_t nonce[NONCE_LEN], const void* plain, size_t n, uint8_t* out, size_t cap) {
  if (n + OVERHEAD > cap) return 0;
  out[0] = 'E';
  out[1] = '1';
  memcpy(out + 2, nonce, NONCE_LEN);
  uint8_t* c = out + 2 + NONCE_LEN;
  const uint8_t* p = (const uint8_t*)plain;
  uint8_t ks[32];
  for (size_t i = 0; i < n; i++) {
    if (i % 32 == 0) {
      uint32_t j = (uint32_t)(i / 32);
      uint8_t be[4] = {(uint8_t)(j >> 24), (uint8_t)(j >> 16), (uint8_t)(j >> 8), (uint8_t)j};
      hmac(k.enc, 32, nonce, NONCE_LEN, be, 4, ks);
    }
    c[i] = (uint8_t)(p[i] ^ ks[i % 32]);
  }
  hmac(k.mac, 32, nonce, NONCE_LEN, c, n, ks);
  memcpy(c + n, ks, TAG_LEN);
  return n + OVERHEAD;
}

// Mở gói do web/DevLink gửi tới. Trả số byte bản rõ ghi vào out, -1 nếu sai định dạng, sai khoá hoặc thiếu chỗ.
// out được phép trùng vùng nhớ của gói (giải tại chỗ).
inline int open(const Keys& k, const uint8_t* pkt, size_t n, uint8_t* out, size_t cap) {
  if (n < OVERHEAD || pkt[0] != 'E' || pkt[1] != '1') return -1;
  size_t len = n - OVERHEAD;
  if (len > cap) return -1;
  uint8_t nonce[NONCE_LEN], ks[32];
  memcpy(nonce, pkt + 2, NONCE_LEN);
  const uint8_t* c = pkt + 2 + NONCE_LEN;
  hmac(k.mac, 32, nonce, NONCE_LEN, c, len, ks);
  uint8_t diff = 0;
  for (size_t i = 0; i < TAG_LEN; i++) diff |= (uint8_t)(ks[i] ^ c[len + i]);
  if (diff) return -1;
  for (size_t i = 0; i < len; i++) {
    if (i % 32 == 0) {
      uint32_t j = (uint32_t)(i / 32);
      uint8_t be[4] = {(uint8_t)(j >> 24), (uint8_t)(j >> 16), (uint8_t)(j >> 8), (uint8_t)j};
      hmac(k.enc, 32, nonce, NONCE_LEN, be, 4, ks);
    }
    out[i] = (uint8_t)(c[i] ^ ks[i % 32]);
  }
  return (int)len;
}

}  // namespace secure
