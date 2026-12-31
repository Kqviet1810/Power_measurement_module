#pragma once
#include "Arduino.h"
class UpdateClass {
 public:
  bool begin(size_t) { return true; }
  bool setMD5(const char*) { return true; }
  size_t write(uint8_t*, size_t n) { return n; }
  bool end(bool = false) { return true; }
  void abort() {}
  size_t progress() { return 0; }
  const char* errorString() { return ""; }
};
extern UpdateClass Update;
