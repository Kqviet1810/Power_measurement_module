// Chạy lõi firmware THẬT (dtsu_core.h) trên PC: mở một cổng nối tiếp, đọc đồng hồ N giây và in kết quả.
// Dùng: pty_reader <cổng> <số_giây>
#include <fcntl.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <termios.h>
#include <time.h>
#include <unistd.h>

#include "dtsu_core.h"

struct PtyLink : dtsu::ByteLink {
  int fd;
  explicit PtyLink(int f) : fd(f) {}
  void flushRx() override { tcflush(fd, TCIFLUSH); }
  void write(const uint8_t* d, size_t n) override {
    if (::write(fd, d, n) < 0) perror("write");
  }
  int readByte(uint32_t timeoutMs) override {
    struct pollfd p = {fd, POLLIN, 0};
    if (poll(&p, 1, (int)timeoutMs) <= 0) return -1;
    uint8_t b;
    return ::read(fd, &b, 1) == 1 ? b : -1;
  }
  void delayMs(uint32_t ms) override { usleep(ms * 1000); }
};

int main(int argc, char** argv) {
  if (argc < 3) return 2;
  int fd = open(argv[1], O_RDWR | O_NOCTTY);
  if (fd < 0) { perror("open"); return 2; }
  struct termios t;
  tcgetattr(fd, &t);
  cfmakeraw(&t);
  tcsetattr(fd, TCSANOW, &t);
  PtyLink link(fd);
  dtsu::Options o;
  dtsu::Client c(link, o);
  dtsu::Status st = c.readRatios();
  if (st != dtsu::ST_OK) { printf("FAIL ratios %s\n", dtsu::statusText(st)); return 1; }
  int secs = atoi(argv[2]);
  for (int i = 0; i < secs; i++) {
    dtsu::Snapshot s;
    st = c.readSnapshot(s);
    if (st != dtsu::ST_OK) { printf("FAIL read %s\n", dtsu::statusText(st)); return 1; }
    printf("OK p=%.2f ia=%.1f ib=%.1f ic=%.1f ua=%.1f pf=%.3f hz=%.2f kwh=%.2f ct=%.0f\n", s.p_kw, s.ia, s.ib, s.ic, s.ua, s.pf, s.hz, s.kwh, s.ct_ratio);
    fflush(stdout);
    sleep(1);
  }
  return 0;
}
