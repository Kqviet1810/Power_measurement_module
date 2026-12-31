#pragma once
#include "Arduino.h"
enum wl_status_t { WL_IDLE_STATUS, WL_CONNECTED, WL_DISCONNECTED };
enum wifi_mode_t { WIFI_OFF, WIFI_STA, WIFI_AP, WIFI_AP_STA };
class IPAddress { public: String toString() const { return String("0.0.0.0"); } };
class WiFiClient { public: bool connected() { return false; } size_t write(const uint8_t*, size_t n) { return n; } bool connect(const char*, uint16_t, int32_t = 0) { return false; } void setNoDelay(bool) {} int available() { return 0; } int read() { return -1; } void stop() {} };
class WiFiClass {
 public:
  void persistent(bool) {}
  void setHostname(const char*) {}
  bool mode(wifi_mode_t) { return true; }
  int begin(const char*, const char* = 0) { return 0; }
  bool reconnect() { return true; }
  bool disconnect() { return true; }
  int scanNetworks() { return 0; }
  String SSID(int) { return String(); }
  int RSSI(int) { return 0; }
  int RSSI() { return 0; }
  void scanDelete() {}
  uint8_t softAPgetStationNum() { return 0; }
  bool softAP(const char*, const char* = 0) { return true; }
  wl_status_t status() { return WL_DISCONNECTED; }
  IPAddress localIP() { return IPAddress(); }
  IPAddress softAPIP() { return IPAddress(); }
};
extern WiFiClass WiFi;
