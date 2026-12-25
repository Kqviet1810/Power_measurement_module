// Lệnh qua cáp USB (không phụ thuộc phần cứng, có test trên PC).
//   @INFO                      -> trả "@NET {...}": mã thiết bị và tình trạng WiFi
//   @WIFI <hex tên> <hex mk>   -> lưu WiFi rồi khởi động lại; "-" là chuỗi rỗng
// Tên và mật khẩu gửi dạng hex để dấu cách, dấu tiếng Việt không bị hỏng.
#pragma once
#include <stddef.h>
#include <string.h>

namespace usbcmd {

inline int hexVal(char c) {
  if (c >= '0' && c <= '9') return c - '0';
  if (c >= 'a' && c <= 'f') return c - 'a' + 10;
  if (c >= 'A' && c <= 'F') return c - 'A' + 10;
  return -1;
}

// giải một từ hex (kết thúc bằng dấu cách hoặc hết chuỗi); dài quá max byte hoặc sai thì trả false
inline bool hexWord(const char*& p, char* out, size_t max) {
  size_t n = 0;
  if (p[0] == '-' && (p[1] == ' ' || p[1] == 0)) {
    p += 1;
  } else {
    while (*p && *p != ' ') {
      int h = hexVal(p[0]), l = h < 0 ? -1 : hexVal(p[1]);
      if (l < 0 || n >= max || (h == 0 && l == 0)) return false;
      out[n++] = (char)(h * 16 + l);
      p += 2;
    }
    if (n == 0) return false;
  }
  out[n] = 0;
  return true;
}

// ssid cần chỗ 33 byte, pass 64 byte. Mật khẩu rỗng hoặc 8..63 ký tự.
inline bool parseWifi(const char* args, char* ssid, char* pass) {
  const char* p = args;
  if (!hexWord(p, ssid, 32) || *p != ' ') return false;
  p++;
  if (!hexWord(p, pass, 63) || *p != 0) return false;
  size_t n = strlen(pass);
  return n == 0 || n >= 8;
}

// thoát chuỗi để nhét vào JSON
inline void jsonEscape(const char* in, char* out, size_t cap) {
  size_t n = 0;
  for (; *in && n + 7 < cap; in++) {
    unsigned char c = (unsigned char)*in;
    if (c == '"' || c == '\\') {
      out[n++] = '\\';
      out[n++] = (char)c;
    } else if (c >= 32) {
      out[n++] = (char)c;
    }
  }
  out[n] = 0;
}

}  // namespace usbcmd
