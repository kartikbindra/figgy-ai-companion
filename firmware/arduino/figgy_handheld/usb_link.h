// Carries requests to Figgy Desktop over the USB cable. scripts/figgy_usb.py on the PC answers them.
// Frame: 00 F1, number, status (2), size (2), payload, CRC-32 (4), low byte first. Everything else is plain text.
#pragma once

#include <Arduino.h>
#include <esp_rom_crc.h>

class UsbLink {
 public:
  static constexpr uint32_t BAUD = 460800;
  static constexpr size_t MAX_REPLY = 2048, MAX_BODY = 4096;

  bool begin() {
    mutex = xSemaphoreCreateMutex();
    return mutex;
  }

  // Returns the HTTP status, or 0 if the PC did not answer in time.
  int request(const char *method, const char *path, const uint8_t *body, size_t size,
              uint8_t *reply = nullptr, size_t capacity = 0, size_t *length = nullptr) {
    if (size > MAX_BODY) return 0;
    xSemaphoreTake(mutex, portMAX_DELAY);
    const size_t head = snprintf((char *)tx + 7, 128, "%s %s\n", method, path);
    if (head >= 128) {
      xSemaphoreGive(mutex);
      return 0;
    }
    memcpy(tx + 7 + head, body, size);
    const size_t payload = head + size;
    tx[0] = 0x00, tx[1] = 0xF1, tx[2] = ++number, tx[3] = tx[4] = 0;
    tx[5] = payload & 0xFF, tx[6] = payload >> 8;
    const uint32_t crc = esp_rom_crc32_le(0, tx + 2, 5 + payload);
    memcpy(tx + 7 + payload, &crc, 4);
    status = 0;
    out = reply, outSize = capacity, received = 0;
    waiting = true;
    Serial.write(tx, payload + 11);  // one write, so log lines cannot land inside it
    for (const uint32_t start = millis(); waiting && millis() - start < 2500;) {
      pump();
      if (waiting) delay(1);
    }
    waiting = false;
    const int result = status;
    if (length) *length = received;
    xSemaphoreGive(mutex);
    return result;
  }

  // Copies the next typed command, if there is one.
  bool command(char (&text)[42]) {
    if (xSemaphoreTake(mutex, 0) != pdTRUE) return false;  // a request is reading, and keeps the text for later
    if (!lineReady) pump();
    const bool ready = lineReady;
    if (ready) {
      strlcpy(text, line, sizeof(text));
      lineReady = false;
      lineSize = 0;
    }
    xSemaphoreGive(mutex);
    return ready;
  }

 private:
  SemaphoreHandle_t mutex = nullptr;
  uint8_t tx[7 + 128 + MAX_BODY + 4], rx[7 + MAX_REPLY + 4];
  uint8_t number = 0;
  uint8_t *out = nullptr;
  size_t outSize = 0, received = 0, have = 0, lineSize = 0;
  uint32_t lastByte = 0;
  int status = 0;
  bool waiting = false, lineReady = false;
  char line[42] = "";

  void pump() {
    uint8_t chunk[256];
    if (have && millis() - lastByte > 200) have = 0;  // the rest of that frame is not coming
    for (int n; (n = min((int)Serial.available(), (int)sizeof(chunk))) > 0;) {
      n = Serial.read(chunk, n);
      lastByte = millis();
      for (int i = 0; i < n; i++) feed(chunk[i]);
    }
  }

  void feed(uint8_t c) {
    if (have == 0 && c != 0x00) return text(c);
    if (have == 1 && c != 0xF1) {
      have = c == 0x00;
      return;
    }
    rx[have++] = c;
    if (have < 7) return;
    const size_t size = rx[5] | rx[6] << 8;
    if (size > MAX_REPLY) {
      have = 0;
      return;
    }
    if (have < size + 11) return;
    have = 0;
    uint32_t crc;
    memcpy(&crc, rx + 7 + size, 4);
    if (!waiting || rx[2] != number || crc != esp_rom_crc32_le(0, rx + 2, 5 + size)) return;
    status = rx[3] | rx[4] << 8;
    received = min(size, outSize);
    if (received) memcpy(out, rx + 7, received);
    waiting = false;
  }

  void text(uint8_t c) {
    if (lineReady) return;
    if (c == '\n' || c == '\r') {
      line[lineSize] = '\0';
      lineReady = lineSize > 0;
    } else if (lineSize < sizeof(line) - 1) {
      line[lineSize++] = c;
    }
  }
};
