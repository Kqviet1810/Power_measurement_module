#pragma once
#include <functional>
#include "WiFi.h"
#define CONTENT_LENGTH_UNKNOWN ((size_t)-1)
enum HTTPMethod { HTTP_ANY, HTTP_GET, HTTP_POST };
class WebServer {
 public:
  typedef std::function<void(void)> THandlerFunction;
  WebServer(int) {}
  void on(const char*, HTTPMethod, THandlerFunction) {}
  void onNotFound(THandlerFunction) {}
  void begin() {}
  void handleClient() {}
  String arg(const char*) { return String(); }
  bool hasArg(const char*) { return false; }
  void send(int, const char*, const String&) {}
  void send(int, const char*, const char*) {}
  void send_P(int, const char*, const char*) {}
  void sendHeader(const String&, const String&, bool = false) {}
  void setContentLength(size_t) {}
  void sendContent(const String&) {}
  WiFiClient client() { return WiFiClient(); }
};
