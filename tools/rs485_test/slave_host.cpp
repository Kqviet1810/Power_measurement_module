// Cầu nối để Python thử cùng mã slave của ESP32: đọc dòng lệnh từ stdin.
//   "T <ms>"  đặt thời gian hiện tại;  "R <hex 8 byte>"  gửi khung yêu cầu, in khung phản hồi dạng hex (hoặc "-" nếu im lặng)
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "dtsu_simulator/dtsu_slave.h"

int main() {
  dtslave::Meter m;
  dtslave::Framer fr(1);
  uint32_t t = 0;
  char line[256];
  while (fgets(line, sizeof line, stdin)) {
    if (line[0] == 'T') {
      t = (uint32_t)strtoul(line + 2, NULL, 10);
    } else if (line[0] == 'R') {
      uint8_t req[64];
      size_t n = 0;
      for (const char* p = line + 2; p[0] && p[1] && p[0] != '\n' && n < sizeof req; p += 2) {
        char h[3] = {p[0], p[1], 0};
        req[n++] = (uint8_t)strtoul(h, NULL, 16);
      }
      size_t outn = 0;
      uint8_t out[200];
      for (size_t i = 0; i < n; i++)
        if (fr.feed(req[i], t)) outn = m.answer(fr.frame(), t, out, sizeof out);
      if (!outn) puts("-");
      else {
        for (size_t i = 0; i < outn; i++) printf("%02x", out[i]);
        puts("");
      }
      fflush(stdout);
    }
  }
  return 0;
}
