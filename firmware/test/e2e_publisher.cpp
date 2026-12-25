// Chạy logic firmware thật (đồng hồ giả) và đẩy JSON trực tiếp lên một máy chủ MQTT thật qua socket TCP,
// giống hệt cách ESP32 làm. Dùng để thử đầu cuối với mosquitto và trang web.
// Dùng: e2e_publisher <host> <port> <mã_thiết_bị> <số_giây_thật> <thư_mục_sd>
#include <arpa/inet.h>
#include <fcntl.h>
#include <netdb.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <unistd.h>

#include <string>

#include "../esp32_power_logger/mqtt_lite.h"
#include "sim.h"

struct PosixNet : mqtt::Net {
  int fd = -1;
  bool open(const char* host, uint16_t port) override {
    close();
    struct addrinfo hints, *res = NULL;
    memset(&hints, 0, sizeof hints);
    hints.ai_family = AF_UNSPEC;
    hints.ai_socktype = SOCK_STREAM;
    char ps[8];
    snprintf(ps, sizeof ps, "%u", port);
    if (getaddrinfo(host, ps, &hints, &res) != 0) return false;
    fd = socket(res->ai_family, res->ai_socktype, 0);
    if (fd < 0 || connect(fd, res->ai_addr, res->ai_addrlen) != 0) {
      freeaddrinfo(res);
      close();
      return false;
    }
    freeaddrinfo(res);
    fcntl(fd, F_SETFL, fcntl(fd, F_GETFL) | O_NONBLOCK);
    return true;
  }
  void close() override {
    if (fd >= 0) ::close(fd);
    fd = -1;
  }
  bool isOpen() override { return fd >= 0; }
  bool write(const uint8_t* d, size_t n) override {
    size_t off = 0;
    while (off < n) {
      ssize_t w = ::send(fd, d + off, n - off, MSG_NOSIGNAL);
      if (w < 0) {
        if (errno == EAGAIN) {
          usleep(1000);
          continue;
        }
        return false;
      }
      off += (size_t)w;
    }
    return true;
  }
  int read() override {
    uint8_t c;
    ssize_t r = ::recv(fd, &c, 1, 0);
    if (r == 1) return c;
    if (r == 0 || (r < 0 && errno != EAGAIN)) {
      ::close(fd);
      fd = -1;
    }
    return -1;
  }
};

struct App : mqtt::Handler {
  logger::PowerLogger* pl = NULL;
  void onMessage(const char* topic, const uint8_t* p, size_t n) override {
    std::string s((const char*)p, n);
    printf("CMD %s %s\n", topic, s.c_str());
    fflush(stdout);
    if (s.compare(0, 5, "mark:") == 0 && pl) pl->markLabel(s.c_str() + 5);
  }
};

int main(int argc, char** argv) {
  if (argc < 6) return 2;
  std::string host = argv[1], id = argv[3], sd = argv[5];
  int port = atoi(argv[2]);
  double seconds = atof(argv[4]);
  FakeClock clk;
  struct timeval tv;
  gettimeofday(&tv, NULL);
  clk.setEpoch((double)tv.tv_sec);
  SimMeter meter(clk, 7);
  meter.powerKwAt = [](double t) { return 60.0 + 50.0 * sin(t / 40.0); };
  std::string cmd = "rm -rf '" + sd + "' && mkdir -p '" + sd;
  cmd += "'";
  if (system(cmd.c_str()) != 0) return 3;
  DirStorage st(sd);
  LedRec leds;
  logger::Settings set;
  set.intervalS = 2;
  set.thresholdKw = 100;
  logger::PowerLogger pl(meter, st, clk, leds, set);
  pl.begin("e2e");
  App app;
  app.pl = &pl;
  PosixNet net;
  mqtt::Client mc(net, app);
  std::string base = "vtb669/" + id;
  mc.config(host.c_str(), (uint16_t)port, ("vtb669-" + id).c_str(), (base + "/online").c_str(), (base + "/cmd").c_str());
  std::string liveTopic = base + "/live";
  uint32_t lastPub = 0;
  bool first = true;
  uint32_t published = 0;
  struct timeval t0;
  gettimeofday(&t0, NULL);
  for (;;) {
    pl.tick();
    clk.advance(100);  // 100 ms mô phỏng mỗi 50 ms thật: nhanh gấp đôi
    uint32_t now = clk.millis();
    mc.loop(now);
    if (mc.connected() && (first || now - lastPub >= 3000)) {
      char buf[1100];
      size_t n = pl.liveJson(buf, sizeof buf);
      if (n && mc.publishBytes(liveTopic.c_str(), (const uint8_t*)buf, n, true, now)) {
        lastPub = now;
        first = false;
        published++;
      }
    }
    usleep(50000);
    struct timeval t1;
    gettimeofday(&t1, NULL);
    if ((t1.tv_sec - t0.tv_sec) + (t1.tv_usec - t0.tv_usec) / 1e6 > seconds) break;
  }
  printf("PUBLISHED %u connects %u\n", published, mc.connectCount());
  return 0;
}
