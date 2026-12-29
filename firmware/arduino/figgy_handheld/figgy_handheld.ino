/*
 * Figgy handheld: the full voice companion for a standard ESP32 DevKit
 * (ESP32-D0WD / ESP32-WROOM-32). Setup and wiring: ../../HANDHELD.md
 *
 * Tap the button and talk, then tap again. The recording streams to Figgy Desktop
 * over the USB cable or Wi-Fi, and the spoken reply plays on the speaker.
 *
 * Arduino IDE: Tools > Board > ESP32 Dev Module. Over USB, the PC launcher shows the log
 * and takes commands. Over Wi-Fi, use the Serial Monitor at 115200 baud. Type "help" for the commands.
 */

#include <Arduino.h>
#include <ESP_I2S.h>
#include <HTTPClient.h>
#include <WiFi.h>
#include <esp_wifi.h>
#include <freertos/stream_buffer.h>
#include <math.h>

#include "adpcm.h"
#include "display.h"
#include "faces.h"
#include "usb_link.h"
extern "C" {
#include "state.h"
}
#if __has_include("secrets.h")
#include "secrets.h"
#else
#include "secrets.example.h"
#endif

#if !CONFIG_IDF_TARGET_ESP32
#error "These pins are for the classic ESP32. Select Tools > Board > ESP32 Dev Module."
#endif

// ---------------- Settings ----------------
// true: everything goes through the USB cable and Wi-Fi stays off.
// false: Wi-Fi. Fill in secrets.h, and start the PC launcher with --wifi.
constexpr bool USB_LINK = true;
constexpr int PIN_BUTTON = 4;  // other side of the button or switch goes to GND
// true: on starts talking and off sends, for an on/off switch or a hold-to-talk button.
// false: tap to start, tap to send, hold for the Pomodoro. Needs a button that springs back.
constexpr bool ON_OFF_SWITCH = true;
// Three separate LEDs, optional. Each: pin -> 220 ohm -> long leg, short leg -> GND.
constexpr int PIN_LED_LISTEN = 21, PIN_LED_THINK = 19, PIN_LED_SPEAK = 18;
constexpr int PIN_MIC_SCK = 32, PIN_MIC_WS = 33, PIN_MIC_SD = 35;     // INMP441
constexpr int PIN_AMP_LRC = 25, PIN_AMP_BCLK = 26, PIN_AMP_DIN = 27;  // MAX98357A
constexpr Display::Pins TFT_PINS = {.sck = 22, .sda = 23, .cs = 5, .a0 = 17, .reset = 16};  // 1.8 inch ST7735

constexpr bool TFT_FLIP = false;             // true turns the picture upside down
constexpr bool TFT_SWAP_RED_BLUE = false;    // true if red shows as blue
constexpr uint8_t TFT_OFFSET_X = 0, TFT_OFFSET_Y = 0;  // try 1 and 2 if an edge shows colored specks
constexpr float MIC_GAIN = 5;                // raise if Figgy mishears quiet speech
constexpr int START_BEEP_MS = 3000;           // shows at power-on that the speaker works
constexpr int START_VOLUME = 70;             // percent; lower it if the board restarts during replies

constexpr uint32_t MIC_RATE = 16000, SPEAKER_RATE = 24000;  // fixed by Figgy Desktop
constexpr int BLOCK = 256;
// Audio travels as ADPCM, half a byte per sample.
constexpr size_t MAX_RECORDING = MIC_RATE / 2 * 24;      // 24 s; the PC accepts up to 25 s
constexpr size_t MIN_RECORDING = MIC_RATE / 2 / 4;       // ignore anything under 0.25 s
constexpr size_t BUFFER_BYTES = 48 * 1024;               // 6 s of mic or 4 s of reply
constexpr size_t PREBUFFER_BYTES = (USB_LINK ? 4 : 12) * 1024;  // 1 s to ride out Wi-Fi gaps; the cable needs a third of that
constexpr uint32_t LINK_GRACE_MS = USB_LINK ? 10000 : 45000;  // ride out gaps this long; the PC waits at least as long
constexpr uint32_t CLIP_RETRY_MS = 90000;                // keep trying to deliver a clip for this long
constexpr uint32_t REPLY_RETRY_MS = 60000;               // give up on a reply after this long without any sound
constexpr uint32_t SWITCH_ON_MS = 40, SWITCH_OFF_MS = 300;
constexpr uint32_t REPLY_TIMEOUT_MS = 180000;  // a local model can need 90 s for its first reply

// ---------------- Shared state ----------------
enum Work { QUIET, RECORDING, UPLOADING, WAITING, PLAYING };
enum BufferUse { BUFFER_FREE, BUFFER_MIC, BUFFER_SPEAKER };

static const char *const PHASE_NAMES[] = {"idle", "listening", "thinking", "speaking", "reconnecting", "offline"};

struct Shared {
  fg_timer timer = {};
  fg_link link = {};
  fg_phase remotePhase = FG_OFFLINE;
  Work work = QUIET;
  bool keepRecording = false, cancelUpload = false, cutShort = false;
  char activity[33] = "", offered[33] = "", playing[33] = "", stopped[33] = "", finished[33] = "", answer[33] = "";
  uint64_t workSince = 0, idleSince = 0, stopUntil = 0, noticeUntil = 0;
  char notice[22] = "";
} state;

SemaphoreHandle_t mutex;
struct Lock {
  Lock() { xSemaphoreTake(mutex, portMAX_DELAY); }
  ~Lock() { xSemaphoreGive(mutex); }
};

I2SClass mic, amp;
Display screen;
UsbLink usb;
bool micReady = false, ampReady = false, configured = false;
String linkHost;
uint16_t linkPort = 80;

// One buffer serves both directions, because Figgy never listens while it talks.
StreamBufferHandle_t audioBuffer;
volatile BufferUse bufferUse = BUFFER_FREE;
volatile bool speakerFlowing = false, micOpen = false;
volatile size_t captured = 0;
Adpcm micCodec, speakerCodec;
volatile uint32_t droppedSamples = 0, linkGaps = 0, longestGap = 0, wifiDrops = 0;
volatile bool wifiJoined = false;
volatile uint32_t radioSilence = 0, rejoins = 0;
// When the talking stopped, and how long after that the reply was first heard. In milliseconds, 0 when unknown.
volatile uint32_t talkEnded = 0, firstSound = 0;
volatile int micLevel = 0, clipPeak = 0, micSlot = 0, speakerLevel = 0;
volatile int volume = START_VOLUME;

struct Tone {
  uint16_t hz, ms;
};
QueueHandle_t tones;

uint64_t nowMs() {
  return esp_timer_get_time() / 1000;
}

// The next four expect the caller to hold the lock.
void setWork(Work work) {
  state.work = work;
  state.workSince = nowMs();
  state.idleSince = 0;
}

void setNotice(const char *text) {
  strlcpy(state.notice, text, sizeof(state.notice));
  state.noticeUntil = nowMs() + 3000;
  Serial.printf("[figgy] %s\n", text);
}

fg_phase devicePhase() {
  switch (state.work) {
    case RECORDING:  // show listening only while the mic is really on
      return micOpen || (state.keepRecording && nowMs() - state.workSince < 300) ? FG_LISTENING : FG_THINKING;
    case UPLOADING:
    case WAITING: return FG_THINKING;
    case PLAYING: return FG_SPEAKING;
    case QUIET: break;
  }
  if (!state.link.connected) return state.link.failures <= 2 ? FG_RECONNECTING : FG_OFFLINE;
  return state.remotePhase == FG_LISTENING ? FG_IDLE : state.remotePhase;
}

void stopReply() {
  const char *id = state.playing[0] ? state.playing : state.activity[0] ? state.activity : state.offered;
  if (id[0]) strlcpy(state.stopped, id, sizeof(state.stopped));
  state.stopUntil = nowMs() + 8000;
  state.cutShort = true;
  if (state.work == WAITING || state.work == PLAYING) setWork(QUIET);
  state.remotePhase = FG_IDLE;
}

// While the user is talking or sending, any reply still running on the PC is an old one.
void stopOldReply() {
  if (!state.activity[0] || !strcmp(state.stopped, state.activity) || !strcmp(state.finished, state.activity)) return;
  strlcpy(state.stopped, state.activity, sizeof(state.stopped));
  state.stopUntil = nowMs() + 8000;
}

// Everything the button does, also reachable from the Serial Monitor.
void tap() {
  Lock lock;
  if (state.work == RECORDING) {
    state.keepRecording = false;
    micOpen = false;  // stop at once, even if the upload is behind
  } else if (state.work == QUIET) {
    if (!micReady) setNotice("Mic did not start");
    else if (!state.link.connected) setNotice("PC not connected");
    else if (state.remotePhase == FG_OFFLINE) setNotice("Open Figgy on PC");
    else {
      setWork(RECORDING);
      state.keepRecording = true;
      state.cancelUpload = false;
      state.noticeUntil = 0;
    }
  }
}

// ---------------- LEDs ----------------
void setLeds(int listen, int think, int speak) {
  ledcWrite(PIN_LED_LISTEN, listen);
  ledcWrite(PIN_LED_THINK, think);
  ledcWrite(PIN_LED_SPEAK, speak);
}

// The LEDs are all one color, so position and movement show the state.
void showLeds(fg_phase phase, bool pressed, bool timerPaused, uint64_t now) {
  constexpr int ON = 90, DIM = 6;
  const bool slow = now % 1000 < 500;
  if (pressed) return setLeds(ON, ON, ON);
  switch (phase) {
    case FG_LISTENING: return setLeds(ON, 0, 0);
    case FG_THINKING: return setLeds(0, now % 400 < 200 ? ON : DIM, 0);
    case FG_SPEAKING: return setLeds(0, 0, min(255, DIM + speakerLevel / 80));  // follows the voice
    case FG_IDLE:
      if (timerPaused) return setLeds(slow ? ON : 0, 0, slow ? ON : 0);
      return setLeds(0, DIM, 0);
    case FG_RECONNECTING: {  // one light running across
      const int step = now / 200 % 3;
      return setLeds(step == 0 ? ON : 0, step == 1 ? ON : 0, step == 2 ? ON : 0);
    }
    case FG_OFFLINE: return setLeds(slow ? ON : 0, slow ? ON : 0, slow ? ON : 0);
  }
}

// ---------------- Microphone ----------------
// Runs all the time so the mic stays settled. Samples are kept only while recording.
void micTask(void *) {
  static int32_t raw[BLOCK][2];
  static int16_t pcm[BLOCK];
  float lastIn = 0, lastOut = 0;
  float change[2] = {0, 0};
  while (true) {
    if (mic.readBytes((char *)raw, sizeof(raw)) != sizeof(raw)) {
      vTaskDelay(pdMS_TO_TICKS(20));
      continue;
    }
    // The classic ESP32 can swap the two halves of a frame, so follow the one that moves.
    for (int slot = 0; slot < 2; slot++) {
      float sum = 0;
      for (int i = 1; i < BLOCK; i++) sum += fabsf((float)(raw[i][slot] >> 8) - (float)(raw[i - 1][slot] >> 8));
      change[slot] = change[slot] * 0.9f + sum * 0.1f;
    }
    if (change[1 - micSlot] > change[micSlot] * 3) micSlot = 1 - micSlot;
    int peak = 0;
    for (int i = 0; i < BLOCK; i++) {
      const float in = (float)(raw[i][micSlot] >> 8) / 256;
      lastOut = in - lastIn + 0.98f * lastOut;  // removes the mic's DC offset and low rumble
      lastIn = in;
      const int value = constrain((int)(lastOut * MIC_GAIN), -32768, 32767);
      pcm[i] = value;
      peak = max(peak, abs(value));
    }
    micLevel = max(peak, micLevel * 7 / 8);
    if (bufferUse == BUFFER_MIC && micOpen) {
      clipPeak = max((int)clipPeak, peak);
      if (xStreamBufferSpacesAvailable(audioBuffer) < BLOCK / 2) {
        droppedSamples = droppedSamples + BLOCK;
        continue;
      }
      static uint8_t packed[BLOCK / 2];
      for (int i = 0; i < BLOCK / 2; i++) {
        const uint8_t high = micCodec.encode(pcm[i * 2]) << 4;
        packed[i] = high | micCodec.encode(pcm[i * 2 + 1]);
      }
      xStreamBufferSend(audioBuffer, packed, sizeof(packed), 0);
      captured = captured + sizeof(packed);
      if (captured >= MAX_RECORDING) micOpen = false;
    }
  }
}

// ---------------- Speaker ----------------
// Always feeds the amplifier: a reply, a tone, or silence.
void speakerTask(void *) {
  static int16_t mono[BLOCK], frames[BLOCK][2];
  Tone tone = {0, 0};
  uint32_t toneLeft = 0, toneTotal = 1;
  float angle = 0;
  while (true) {
    memset(mono, 0, sizeof(mono));
    if (speakerFlowing && bufferUse == BUFFER_SPEAKER) {
      static uint8_t packed[BLOCK / 2];
      const size_t count = xStreamBufferReceive(audioBuffer, packed, sizeof(packed), 0);
      if (count && talkEnded && !firstSound) firstSound = max<uint32_t>(1, millis() - talkEnded);
      for (size_t i = 0; i < count; i++) {
        mono[i * 2] = speakerCodec.decode(packed[i] >> 4);
        mono[i * 2 + 1] = speakerCodec.decode(packed[i] & 15);
      }
    } else {
      if (!toneLeft && xQueueReceive(tones, &tone, 0) == pdTRUE) {
        toneLeft = toneTotal = max<uint32_t>(1, SPEAKER_RATE * tone.ms / 1000);
        angle = 0;
      }
      for (int i = 0; i < BLOCK && toneLeft; i++, toneLeft--) {
        const float fade = min(1.0f, min(toneLeft, toneTotal - toneLeft) / 240.0f);  // no clicks
        mono[i] = tone.hz ? (int16_t)(sinf(angle) * 9000 * fade) : 0;
        angle += 2 * PI * tone.hz / SPEAKER_RATE;
        if (angle > 2 * PI) angle -= 2 * PI;
      }
    }
    int peak = 0;
    for (int i = 0; i < BLOCK; i++) {
      peak = max(peak, abs((int)mono[i]));
      frames[i][0] = frames[i][1] = (int16_t)((int)mono[i] * volume / 100);
    }
    speakerLevel = max(peak, speakerLevel * 3 / 4);
    if (!ampReady || amp.write((const uint8_t *)frames, sizeof(frames)) != sizeof(frames)) vTaskDelay(pdMS_TO_TICKS(10));
  }
}

void playTone(uint16_t hz, uint16_t ms) {
  const Tone tone = {hz, ms};
  xQueueSend(tones, &tone, 0);
}

// Hands the buffer to its next user once the audio tasks have let go of it.
void claimBuffer(BufferUse use) {
  bufferUse = BUFFER_FREE;
  speakerFlowing = false;
  micOpen = false;
  vTaskDelay(pdMS_TO_TICKS(30));
  xStreamBufferReset(audioBuffer);
  micCodec.reset();
  speakerCodec.reset();
  captured = 0;
  bufferUse = use;
}

// ---------------- Recording: mic to PC ----------------
bool stillRecording() {
  Lock lock;
  return state.work == RECORDING && state.keepRecording;
}

int sendBlock(HTTPClient &http, NetworkClient &client, uint32_t clip, size_t offset, uint8_t *data, size_t size, bool last) {
  char path[64];
  snprintf(path, sizeof(path), "/api/device/clip/%08x?offset=%u&last=%d", (unsigned)clip, (unsigned)offset, last);
  if (USB_LINK) return usb.request("POST", path, data, size);
  if (!http.begin(client, linkHost, linkPort, path)) return 0;
  http.addHeader("Authorization", String("Bearer ") + FIGGY_DEVICE_TOKEN);
  http.addHeader("Content-Type", "audio/x-ima-adpcm");
  const uint32_t started = millis();
  const int status = http.POST(data, size);
  noteRequest(status, started);
  if (status > 0) http.getString();  // empties the reply so the connection can be used again
  http.end();
  if (status <= 0) client.stop();
  return status;
}

// Sends the clip in numbered blocks while it is being spoken. A block is kept until the PC confirms it,
// so a Wi-Fi gap delays the clip and the mic carries on into the buffer.
void recordAndSend() {
  droppedSamples = 0;
  clipPeak = 0;
  claimBuffer(BUFFER_MIC);
  talkEnded = 0;
  firstSound = 0;
  micOpen = stillRecording();
  const uint32_t clip = esp_random();
  NetworkClient client;
  HTTPClient http;
  http.setReuse(true);
  http.setConnectTimeout(1500);
  http.setTimeout(2500);
  static uint8_t block[4096];
  size_t total = 0;
  unsigned retries = 0;
  bool open = true, last = false;
  int status = 0;
  while (!last) {
    if (open && !micOpen) {
      open = false;
      if (!talkEnded) talkEnded = millis();  // the switch sets it itself, to the moment it moved
      vTaskDelay(pdMS_TO_TICKS(20));  // the mic has stopped, so send what is left
    }
    const size_t waiting = xStreamBufferBytesAvailable(audioBuffer);
    if (open && waiting < 2048) {
      vTaskDelay(pdMS_TO_TICKS(10));
      continue;
    }
    const size_t count = min(waiting, sizeof(block));
    if (count) xStreamBufferReceive(audioBuffer, block, count, 0);
    last = !open && count == waiting;
    if (last) {
      Lock lock;
      if (total + count < MIN_RECORDING) {
        bufferUse = BUFFER_FREE;
        setNotice("Too short, try again");
        setWork(QUIET);
        return;
      }
      setWork(UPLOADING);
    }
    const uint32_t since = millis();
    while (true) {
      status = sendBlock(http, client, clip, total, block, count, last);
      if (status == (last ? 202 : 200)) break;
      retries++;
      Lock lock;
      if (status == 409) stopOldReply();
      const bool rejected = status > 0 && status != 409 && status < 500;
      if (rejected || state.cancelUpload || millis() - since > CLIP_RETRY_MS) {
        micOpen = false;
        bufferUse = BUFFER_FREE;
        Serial.printf("[figgy] Clip not delivered (code %d after %u retries).\n", status, retries);
        if (!state.cancelUpload) {
          setNotice(status == 409 ? "Figgy is busy" : status == 401 ? "Device key rejected" : "Could not send");
        }
        setWork(QUIET);
        return;
      }
      xSemaphoreGive(mutex);  // let the other tasks run while this one waits
      delay(status == 409 ? 500 : 150);
      xSemaphoreTake(mutex, portMAX_DELAY);
    }
    total += count;
  }
  bufferUse = BUFFER_FREE;
  Serial.printf("[figgy] Sent %.1f s of audio, %u retries, dropped %u samples, loudest %d.\n", total * 2.0f / MIC_RATE,
                retries, (unsigned)droppedSamples, clipPeak);
  Lock lock;
  if (total >= MAX_RECORDING) setNotice("That was the limit");
  setWork(WAITING);
}

// ---------------- Reply: PC to speaker ----------------
bool stillPlaying() {
  Lock lock;
  return state.work == PLAYING;
}

bool readFully(NetworkClient &client, uint8_t *out, size_t size) {
  uint32_t last = millis();
  while (size) {
    const int count = client.available() ? client.read(out, size) : 0;
    if (count > 0) {
      out += count;
      size -= count;
      last = millis();
    } else if (!stillPlaying() || millis() - last > 3000 || !client.connected()) {
      return false;
    } else {
      delay(4);
    }
  }
  return true;
}

// Queues sound for the speaker. Returns false if the reply was stopped.
bool queueSound(const uint8_t *data, size_t size) {
  for (size_t at = 0; at < size && stillPlaying();) {
    at += xStreamBufferSend(audioBuffer, data + at, size - at, pdMS_TO_TICKS(50));
    if (xStreamBufferBytesAvailable(audioBuffer) >= PREBUFFER_BYTES) speakerFlowing = true;
  }
  return stillPlaying();
}

void finishSound() {
  speakerFlowing = true;  // short replies never reach the prebuffer mark
  while (stillPlaying() && xStreamBufferBytesAvailable(audioBuffer)) delay(10);
  if (stillPlaying()) delay(80);  // let the last samples leave the amplifier
  claimBuffer(BUFFER_FREE);
}

// Over USB the reply comes in numbered pieces. One shorter than asked for is the last, unless its status is 206:
// then the PC is still writing the reply, and this is all the sound there is so far.
bool fetchReplyUsb(const char *id) {
  static uint8_t packet[UsbLink::MAX_REPLY];
  size_t done = 0;
  unsigned retries = 0;
  bool complete = false, started = false;
  uint32_t progress = millis();
  while (stillPlaying() && !complete && millis() - progress < REPLY_RETRY_MS) {
    char path[112];
    snprintf(path, sizeof(path), "/api/device/audio/%s?codec=adpcm&offset=%u&limit=%u", id, (unsigned)done, (unsigned)sizeof(packet));
    size_t count = 0;
    const int status = usb.request("GET", path, nullptr, 0, packet, sizeof(packet), &count);
    if (status >= 400 && status < 500) {
      Serial.printf("[figgy] Reply audio unavailable (%d).\n", status);
      break;
    }
    if (status != 200 && status != 206) {
      retries++;
      if (!xStreamBufferBytesAvailable(audioBuffer)) speakerFlowing = false;  // collect a second of sound again
      delay(100);
      continue;
    }
    if (!started) claimBuffer(BUFFER_SPEAKER);
    started = true;
    if (!queueSound(packet, count)) break;
    done += count;
    if (count) progress = millis();
    if (status == 206) {
      speakerFlowing = true;  // whole sentences arrive at once, so nothing is gained by collecting more
      if (!count) delay(20);
      continue;
    }
    complete = count < sizeof(packet);
  }
  if (started) {
    finishSound();
    Serial.printf("[figgy] Played %.1f s%s, %u retries.\n", done * 2.0f / SPEAKER_RATE, complete ? "" : ", stopped early", retries);
    if (firstSound) Serial.printf("[figgy] First sound %.2f s after you stopped talking.\n", firstSound / 1000.0f);
  }
  return complete;
}

// Plays the reply while it downloads. After a Wi-Fi gap it carries on from the same place.
bool fetchReply(const char *id) {
  if (USB_LINK) return fetchReplyUsb(id);
  static uint8_t packet[1024];
  size_t done = 0, total = 0;
  unsigned resumes = 0;
  uint32_t progress = millis();
  while (stillPlaying() && (!total || done < total) && millis() - progress < REPLY_RETRY_MS) {
    NetworkClient client;
    HTTPClient http;
    http.setConnectTimeout(1500);
    http.setTimeout(4000);
    if (!http.begin(client, linkHost, linkPort, String("/api/device/audio/") + id + "?codec=adpcm&offset=" + done)) break;
    http.addHeader("Authorization", String("Bearer ") + FIGGY_DEVICE_TOKEN);
    const uint32_t started = millis();
    const int status = http.GET();
    noteRequest(status, started);
    const int size = http.getSize();
    if (status != 200 || size <= 0) {
      http.end();
      if (status >= 400 && status < 500) {
        Serial.printf("[figgy] Reply audio unavailable (%d).\n", status);
        break;
      }
      resumes++;
      delay(200);
      continue;
    }
    if (!total) {
      total = size;
      Serial.printf("[figgy] Playing a %.1f s reply.\n", total * 2.0f / SPEAKER_RATE);
      claimBuffer(BUFFER_SPEAKER);
    }
    while (done < total) {
      const size_t count = min(total - done, sizeof(packet));
      if (!readFully(client, packet, count)) break;
      if (!queueSound(packet, count)) break;
      done += count;
      progress = millis();
    }
    http.end();
    if (done < total) {
      resumes++;
      if (!xStreamBufferBytesAvailable(audioBuffer)) speakerFlowing = false;  // collect a second of sound again
    }
  }
  if (total) {
    finishSound();
    Serial.printf("[figgy] Played %.1f of %.1f s, %u resumes.\n", done * 2.0f / SPEAKER_RATE, total * 2.0f / SPEAKER_RATE, resumes);
  }
  return total && done == total;
}

void audioTask(void *) {
  char last[33] = "";
  while (true) {
    bool record, play;
    {
      Lock lock;
      record = state.work == RECORDING;
      play = !record && state.work != UPLOADING && ampReady && state.offered[0] && strcmp(last, state.offered)
             && strcmp(state.stopped, state.offered);
      if (play) {
        strlcpy(last, state.offered, sizeof(last));
        strlcpy(state.playing, last, sizeof(state.playing));
        if (talkEnded && !firstSound) strlcpy(state.answer, last, sizeof(state.answer));
        setWork(PLAYING);
      }
    }
    if (record) {
      recordAndSend();
    } else if (play) {
      const bool complete = fetchReply(last);
      Lock lock;
      if (!complete && state.work == PLAYING) {
        setNotice("Reply cut off");
        state.cutShort = true;
      }
      if (state.work == PLAYING) setWork(QUIET);
      state.playing[0] = '\0';
      strlcpy(state.finished, last, sizeof(state.finished));
    }
    vTaskDelay(pdMS_TO_TICKS(20));
  }
}

// The radio sometimes stops receiving while it still reports a good connection. Joining again clears it.
void rejoinWifi() {
  wifiJoined = false;  // on purpose, so not a drop
  WiFi.disconnect();
  WiFi.begin(FIGGY_WIFI_SSID, FIGGY_WIFI_PASSWORD);
}

// Call after every request. A request that runs into silence, not an error, hints that the radio is stuck.
void noteRequest(int status, uint32_t started) {
  if (status > 0) radioSilence = 0;
  else if (millis() - started >= 1400) radioSilence = radioSilence + 1;
}

// ---------------- Heartbeat ----------------
// Reads one flat string field. Anything else, including null, comes back empty.
String field(const String &json, const char *name) {
  const String key = String("\"") + name + "\":\"";
  const int start = json.indexOf(key);
  if (start < 0) return "";
  const int from = start + key.length();
  const int end = json.indexOf('"', from);
  return end < 0 ? String() : json.substring(from, end);
}

void readId(const String &json, const char *name, char (&out)[33]) {
  const String value = field(json, name);
  strlcpy(out, value.length() == 32 ? value.c_str() : "", sizeof(out));
}

String heartbeatBody() {
  Lock lock;
  const uint64_t now = nowMs();
  char timer[100] = "null", stop[36] = "null", finished[36] = "null", heard[72] = "null", body[430];
  if (state.timer.phase != FG_NO_TIMER) {
    snprintf(timer, sizeof(timer), "{\"kind\":\"pomodoro\",\"phase\":\"%s\",\"paused\":%s,\"remaining\":%u}",
             state.timer.phase == FG_FOCUS ? "focus" : "break", state.timer.paused ? "true" : "false",
             fg_timer_seconds(&state.timer, now));
  }
  if (state.stopped[0] && now < state.stopUntil) snprintf(stop, sizeof(stop), "\"%s\"", state.stopped);
  if (state.finished[0]) snprintf(finished, sizeof(finished), "\"%s\"", state.finished);
  const uint32_t sound = firstSound;
  if (sound && state.answer[0]) {
    snprintf(heard, sizeof(heard), "{\"activity\":\"%s\",\"ms\":%u}", state.answer, (unsigned)min<uint32_t>(sound, 600000));
  }
  snprintf(body, sizeof(body), "{\"phase\":\"%s\",\"timer\":%s,\"stop\":%s,\"finished\":%s,\"first_sound\":%s}",
           PHASE_NAMES[devicePhase()], timer, stop, finished, heard);
  return body;
}

void applyHeartbeat(bool success, const String &json) {
  Lock lock;
  const uint64_t now = nowMs();
  static uint64_t lastSuccess = 0;
  if (success) {
    if (state.link.connected) longestGap = max((uint32_t)longestGap, (uint32_t)(now - lastSuccess));
    lastSuccess = now;
  } else if (state.link.connected && now - lastSuccess < LINK_GRACE_MS) {
    state.link.retry_at = now + 500;  // a short gap, not a lost PC
    return;
  }
  fg_link_result(&state.link, success, now);
  state.link.retry_at = min(state.link.retry_at, now + 2000);
  if (!success) {
    state.activity[0] = state.offered[0] = '\0';
    if (state.work == WAITING && state.link.failures >= 4) {
      setNotice("Lost the PC");
      setWork(QUIET);
    }
    return;
  }
  state.remotePhase = FG_OFFLINE;
  const String phase = field(json, "phase");
  for (int i = 0; i < 6; i++) {
    if (phase == PHASE_NAMES[i]) state.remotePhase = (fg_phase)i;
  }
  char stopped[33];
  readId(json, "activity", state.activity);
  readId(json, "audio", state.offered);
  readId(json, "stop", stopped);
  if (state.playing[0] && !strcmp(stopped, state.playing)) {
    strlcpy(state.stopped, stopped, sizeof(state.stopped));
    state.cutShort = true;
    if (state.work == PLAYING) setWork(QUIET);
  }
  if (state.activity[0] && (!strcmp(stopped, state.activity) || !strcmp(state.stopped, state.activity))) {
    state.remotePhase = FG_IDLE;
    if (state.work == WAITING) setWork(QUIET);
  }
  if (state.work == RECORDING) stopOldReply();
  if (state.work == QUIET && !state.activity[0]) state.link.retry_at = now + 1000;  // nothing is happening
  if (USB_LINK && state.work == WAITING) state.link.retry_at = now + 100;  // the reply should start as soon as it is there
  // The PC went back to idle without a reply: it heard no speech, or the reply failed.
  if (state.work == WAITING) {
    if (state.activity[0] || state.offered[0] || state.remotePhase == FG_THINKING) state.idleSince = 0;
    else if (!state.idleSince) state.idleSince = now;
    else if (now - state.idleSince > 8000) {
      setNotice("Didn't catch that");
      setWork(QUIET);
    }
  }
}

// The narrow channel picks up less of the neighbors' networks, and speech needs little speed.
void tuneRadio(arduino_event_id_t, arduino_event_info_t) {
  esp_wifi_set_bandwidth(WIFI_IF_STA, WIFI_BW20);
}

void onWifiDrop(arduino_event_id_t, arduino_event_info_t info) {
  const int reason = info.wifi_sta_disconnected.reason;
  static int last = -1;
  if (wifiJoined) wifiDrops = wifiDrops + 1;
  wifiJoined = false;
  if (reason == last) return;  // it retries often, so report only changes
  last = reason;
  const char *hint = reason == WIFI_REASON_NO_AP_FOUND ? "network not found; it must be 2.4 GHz"
                     : reason == WIFI_REASON_4WAY_HANDSHAKE_TIMEOUT || reason == WIFI_REASON_HANDSHAKE_TIMEOUT
                         || reason == WIFI_REASON_AUTH_FAIL || reason == WIFI_REASON_MIC_FAILURE
                       ? "the password is probably wrong"
                       : "will keep trying";
  Serial.printf("[wifi] Dropped: %s (%s).\n", WiFi.disconnectReasonName((wifi_err_reason_t)reason), hint);
}

void cableTask(void *) {
  static uint8_t reply[600];
  int lastStatus = -1;
  while (true) {
    uint64_t retryAt;
    {
      Lock lock;
      retryAt = state.link.retry_at;
    }
    if (nowMs() >= retryAt) {
      const String body = heartbeatBody();
      size_t length = 0;
      const int status = usb.request("POST", "/api/device/heartbeat", (const uint8_t *)body.c_str(), body.length(),
                                     reply, sizeof(reply) - 1, &length);
      reply[length] = '\0';
      if (status != 200) linkGaps = linkGaps + 1;
      if (status != lastStatus) {
        if (status == 200) Serial.println("[link] Figgy Desktop connected.");
        else Serial.printf("[link] No answer from Figgy Desktop (code %d).\n", status);
        lastStatus = status;
      }
      applyHeartbeat(status == 200 && reply[0] == '{', (const char *)reply);
    }
    vTaskDelay(pdMS_TO_TICKS(50));
  }
}

void networkTask(void *) {
  NetworkClient client;
  HTTPClient http;
  http.setReuse(true);
  http.setConnectTimeout(1500);
  http.setTimeout(2000);
  int lastStatus = 0;
  uint64_t lastGood = 0;
  wl_status_t lastWifi = WL_IDLE_STATUS;
  while (true) {
    const wl_status_t wifi = WiFi.status();
    if (wifi != lastWifi) {
      lastWifi = wifi;
      if (wifi == WL_CONNECTED) {
        wifiJoined = true;
        Serial.printf("[wifi] Connected as %s, signal %d dBm.\n", WiFi.localIP().toString().c_str(), WiFi.RSSI());
      } else if (wifi == WL_NO_SSID_AVAIL) {
        Serial.println("[wifi] Network not found. The ESP32 only sees 2.4 GHz networks. Check the name too.");
      } else {
        Serial.printf("[wifi] Not connected (status %d). Check the password if this repeats.\n", wifi);
      }
      lastStatus = 0;
    }
    static uint64_t joinAt = 15000;
    if (wifi == WL_CONNECTED) {
      joinAt = nowMs() + 15000;
    } else if (nowMs() >= joinAt) {  // the automatic retry gives up after some failures
      joinAt = nowMs() + 15000;
      rejoinWifi();
    }
    static uint64_t unstickAt = 0;
    static uint32_t unstickWait = 8000;
    if (nowMs() - lastGood < 2000) unstickWait = 8000;
    if (wifi == WL_CONNECTED && radioSilence >= 3 && nowMs() >= unstickAt) {
      Serial.println("[wifi] Nothing is coming in, so joining again.");
      rejoins = rejoins + 1;
      radioSilence = 0;
      rejoinWifi();
      unstickAt = nowMs() + unstickWait;
      unstickWait = min(unstickWait * 2, (uint32_t)30000);  // the PC may simply be off
      continue;
    }
    uint64_t retryAt;
    {
      Lock lock;
      retryAt = state.link.retry_at;
    }
    if (nowMs() >= retryAt) {
      int status = 0;
      String reply;
      if (wifi == WL_CONNECTED && http.begin(client, linkHost, linkPort, "/api/device/heartbeat")) {
        http.addHeader("Authorization", String("Bearer ") + FIGGY_DEVICE_TOKEN);
        http.addHeader("Content-Type", "application/json");
        const uint32_t started = millis();
        status = http.POST(heartbeatBody());
        noteRequest(status, started);
        if (status == 200) reply = http.getString();
        http.end();
        if (status != 200) client.stop();
        if (status < 0) linkGaps = linkGaps + 1;
        bool connected;
        {
          Lock lock;
          connected = state.link.connected && nowMs() - lastGood < LINK_GRACE_MS;
        }
        if (status == 200) lastGood = nowMs();
        if (status != lastStatus && (status > 0 || !connected)) {
          if (status == 200) Serial.println("[link] Figgy Desktop connected.");
          else if (status == 401) Serial.println("[link] The device key was rejected. Upload again with the current secrets.h.");
          else Serial.printf("[link] Cannot reach %s:%u (code %d).\n", linkHost.c_str(), linkPort, status);
          lastStatus = status;
        }
      }
      applyHeartbeat(status == 200 && reply.startsWith("{"), reply);
    }
    vTaskDelay(pdMS_TO_TICKS(50));
  }
}

bool parseUrl() {
  const String url = FIGGY_URL;
  if (!url.startsWith("http://") || !strcmp(FIGGY_WIFI_SSID, "your-wifi-name") || strlen(FIGGY_DEVICE_TOKEN) < 24) return false;
  linkHost = url.substring(7);
  const int colon = linkHost.indexOf(':');
  if (colon > 0) {
    linkPort = linkHost.substring(colon + 1).toInt();
    linkHost = linkHost.substring(0, colon);
  }
  return linkHost.length() && linkPort;
}

// ---------------- Face ----------------
FacePainter painter(screen);
constexpr uint32_t TOUR_MS = 4500;  // how long the "faces" command shows each one
uint64_t tourFrom = 0;

// The face fills the screen. Words appear only for a notice, a missing PC or a running timer.
void drawScreen(uint64_t now) {
  if (!screen.ready) return;
  static FacePicker picker;
  fg_phase phase;
  char notice[22] = "", hint[22] = "", corner[12] = "";
  bool timerPaused, playingHere;
  {
    Lock lock;
    phase = devicePhase();
    if (phase == FG_LISTENING || phase == FG_THINKING) state.cutShort = false;  // a new reply is coming
    picker.update(phase, state.cutShort, volume == 0, now);
    playingHere = state.work == PLAYING;
    timerPaused = state.timer.paused;
    if (state.timer.phase != FG_NO_TIMER) {
      const unsigned left = fg_timer_seconds(&state.timer, now);
      snprintf(corner, sizeof(corner), "%s%02u:%02u", state.timer.phase == FG_FOCUS ? "" : "rest ", left / 60 % 100, left % 60);
    }
    if (now < state.noticeUntil) strlcpy(notice, state.notice, sizeof(notice));
    if (phase == FG_RECONNECTING || phase == FG_OFFLINE) {
      strlcpy(hint, !configured ? "Fill in secrets.h"
                    : USB_LINK || state.link.connected ? "Open Figgy on PC"
                    : WiFi.status() != WL_CONNECTED ? "Joining Wi-Fi" : "Looking for PC", sizeof(hint));
    }
  }

  Face face = picker.face;
  float seconds = (now - picker.since) % 3600000 / 1000.0f;  // starts over every hour, so it stays exact
  float level = 0;
  if (phase == FG_LISTENING || phase == FG_THINKING || phase == FG_SPEAKING) tourFrom = 0;
  const uint64_t shown = tourFrom ? (now - tourFrom) / TOUR_MS : FACE_COUNT;
  if (shown < FACE_COUNT) {
    face = (Face)shown;
    seconds = (now - tourFrom) % TOUR_MS / 1000.0f;
    level = face == Face::Listening ? 1 : FacePainter::pretendVoice(seconds);
    strlcpy(hint, FACE_NAMES[shown], sizeof(hint));
  } else {
    tourFrom = 0;
    if (face == Face::Listening) level = micLevel / 6000.0f;
    else if (face == Face::Roasting) level = playingHere ? speakerLevel / 13000.0f : FacePainter::pretendVoice(seconds);
  }
  painter.draw(face, seconds, constrain(level, 0.0f, 1.0f));

  if (corner[0] && (!timerPaused || now % 1000 < 600)) {
    const int width = strlen(corner) * 6;
    screen.box(Display::WIDTH - width - 5, 0, width + 5, 12, BLACK);
    screen.text(Display::WIDTH - width - 2, 2, corner, AMBER);
  }
  if (notice[0]) {
    screen.box(0, 106, Display::WIDTH, 22, BLACK);
    screen.centered(109, notice, AMBER);
  } else if (hint[0]) {
    const int width = strlen(hint) * 6;
    screen.box((Display::WIDTH - width) / 2 - 3, 116, width + 5, 12, BLACK);
    screen.text((Display::WIDTH - width) / 2, 118, hint, AMBER);
  }
  screen.show();
}

void startScreen() {
  screen.begin(TFT_PINS, TFT_FLIP, TFT_SWAP_RED_BLUE, TFT_OFFSET_X, TFT_OFFSET_Y);
}

void drawTestCard() {
  screen.clear();
  screen.box(0, 0, 160, 128, CREAM);
  screen.box(1, 1, 158, 126, BLACK);
  const Color bars[] = {RED, GREEN, BLUE};
  const char *names[] = {"RED", "GREEN", "BLUE"};
  for (int i = 0; i < 3; i++) {
    screen.box(10 + i * 48, 16, 44, 50, bars[i]);
    screen.text(32 + i * 48 - (int)strlen(names[i]) * 3, 74, names[i], CREAM);
  }
  screen.centered(98, "Screen works", CREAM);
  screen.show();
}

// ---------------- Serial commands ----------------
void runTest() {
  Serial.println("\n===== Figgy hardware test =====");
  Serial.println("[1/5] LEDs: listen (pin 21), then think (19), then speak (18).");
  for (int i = 0; i < 3; i++) {
    setLeds(i == 0 ? 120 : 0, i == 1 ? 120 : 0, i == 2 ? 120 : 0);
    delay(700);
  }
  setLeds(0, 0, 0);

  startScreen();
  Serial.println("[2/5] Screen: red, green and blue bars with a thin border and 'Screen works'.\n"
                 "      If it stays white or dark, check SCK->22, SDA->23, CS->5, A0->17, RESET->16, VCC and LED->3V3, GND.");
  drawTestCard();
  Serial.printf("[3/5] Speaker: %s\n", ampReady ? "listen for a low beep, then a high beep." : "FAIL, I2S did not start.");
  playTone(660, 300);
  playTone(0, 100);
  playTone(880, 300);
  delay(1200);

  Serial.println("[4/5] Mic: stay quiet...");
  delay(800);
  int quiet = 0, loud = 0;
  for (int i = 0; i < 50; i++, delay(20)) quiet = max(quiet, (int)micLevel);
  Serial.println("      now talk close to the mic for 3 seconds.");
  for (int i = 0; i < 150; i++, delay(20)) loud = max(loud, (int)micLevel);
  Serial.printf("      quiet %d, loud %d: %s\n", quiet, loud,
                !micReady || !loud ? "FAIL, no signal. Check VDD->3V3, GND, SCK->32, WS->33, SD->35."
                : loud > 1500 && loud > quiet * 2 ? "PASS"
                                                  : "FAIL, no clear change. Check L/R->GND and SD->35.");

  Serial.println(ON_OFF_SWITCH ? "[5/5] Switch: flip it within 8 seconds." : "[5/5] Button: press it within 8 seconds.");
  bool pressed = false;
  if (ON_OFF_SWITCH) {
    const int before = digitalRead(PIN_BUTTON);
    for (int i = 0; i < 800 && !pressed; i++, delay(10)) pressed = digitalRead(PIN_BUTTON) != before;
    Serial.println(pressed ? "      PASS" : "      FAIL, no change seen. One side->4, the other side->GND.");
  } else if (digitalRead(PIN_BUTTON) == LOW) {
    Serial.println("      FAIL, already pressed. Use two diagonally opposite legs.");
  } else {
    for (int i = 0; i < 800 && !pressed; i++, delay(10)) pressed = digitalRead(PIN_BUTTON) == LOW;
    Serial.println(pressed ? "      PASS" : "      FAIL, no press seen. One leg->4, the diagonal leg->GND.");
    while (pressed && digitalRead(PIN_BUTTON) == LOW) delay(10);
  }
  Serial.println("===== Done =====");
}

void printStatus() {
  Lock lock;
  if (USB_LINK) {
    Serial.printf("Phase %s | desktop %s | USB cable, PC %s\nMissed checks %u, longest gap %.1f s\n", PHASE_NAMES[devicePhase()],
                  PHASE_NAMES[state.remotePhase], state.link.connected ? "connected" : "not connected", (unsigned)linkGaps, longestGap / 1000.0f);
  } else {
    wifi_bandwidth_t width = WIFI_BW20;
    esp_wifi_get_bandwidth(WIFI_IF_STA, &width);
    Serial.printf("Phase %s | desktop %s | Wi-Fi %s %d dBm | PC %s:%u %s\n", PHASE_NAMES[devicePhase()],
                  PHASE_NAMES[state.remotePhase], WiFi.status() == WL_CONNECTED ? WiFi.localIP().toString().c_str() : "off",
                  WiFi.RSSI(), linkHost.c_str(), linkPort, state.link.connected ? "connected" : "not connected");
    Serial.printf("Missed checks %u, longest gap %.1f s | Wi-Fi drops %u, rejoins %u | channel %d, %d MHz, radio power %.1f dBm\n", (unsigned)linkGaps,
                  longestGap / 1000.0f, (unsigned)wifiDrops, (unsigned)rejoins, (int)WiFi.channel(), width == WIFI_BW20 ? 20 : 40, (int)WiFi.getTxPower() / 4.0f);
  }
  Serial.printf("Mic %s (level %d) | speaker %s (volume %d) | free memory %u, largest block %u\n",
                micReady ? "on" : "FAILED", micLevel, ampReady ? "on" : "FAILED", volume,
                (unsigned)ESP.getFreeHeap(), (unsigned)ESP.getMaxAllocHeap());
}

void handleSerial() {
  char text[42];
  while (usb.command(text)) {
    String line = text;
    line.trim();
    line.toLowerCase();
    if (line == "test") {
      bool quiet;
      {
        Lock lock;
        quiet = state.work == QUIET;
      }
      if (quiet) runTest();
      else Serial.println("Wait until Figgy is idle, then type test again.");
    } else if (line == "talk") tap();
    else if (line == "stop") {
      Lock lock;
      stopReply();
    } else if (line == "status") printStatus();
    else if (line == "faces") {
      tourFrom = nowMs();
      Serial.println("Showing all eight faces. Talking ends it.");
    }
    else if (line.startsWith("vol ")) {
      volume = constrain(line.substring(4).toInt(), 0, 100);
      Serial.printf("Volume %d%%\n", volume);
    } else if (!USB_LINK && line.startsWith("tx ")) {
      WiFi.setTxPower((wifi_power_t)(constrain(line.substring(3).toInt(), 2, 19) * 4));
      Serial.printf("Radio power %.1f dBm\n", (int)WiFi.getTxPower() / 4.0f);
    } else if (line.length()) {
      Serial.println("test    check every part\ntalk    same as tapping the button (type it again to send)\n"
                     "stop    stop the reply\nstatus  connection, levels and memory\nfaces   show all eight faces\nvol 60  speaker volume, 0 to 100\ntx 11   Wi-Fi radio power, 2 to 19 (Wi-Fi only)");
    }
  }
}

// Switch on always means "listen to me": it interrupts a reply, or waits a moment for the last clip to finish.
// Off must last longer than on, so a loose contact does not cut a sentence. A switch left on at start-up does nothing.
fg_action readSwitch(bool on, uint64_t now) {
  static bool raw = on, settled = on, wanted = false;
  static uint64_t changed = 0, wantedAt = 0;
  if (on != raw) {
    raw = on;
    changed = now;
  }
  if (raw != settled && now - changed >= (raw ? SWITCH_ON_MS : SWITCH_OFF_MS)) {
    settled = wanted = raw;
    wantedAt = now;
    if (!settled) {
      if (state.work != RECORDING || !state.keepRecording) return FG_NONE;
      talkEnded = max<uint32_t>(1, changed);
      return FG_TAP;
    }
  }
  if (!wanted) return FG_NONE;
  if (state.work == RECORDING || state.work == UPLOADING) {
    if (now - wantedAt > 3000) state.cancelUpload = true;  // the last clip is stuck, so give it up
    return FG_NONE;
  }
  wanted = false;
  if (state.work != QUIET || state.activity[0]) stopReply();
  return FG_TAP;
}

// ---------------- Arduino entry points ----------------
void setup() {
  Serial.setRxBufferSize(4096);  // a whole reply piece, even while this chip is busy
  Serial.begin(USB_LINK ? UsbLink::BAUD : 115200);
  delay(500);
  Serial.printf("\nFiggy handheld on %s. Type help for commands.\n", ESP.getChipModel());

  mutex = xSemaphoreCreateMutex();
  tones = xQueueCreate(8, sizeof(Tone));
  audioBuffer = xStreamBufferCreate(BUFFER_BYTES, 1);  // before Wi-Fi, while memory is in one piece
  if (!mutex || !tones || !audioBuffer || !usb.begin()) {
    Serial.println("Not enough memory to start.");
    while (true) delay(1000);
  }

  pinMode(PIN_BUTTON, INPUT_PULLUP);
  for (int pin : {PIN_LED_LISTEN, PIN_LED_THINK, PIN_LED_SPEAK}) ledcAttach(pin, 1000, 8);
  setLeds(0, 0, 0);
  startScreen();

  mic.setPins(PIN_MIC_SCK, PIN_MIC_WS, -1, PIN_MIC_SD);
  micReady = mic.begin(I2S_MODE_STD, MIC_RATE, I2S_DATA_BIT_WIDTH_32BIT, I2S_SLOT_MODE_STEREO);
  amp.setPins(PIN_AMP_BCLK, PIN_AMP_LRC, PIN_AMP_DIN);
  ampReady = amp.begin(I2S_MODE_STD, SPEAKER_RATE, I2S_DATA_BIT_WIDTH_16BIT, I2S_SLOT_MODE_STEREO);
  if (!micReady) Serial.println("[mic] I2S did not start.");
  if (!ampReady) Serial.println("[speaker] I2S did not start.");

  if (micReady) xTaskCreatePinnedToCore(micTask, "mic", 4096, nullptr, 6, nullptr, 1);
  xTaskCreatePinnedToCore(speakerTask, "speaker", 4096, nullptr, 6, nullptr, 1);
  xTaskCreatePinnedToCore(audioTask, "audio", 8192, nullptr, 4, nullptr, 1);

  configured = USB_LINK || parseUrl();
  if (USB_LINK) {
    xTaskCreatePinnedToCore(cableTask, "cable", 8192, nullptr, 3, nullptr, 0);
  } else if (configured) {
    WiFi.onEvent(onWifiDrop, ARDUINO_EVENT_WIFI_STA_DISCONNECTED);
    WiFi.onEvent(tuneRadio, ARDUINO_EVENT_WIFI_STA_START);
    WiFi.mode(WIFI_STA);
    WiFi.setSleep(false);  // power saving adds gaps to the audio
    WiFi.setAutoReconnect(true);
    WiFi.begin(FIGGY_WIFI_SSID, FIGGY_WIFI_PASSWORD);
    Serial.printf("[wifi] Joining %s...\n", FIGGY_WIFI_SSID);
    xTaskCreatePinnedToCore(networkTask, "network", 8192, nullptr, 3, nullptr, 0);
  } else {
    Lock lock;
    state.link.failures = 4;
    Serial.println("[link] secrets.h is not filled in, so only the hardware test works.");
  }
  playTone(1000, START_BEEP_MS);  // plays in the background, so the switch already works
}

void loop() {
  static fg_button button = {};
  static uint64_t drawAt = 0;
  handleSerial();

  const uint64_t now = nowMs();
  fg_action action;
  fg_phase phase;
  bool timerPaused;
  bool ring;
  {
    Lock lock;
    ring = fg_advance_timer(&state.timer, now);
    if (state.work == WAITING && now - state.workSince > REPLY_TIMEOUT_MS) {
      setNotice("Figgy took too long");
      setWork(QUIET);
    }
    const bool replyActive = state.work == PLAYING
                             || (state.work != RECORDING && state.activity[0] && strcmp(state.activity, state.stopped)
                                 && strcmp(state.activity, state.finished));
    const bool down = digitalRead(PIN_BUTTON) == LOW;
    action = ON_OFF_SWITCH ? readSwitch(down, now) : fg_read_button(&button, down, replyActive, now);
    if (action == FG_STOP) stopReply();
    else if (action == FG_HOLD) fg_toggle_timer(&state.timer, now);
    else if (action == FG_CANCEL_TIMER) state.timer = {};
    phase = devicePhase();
    timerPaused = state.timer.paused;
  }
  if (action == FG_TAP) tap();
  if (action == FG_HOLD) playTone(880, 80);
  if (action == FG_CANCEL_TIMER) playTone(440, 160);
  if (ring) {
    for (int i = 0; i < 3; i++) {
      playTone(990, 160);
      playTone(0, 90);
    }
  }
  showLeds(phase, button.pressed, timerPaused, now);
  if (now >= drawAt) {
    drawAt = now + 80;
    drawScreen(now);
  }
  delay(10);
}
