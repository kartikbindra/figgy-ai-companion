// Keeps the picture that was last sent to the screen.
#pragma once
#include <cstdint>
#include <cstring>
#include <vector>
struct SPISettings {
  SPISettings(int, int, int) {}
};
struct SPIClass {
  static std::vector<uint8_t> &sent() {
    static std::vector<uint8_t> bytes;
    return bytes;
  }
  explicit SPIClass(int) {}
  void begin(int, int, int, int) {}
  void beginTransaction(SPISettings) {}
  void endTransaction() {}
  void write(uint8_t) {}
  void writeBytes(const uint8_t *data, uint32_t size) { sent().insert(sent().end(), data, data + size); }
};
