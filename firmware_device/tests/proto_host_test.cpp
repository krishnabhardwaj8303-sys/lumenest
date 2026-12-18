// Host-side driver for the protocol header. Modes (argv[1]):
//   frames : prints sample frames, one per line (checked by the Python parser)
//   crc    : reads lines from stdin, prints "<crc hex>" of each line (compared with zlib.crc32)
//   cmd    : reads lines from stdin, prints "<kind> <interval>" for each parsed command
#include <iostream>
#include <string>
#include <limits>
#include "../lumenest_stream/lumenest_proto.h"
using namespace lumenest_stream;
int main(int argc, char** argv) {
  std::string mode = argc > 1 ? argv[1] : "frames"; char buf[LS_MAX_LINE];
  if (mode == "frames") {
    LightReading L; L.status = SS_OK; L.clear = 20000; L.red = 800; L.green = 3000; L.blue = 14000; L.gain_x = 1; L.atime = 219; L.ambient_clear = -1;
    ImuReading I; I.status = SS_OK; I.ax = 0.01234; I.ay = -0.02; I.az = 0.99981;
    TempReading T; T.status = SS_OK; T.temp_c = 24.5127;
    if (build_hello(buf, sizeof buf, "lumenest-device/0.6", "MYOSA", "REAL", 1000, true, true, true) > 0) std::cout << buf << "\n";
    if (build_data(buf, sizeof buf, 0, 1000, "REAL", L, I, T) > 0) std::cout << buf << "\n";
    L.status = SS_NOT_RESPONDING; I.status = SS_BUS_ERROR; T.status = SS_TIMEOUT;
    if (build_data(buf, sizeof buf, 1, 2000, "REAL", L, I, T) > 0) std::cout << buf << "\n";
    L.status = SS_OK; L.clear = std::numeric_limits<float>::quiet_NaN(); I.status = SS_OK; T.status = SS_OK;           // NaN must never reach the wire
    if (build_data(buf, sizeof buf, 4294967295u, 4294967295u, "REAL", L, I, T) > 0) std::cout << buf << "\n";
    L.clear = 0; L.blue = 65535; L.status = SS_OK; I.az = -1.0; T.temp_c = -5.25;                                      // extremes
    if (build_data(buf, sizeof buf, 7, 7000, "REAL", L, I, T) > 0) std::cout << buf << "\n";
    if (build_pong(buf, sizeof buf, 5) > 0) std::cout << buf << "\n";
    if (build_error(buf, sizeof buf, "bad_config", "interval_ms must be 250..10000") > 0) std::cout << buf << "\n";
    char tiny[40]; std::cout << "tiny=" << build_data(tiny, sizeof tiny, 1, 1, "REAL", L, I, T) << "\n";             // overflow must fail cleanly
  } else {
    std::string line;
    while (std::getline(std::cin, line)) {
      if (mode == "crc") printf("%08x\n", (unsigned)crc32(line.c_str(), line.size()));
      else { Command c = parse_command(line.c_str()); printf("%d %u\n", (int)c.kind, (unsigned)c.interval_ms); }
    }
  }
  return 0;
}
