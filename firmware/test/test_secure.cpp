// Kiểm tra secure.h bằng véc-tơ chuẩn (NIST, RFC 4231) và gói mẫu dùng chung với tests_web/check_secure.js.
#include <cstdio>
#include <cstring>
#include <string>
#include "secure.h"

static int fails = 0;
static std::string hex(const uint8_t* p, size_t n) {
  static const char* d = "0123456789abcdef";
  std::string s;
  for (size_t i = 0; i < n; i++) { s += d[p[i] >> 4]; s += d[p[i] & 15]; }
  return s;
}
static void eq(const char* name, const std::string& got, const std::string& want) {
  if (got != want) { fails++; printf("LỖI %s\n  được: %s\n  cần:  %s\n", name, got.c_str(), want.c_str()); }
}

int main(int argc, char**) {
  uint8_t out[32];
  secure::Sha256 s;
  s.add("abc", 3);
  s.finish(out);
  eq("sha256(abc)", hex(out, 32), "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad");
  s.reset();
  std::string a(1000, 'a');
  for (int i = 0; i < 1000; i++) s.add(a.data(), a.size());
  s.finish(out);
  eq("sha256(1 triệu chữ a)", hex(out, 32), "cdc76e5c9914fb9281a1c7e284d73e67f1809a48a497200e046d39ccc7112cd0");
  secure::hmac((const uint8_t*)"Jefe", 4, "what do ya want ", 16, "for nothing?", 12, out);
  eq("hmac RFC 4231", hex(out, 32), "5bdcc146bf60754e6a042426089575c75a003f089d2739839dec58b964ec3843");

  secure::Keys k;
  secure::derive("UITEST01", "ABCDE23456", k);
  uint8_t nonce[12] = {0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11};
  const char* plain = "{\"p\":42.5,\"msg\":\"mật khẩu đúng mới đọc được dòng này\"}";
  uint8_t pkt[200];
  size_t n = secure::seal(k, nonce, plain, strlen(plain), pkt, sizeof pkt);
  if (n != strlen(plain) + secure::OVERHEAD) { fails++; puts("LỖI độ dài gói"); }
  if (memcmp(pkt + 14, plain, 8) == 0) { fails++; puts("LỖI chưa mã hoá"); }
  if (secure::seal(k, nonce, plain, strlen(plain), pkt, strlen(plain)) != 0) { fails++; puts("LỖI không chặn tràn bộ đệm"); }
  if (argc > 1) { puts(hex(pkt, n).c_str()); return 0; }
  printf("secure.h: %d lỗi\n", fails);
  return fails ? 1 : 0;
}
