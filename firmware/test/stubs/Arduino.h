// Bản giả tối thiểu của Arduino.h để kiểm tra cú pháp file .ino trên PC (KHÔNG phải lõi ESP32 thật).
#pragma once
#include <math.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <string>
#include <sys/time.h>
#include <time.h>
#define OUTPUT 1
#define HIGH 1
#define LOW 0
#define SERIAL_8N1 0x800001c
#ifndef ESP_ARDUINO_VERSION_MAJOR
#define ESP_ARDUINO_VERSION_MAJOR 3
#endif
#define PROGMEM
#define PGM_P const char*
uint32_t millis();
void delay(uint32_t);
void pinMode(int, int);
void digitalWrite(int, int);
void configTime(long, int, const char*, const char* = 0, const char* = 0);
class String {
 public:
  String() {}
  String(const char* s) : s_(s ? s : "") {}
  String(const std::string& s) : s_(s) {}
  String(int v) : s_(std::to_string(v)) {}
  String(unsigned v) : s_(std::to_string(v)) {}
  String(long v) : s_(std::to_string(v)) {}
  String(unsigned long v) : s_(std::to_string(v)) {}
  String(float v, int d = 2) { char b[40]; snprintf(b, sizeof b, "%.*f", d, v); s_ = b; }
  String(double v, int d = 2) { char b[40]; snprintf(b, sizeof b, "%.*f", d, v); s_ = b; }
  size_t length() const { return s_.size(); }
  const char* c_str() const { return s_.c_str(); }
  long toInt() const { return atol(s_.c_str()); }
  float toFloat() const { return (float)atof(s_.c_str()); }
  double toDouble() const { return atof(s_.c_str()); }
  int indexOf(const String& o) const { size_t p = s_.find(o.s_); return p == std::string::npos ? -1 : (int)p; }
  int lastIndexOf(char c) const { size_t p = s_.rfind(c); return p == std::string::npos ? -1 : (int)p; }
  String substring(unsigned from) const { return String(s_.substr(from)); }
  String substring(unsigned from, unsigned to) const { return String(s_.substr(from, to - from)); }
  void replace(const String& a, const String& b) { size_t p = 0; while ((p = s_.find(a.s_, p)) != std::string::npos) { s_.replace(p, a.s_.size(), b.s_); p += b.s_.size(); } }
  bool endsWith(const char* e) const { size_t n = strlen(e); return s_.size() >= n && s_.compare(s_.size() - n, n, e) == 0; }
  char operator[](size_t i) const { return s_[i]; }
  String& operator+=(const String& o) { s_ += o.s_; return *this; }
  String& operator+=(const char* o) { s_ += o; return *this; }
  String& operator+=(char c) { s_ += c; return *this; }
  friend String operator+(const String& a, const String& b) { return String(a.s_ + b.s_); }
  friend String operator+(const char* a, const String& b) { return String(std::string(a) + b.s_); }
  friend String operator+(const String& a, const char* b) { return String(a.s_ + b); }
 private:
  std::string s_;
};
class HardwareSerial {
 public:
  void begin(unsigned long, uint32_t = 0, int = -1, int = -1) {}
  void setRxBufferSize(size_t) {}
  void end() {}
  int available() { return 0; }
  int read() { return -1; }
  size_t write(const uint8_t*, size_t n) { return n; }
  void flush() {}
  void println(const char*) {}
  void println() {}
  void print(const char*) {}
  int printf(const char* f, ...) __attribute__((format(printf, 2, 3)));
};
extern HardwareSerial Serial, Serial2;
