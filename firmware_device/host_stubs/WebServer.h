#pragma once
#include <string>
enum HTTPMethod { HTTP_GET, HTTP_POST };
struct WebServer { WebServer(int) {} template <class F> void on(const char*, HTTPMethod, F) {} void begin() {} void handleClient() {}
  void send(int, const char*, const char*) {} std::string arg(const char*) { return ""; } };
