#include <stdio.h>
#include <string.h>
#include "usb_cmd.h"
static int checks = 0, fails = 0;
#define CHECK(c) do { checks++; if (!(c)) { fails++; printf("LỖI dòng %d: %s\n", __LINE__, #c); } } while (0)
int main() {
  char s[33], p[64];
  CHECK(usbcmd::parseWifi("58c6b0e1bb9f6e67 6d61746b68617531", s, p) && strcmp(p, "matkhau1") == 0);
  CHECK(usbcmd::parseWifi("4120422043 -", s, p) && strcmp(s, "A B C") == 0 && p[0] == 0);  // tên có dấu cách, mạng mở
  CHECK(usbcmd::parseWifi("- -", s, p) && s[0] == 0);                                     // xoá WiFi đã lưu
  CHECK(!usbcmd::parseWifi("41 3132333435", s, p));                                       // mật khẩu < 8
  CHECK(!usbcmd::parseWifi("41", s, p));
  CHECK(!usbcmd::parseWifi("4 -", s, p));
  CHECK(!usbcmd::parseWifi("zz -", s, p));
  CHECK(!usbcmd::parseWifi("00 -", s, p));
  char long33[80];
  memset(long33, '4', 66);
  strcpy(long33 + 66, " -");
  CHECK(!usbcmd::parseWifi(long33, s, p));                                                // tên > 32 byte
  char out[64];
  usbcmd::jsonEscape("a\"b\\c\n", out, sizeof out);
  CHECK(strcmp(out, "a\\\"b\\\\c") == 0);
  printf("%d phép kiểm lệnh USB, %d lỗi\n", checks, fails);
  return fails ? 1 : 0;
}
