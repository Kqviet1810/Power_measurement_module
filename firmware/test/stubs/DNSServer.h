#pragma once
#include "WiFi.h"
class DNSServer {
 public:
  bool start(uint16_t, const char*, IPAddress) { return true; }
  void processNextRequest() {}
  void stop() {}
};
