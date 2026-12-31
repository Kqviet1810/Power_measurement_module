#pragma once
#include "Arduino.h"
#define FILE_READ "r"
#define FILE_APPEND "a"
enum sdcard_type_t { CARD_NONE, CARD_MMC, CARD_SD, CARD_SDHC, CARD_UNKNOWN };
class File {
 public:
  operator bool() const { return false; }
  size_t size() { return 0; }
  void close() {}
  int available() { return 0; }
  bool seek(uint32_t) { return true; }
  size_t read(uint8_t*, size_t) { return 0; }
  size_t write(const uint8_t*, size_t n) { return n; }
  bool isDirectory() { return false; }
  const char* name() { return ""; }
  File openNextFile() { return File(); }
};
class SDMMCFS {
 public:
  void end() {}
  bool begin(const char* = "/sdcard", bool = false) { return false; }
  sdcard_type_t cardType() { return CARD_NONE; }
  uint64_t totalBytes() { return 0; }
  uint64_t usedBytes() { return 0; }
  File open(const char*, const char* = FILE_READ) { return File(); }
  bool remove(const char*) { return true; }
};
extern SDMMCFS SD_MMC;
