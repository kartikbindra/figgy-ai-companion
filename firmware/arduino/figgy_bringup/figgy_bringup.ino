/*
 * Figgy handheld: wiring test sketch (draft)
 *
 * Board  : standard ESP32 DevKit (ESP32-D0WD / ESP32-WROOM-32), 30 or 38 pins
 * Wiring : open ../../wiring-guide.html
 *
 * Arduino IDE > Tools
 *   Board : ESP32 Dev Module   (leave the other settings at their defaults)
 *   Port  : the COM port of the board's USB serial chip (CP210x or CH340)
 *
 * If the upload sits at "Connecting...", hold the BOOT button until it starts writing.
 *
 * Open the Serial Monitor at 115200 baud and type:
 *   test : checks the LED, speaker, microphone and button one at a time
 *   echo : records a few seconds from the mic and plays it back on the speaker
 */

#include <Arduino.h>
#include <ESP_I2S.h>
#include <math.h>

#if !CONFIG_IDF_TARGET_ESP32
#error "These pins are for the classic ESP32. Select Tools > Board > ESP32 Dev Module."
#endif

// Leave at 0 for wiring tests. Set to 1 once Figgy Desktop's listener is running
// and secrets.h exists (copy secrets.example.h).
#ifndef FIGGY_ENABLE_LINK
#define FIGGY_ENABLE_LINK 0
#endif

#if FIGGY_ENABLE_LINK
#include <HTTPClient.h>
#include <WiFi.h>
#include "secrets.h"
#endif

// ---------------- Pins (GPIO numbers) ----------------
// Kept clear of the flash pins (6-11), the start-up pins (0, 2, 5, 12, 15),
// the USB serial pins (1, 3) and the PSRAM pins of WROVER boards (16, 17).
constexpr int PIN_BUTTON = 4;  // other side of the button goes to GND
constexpr int PIN_LED_R = 21;  // each LED color through its own 220 ohm resistor
constexpr int PIN_LED_G = 19;
constexpr int PIN_LED_B = 18;
constexpr int PIN_MIC_SCK = 32;  // INMP441
constexpr int PIN_MIC_WS = 33;
constexpr int PIN_MIC_SD = 35;   // input-only pin, which suits the mic's output
constexpr int PIN_AMP_LRC = 25;  // MAX98357A
constexpr int PIN_AMP_BCLK = 26;
constexpr int PIN_AMP_DIN = 27;

constexpr bool LED_COMMON_ANODE = false;  // true if the LED's long leg goes to 3V3

constexpr uint32_t SAMPLE_RATE = 16000;
constexpr int BLOCK = 256;  // 16 ms of audio

I2SClass mic;
I2SClass amp;
bool micReady = false;
bool ampReady = false;
int micSlot = 0;  // which half of each I2S frame carries the mic

// ---------------- LED and button ----------------
void setColor(uint8_t r, uint8_t g, uint8_t b) {
  if (LED_COMMON_ANODE) {
    r = 255 - r;
    g = 255 - g;
    b = 255 - b;
  }
  ledcWrite(PIN_LED_R, r);
  ledcWrite(PIN_LED_G, g);
  ledcWrite(PIN_LED_B, b);
}

bool buttonDown() {
  return digitalRead(PIN_BUTTON) == LOW;
}

// ---------------- Audio ----------------
void playTone(float hz, int ms) {
  static int16_t frames[BLOCK][2];
  const int total = SAMPLE_RATE * ms / 1000;
  const float step = 2.0f * PI * hz / SAMPLE_RATE;
  float angle = 0;
  for (int done = 0; done < total; done += BLOCK) {
    for (int i = 0; i < BLOCK; i++) {
      frames[i][0] = frames[i][1] = (int16_t)(sinf(angle) * 5000);
      angle += step;
    }
    amp.write(frames, sizeof(frames));
  }
}

bool readFrames(int32_t (*raw)[2]) {
  const size_t bytes = BLOCK * 2 * sizeof(int32_t);
  return mic.readBytes((char *)raw, bytes) == bytes;
}

// Reads one block from the mic as 16-bit samples.
bool readMic(int16_t *out) {
  static int32_t raw[BLOCK][2];
  if (!readFrames(raw)) return false;
  for (int i = 0; i < BLOCK; i++) out[i] = (int16_t)(raw[i][micSlot] >> 16);
  return true;
}

// The classic ESP32 does not always put a "left" mic in the first half of the
// frame, so use whichever half is actually changing.
void findMicSlot() {
  static int32_t raw[BLOCK][2];
  int64_t change[2] = {0, 0};
  for (int n = 0; n < 8; n++) {
    if (!readFrames(raw)) return;
    for (int i = 1; i < BLOCK; i++) {
      for (int s = 0; s < 2; s++) change[s] += llabs((int64_t)(raw[i][s] >> 8) - (raw[i - 1][s] >> 8));
    }
  }
  micSlot = change[1] > change[0] ? 1 : 0;
}

// Drops audio that was captured before now, including the mic's start-up noise.
void flushMic() {
  int16_t block[BLOCK];
  for (int i = 0; i < 20; i++) readMic(block);
  findMicSlot();
}

// Loudest swing heard over the given time, ignoring the mic's DC offset.
// Returns -1 if the I2S driver gives no data.
int listenPeak(int ms) {
  int16_t block[BLOCK];
  int peak = 0;
  for (int n = 0; n < ms / 16; n++) {
    if (!readMic(block)) return -1;
    long sum = 0;
    for (int i = 0; i < BLOCK; i++) sum += block[i];
    const int mean = sum / BLOCK;
    for (int i = 0; i < BLOCK; i++) peak = max(peak, abs(block[i] - mean));
  }
  return peak;
}

// ---------------- Self-test ----------------
void testLed() {
  Serial.println("\n[1/4] LED: watch for RED, then GREEN, then BLUE.");
  setColor(80, 0, 0);
  Serial.println("      now RED");
  delay(1200);
  setColor(0, 80, 0);
  Serial.println("      now GREEN");
  delay(1200);
  setColor(0, 0, 80);
  Serial.println("      now BLUE");
  delay(1200);
  setColor(0, 0, 0);
}

bool testSpeaker() {
  Serial.println("\n[2/4] Speaker: you should hear a low beep, then a high beep.");
  if (!ampReady) {
    Serial.println("      FAIL: the amplifier's I2S port did not start.");
    return false;
  }
  playTone(660, 350);
  delay(150);
  playTone(880, 350);
  delay(300);
  return true;
}

bool testMic() {
  Serial.println("\n[3/4] Mic: stay quiet for a moment...");
  if (!micReady) {
    Serial.println("      FAIL: the microphone's I2S port did not start.");
    return false;
  }
  flushMic();
  const int quiet = listenPeak(1000);
  setColor(0, 40, 0);
  Serial.println("      Now clap or talk loudly, close to the mic (3 seconds).");
  const int loud = listenPeak(3000);
  setColor(0, 0, 0);
  Serial.printf("      quiet level %d, loud level %d\n", quiet, loud);
  if (quiet < 0 || loud < 0) {
    Serial.println("      FAIL: no data from the I2S driver.");
  } else if (loud == 0) {
    Serial.println("      FAIL: pure silence. Check VDD->3V3, GND, SCK->32, WS->33, SD->35.");
  } else if (loud > 500 && loud > quiet * 3) {
    Serial.println("      PASS");
    return true;
  } else {
    Serial.println("      FAIL: no clear change. Check L/R->GND and SD->35, then try closer.");
  }
  return false;
}

bool testButton() {
  Serial.println("\n[4/4] Button: press it within 10 seconds.");
  if (buttonDown()) {
    Serial.println("      FAIL: reads as pressed already. Use two diagonally opposite legs.");
    return false;
  }
  const uint32_t start = millis();
  while (millis() - start < 10000) {
    if (buttonDown()) {
      delay(30);  // debounce
      if (buttonDown()) {
        setColor(36, 36, 36);
        Serial.println("      PASS");
        while (buttonDown() && millis() - start < 15000) delay(10);
        setColor(0, 0, 0);
        return true;
      }
    }
    delay(5);
  }
  Serial.println("      FAIL: no press seen. One leg->GPIO4, diagonal leg->GND.");
  return false;
}

void runSelfTest() {
  Serial.println("\n===== Figgy wiring test =====");
  testLed();
  const bool speakerStarted = testSpeaker();
  const bool micOk = testMic();
  const bool buttonOk = testButton();

  Serial.println("\n----- Result -----");
  Serial.println("LED     : check by eye  (red, green, blue in that order)");
  Serial.printf("Speaker : %s\n", speakerStarted ? "check by ear  (two beeps)" : "FAIL");
  Serial.printf("Mic     : %s\n", micOk ? "PASS" : "FAIL");
  Serial.printf("Button  : %s\n", buttonOk ? "PASS" : "FAIL");
}

// ---------------- Echo ----------------
void runEcho() {
  if (!micReady || !ampReady) {
    Serial.println("Audio did not start, so echo cannot run. Type test.");
    return;
  }
  // This chip has no spare PSRAM, so take the longest clip that fits in one block.
  int16_t *clip = nullptr;
  int seconds = 3;
  for (; seconds > 0; seconds--) {
    clip = (int16_t *)malloc(SAMPLE_RATE * seconds * sizeof(int16_t));
    if (clip) break;
  }
  if (!clip) {
    Serial.println("Not enough memory to record.");
    return;
  }
  const size_t total = SAMPLE_RATE * seconds;

  flushMic();
  setColor(0, 40, 0);
  Serial.printf("Recording for %d seconds. Talk now.\n", seconds);
  int16_t block[BLOCK];
  size_t count = 0;
  while (count < total && readMic(block)) {
    const size_t n = min((size_t)BLOCK, total - count);
    memcpy(clip + count, block, n * sizeof(int16_t));
    count += n;
  }

  long long sum = 0;
  for (size_t i = 0; i < count; i++) sum += clip[i];
  const int mean = count ? (int)(sum / (long long)count) : 0;
  int peak = 0;
  for (size_t i = 0; i < count; i++) peak = max(peak, abs(clip[i] - mean));

  // Speech is quiet at this mic's scale, so turn it up (at most 16 times).
  const int gain = peak ? constrain(12000 / peak, 1, 16) : 1;
  Serial.printf("Heard peak level %d. Playing back at %dx.\n", peak, gain);

  setColor(0, 6, 36);
  static int16_t frames[BLOCK][2];
  for (size_t at = 0; at < count; at += BLOCK) {
    for (int i = 0; i < BLOCK; i++) {
      const int value = at + i < count ? (clip[at + i] - mean) * gain : 0;
      frames[i][0] = frames[i][1] = (int16_t)constrain(value, -32768, 32767);
    }
    amp.write(frames, sizeof(frames));
  }
  delay(150);  // let the last samples play out
  setColor(0, 0, 0);
  free(clip);
  Serial.println("Done.");
}

// ---------------- Figgy Desktop link (scaffolding) ----------------
// Only the heartbeat is written. The server side is scripts/figgy_phone.py and
// scripts/figgy_link.py. The full handheld behavior is in firmware/main/, which
// is currently set up for an ESP32-S3.
#if FIGGY_ENABLE_LINK
void linkBegin() {
  WiFi.mode(WIFI_STA);
  WiFi.begin(FIGGY_WIFI_SSID, FIGGY_WIFI_PASSWORD);
  Serial.println("Joining Wi-Fi...");
}

void linkTick() {
  static uint32_t lastSent = 0;
  static int lastStatus = 0;
  if (WiFi.status() != WL_CONNECTED || millis() - lastSent < 2000) return;
  lastSent = millis();

  HTTPClient http;
  http.setConnectTimeout(1500);
  http.setTimeout(1500);
  if (!http.begin(String(FIGGY_URL) + "/api/device/heartbeat")) return;
  http.addHeader("Authorization", String("Bearer ") + FIGGY_DEVICE_TOKEN);
  http.addHeader("Content-Type", "application/json");
  const int status = http.POST("{\"phase\":\"idle\",\"timer\":null,\"stop\":null,\"finished\":null}");
  const String reply = status == 200 ? http.getString() : String();
  http.end();

  if (status == lastStatus) return;  // only report changes
  lastStatus = status;
  if (status == 200) Serial.println("Figgy link OK: " + reply);
  else if (status == 401) Serial.println("Figgy link: the device key was rejected.");
  else Serial.printf("Figgy link: cannot reach the listener (code %d).\n", status);
}

// TODO: POST /api/device/recording
//       application/octet-stream, 16 kHz mono 16-bit PCM, at most 8 seconds.
// TODO: GET  /api/device/audio/<activity id from the heartbeat reply>
//       24 kHz mono 16-bit WAV. Play it through amp.
#endif

// ---------------- Arduino entry points ----------------
void printHelp() {
  Serial.println("\nCommands: test (check every part), echo (record and play back)");
}

void setup() {
  Serial.begin(115200);
  delay(1500);  // give the Serial Monitor time to attach

  pinMode(PIN_BUTTON, INPUT_PULLUP);
  ledcAttach(PIN_LED_R, 1000, 8);
  ledcAttach(PIN_LED_G, 1000, 8);
  ledcAttach(PIN_LED_B, 1000, 8);
  setColor(0, 0, 0);

  mic.setPins(PIN_MIC_SCK, PIN_MIC_WS, -1, PIN_MIC_SD);
  micReady = mic.begin(I2S_MODE_STD, SAMPLE_RATE, I2S_DATA_BIT_WIDTH_32BIT, I2S_SLOT_MODE_STEREO);
  amp.setPins(PIN_AMP_BCLK, PIN_AMP_LRC, PIN_AMP_DIN);
  ampReady = amp.begin(I2S_MODE_STD, SAMPLE_RATE, I2S_DATA_BIT_WIDTH_16BIT, I2S_SLOT_MODE_STEREO);

  Serial.printf("\nFiggy bring-up sketch on %s\n", ESP.getChipModel());
  printHelp();
#if FIGGY_ENABLE_LINK
  linkBegin();
#endif
}

void loop() {
  if (Serial.available()) {
    String command = Serial.readStringUntil('\n');
    command.trim();
    command.toLowerCase();
    if (command == "test") runSelfTest();
    else if (command == "echo") runEcho();
    else if (command.length()) printHelp();
  }

  // Idle: dim teal. Holding the button lights white, so wiring is easy to poke at.
  if (buttonDown()) setColor(36, 36, 36);
  else setColor(0, 4, 4);

#if FIGGY_ENABLE_LINK
  linkTick();
#endif
  delay(10);
}
