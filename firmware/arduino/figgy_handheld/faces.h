// Figgy's eight faces. Each one fills the whole 160x128 screen and moves with `t`, the seconds since it appeared.
#pragma once

#include <math.h>
#include <stdint.h>

#include "display.h"
extern "C" {
#include "state.h"
}

enum class Face : uint8_t { Unimpressed, Listening, Thinking, Roasting, BurnLanded, Sleepy, Zipped, LostPc };
constexpr int FACE_COUNT = 8;
static const char *const FACE_NAMES[FACE_COUNT] = {"Unimpressed", "Listening", "Thinking", "Roasting",
                                                   "Burn landed", "Sleepy", "Zipped", "Lost the PC"};

// Chooses the face from what Figgy is doing, and adds a short reaction when a reply ends.
struct FacePicker {
  static constexpr uint32_t SLEEPY_AFTER_MS = 2 * 60 * 1000, BURN_MS = 4500, ZIPPED_MS = 3000;
  Face face = Face::LostPc;
  uint64_t since = 0;  // when this face appeared

  // cutShort: the last reply did not play to its end. muted: the volume is 0.
  void update(fg_phase phase, bool cutShort, bool muted, uint64_t now) {
    if (phase == FG_SPEAKING) spokeAt = now;
    if (phase == FG_IDLE && last != FG_IDLE) {
      idleSince = now;
      const bool replyEnded = spokeAt && now - spokeAt < 2000;
      reaction = cutShort || muted ? Face::Zipped : Face::BurnLanded;
      reactUntil = replyEnded ? now + (reaction == Face::Zipped ? ZIPPED_MS : BURN_MS) : 0;
      spokeAt = 0;
    }
    last = phase;
    const Face next = choose(phase, muted, now);
    if (next != face) {
      face = next;
      since = now;
    }
  }

private:
  fg_phase last = FG_OFFLINE;
  Face reaction = Face::BurnLanded;
  uint64_t spokeAt = 0, idleSince = 0, reactUntil = 0;

  Face choose(fg_phase phase, bool muted, uint64_t now) const {
    switch (phase) {
      case FG_LISTENING: return Face::Listening;
      case FG_THINKING: return Face::Thinking;
      case FG_SPEAKING: return muted ? Face::Zipped : Face::Roasting;
      case FG_RECONNECTING:
      case FG_OFFLINE: return Face::LostPc;
      case FG_IDLE: break;
    }
    if (now < reactUntil) return reaction;
    if (muted) return Face::Zipped;
    return now - idleSince >= SLEEPY_AFTER_MS ? Face::Sleepy : Face::Unimpressed;
  }
};

class FacePainter {
public:
  explicit FacePainter(Display &display) : screen(display) {}

  // `level` runs from 0 to 1: how loud the user is while listening, and how loud Figgy is while roasting.
  void draw(Face face, float t, float level) {
    screen.clear();
    switch (face) {
      case Face::Unimpressed: return unimpressed(t);
      case Face::Listening: return listening(t, level);
      case Face::Thinking: return thinking(t);
      case Face::Roasting: return roasting(t, level);
      case Face::BurnLanded: return burnLanded(t);
      case Face::Sleepy: return sleepy(t);
      case Face::Zipped: return zipped(t);
      case Face::LostPc: return lostPc(t);
    }
  }

  // A made-up voice, for when the sound comes out of the PC and there is nothing to measure here.
  static float pretendVoice(float t) {
    if (fmodf(t, 3.4f) > 2.7f) return 0;
    return fabsf(sinf(t * 8.3f)) * (0.62f + 0.38f * sinf(t * 2.6f)) + 0.1f * sinf(t * 23);
  }

private:
  Display &screen;

  static int nearest(float value) { return (int)floorf(value + 0.5f); }
  static bool blinks(float t, float every) { return fmodf(t, every) < 0.13f; }
  static float ease(float x) {
    x = x < 0 ? 0 : x > 1 ? 1 : x;
    return x * x * (3 - 2 * x);
  }

  // An oval with lids. The top lid cuts off `top` rows and can slope; the bottom lid cuts off `bottom` rows.
  void eye(int cx, int cy, int rx, int ry, int top, float slope, int bottom, Color color) {
    for (int y = -ry; y <= ry - bottom; y++) {
      for (int x = -rx; x <= rx; x++) {
        if (x * x * ry * ry + y * y * rx * rx <= rx * rx * ry * ry && y >= top - ry + slope * x) {
          screen.pixel(cx + x, cy + y, color);
        }
      }
    }
  }

  // A mouth. A positive bend smiles, and the skew lifts its right end.
  void mouth(int cx, int cy, int halfWidth, int bend, int skew, int thick, Color color) {
    for (int x = -halfWidth; x <= halfWidth; x++) {
      const float drop = bend - (float)(bend * x * x) / (halfWidth * halfWidth) - (float)(skew * x) / halfWidth;
      screen.box(cx + x, nearest(cy + drop), 1, thick, color);
    }
  }

  void line(int x0, int y0, int x1, int y1, int thick, Color color) {
    const int steps = max(1, max(abs(x1 - x0), abs(y1 - y0)));
    for (int i = 0; i <= steps; i++) {
      screen.box(nearest(x0 + (float)((x1 - x0) * i) / steps), nearest(y0 + (float)((y1 - y0) * i) / steps),
                 thick, thick, color);
    }
  }

  void letterZ(int x, int y, int size, Color color) {
    const int thick = max(2, nearest(size / 5.0f));
    screen.box(x, y, size, thick, color);
    screen.box(x, y + size - thick, size, thick, color);
    line(x + size - thick, y + 1, x, y + size - thick, thick, color);
  }

  void unimpressed(float t) {
    const float g = fmodf(t, 7);  // now and then it looks away and back
    const int look = nearest(6 - 14 * (ease((g - 3) * 4) - ease((g - 4.6f) * 4)));
    const bool blink = blinks(t, 4.3f);
    for (int side : {-1, 1}) {
      const int x = 80 + side * 44 + look;
      if (blink) screen.box(x - 26, 58, 52, 4, WHITE);
      else eye(x, 50, 27, 27, 24, side * -0.09f, 0, WHITE);
    }
    mouth(84, 99, 17, 6, 5, 4, WHITE);
  }

  void listening(float t, float level) {
    const int edge = sinf(t * 4) > 0 ? 3 : 2;
    screen.box(0, 0, 160, edge, LIME);
    screen.box(0, 128 - edge, 160, edge, LIME);
    screen.box(0, 0, edge, 128, LIME);
    screen.box(160 - edge, 0, edge, 128, LIME);
    const bool blink = blinks(t, 3.6f);
    const int bob = nearest(sinf(t * 2) * 1.5f);
    for (int side : {-1, 1}) {
      if (blink) screen.box(80 + side * 40 - 22, 48, 44, 4, LIME);
      else eye(80 + side * 40, 48 + bob, 24, 29, 5, 0, 0, LIME);
    }
    for (int i = 0; i < 9; i++) {  // the user's voice, tallest in the middle
      const float shape = fabsf(sinf(t * (5 + i * 0.7f) + i * 1.9f)) * (1 - abs(i - 4) / 6.0f);
      const int bar = 2 + nearest(12 * shape * level);
      screen.box(49 + i * 7, 104 - bar, 4, bar * 2, LIME);
    }
  }

  void thinking(float t) {
    const float swing = sinf(t * 0.9f);
    const int look = nearest((swing > 0 ? 9 : -9) * ease(fabsf(swing) * 3));
    eye(36 + look, 46, 24, 24, 22, -0.05f, 5, WHITE);
    eye(124 + look, 44, 24, 25, 6, 0.05f, 0, WHITE);
    line(100 + look, 10, 144 + look, 5 + nearest(sinf(t * 2) * 2), 4, WHITE);
    for (int i = 0; i < 3; i++) {
      const bool on = (int)(t * 3) % 3 == i;
      const int size = on ? 5 : 3;
      eye(62 + i * 18, on ? 100 : 104, size, size, 0, 0, 0, on ? WHITE : GRAY);
    }
  }

  void roasting(float t, float level) {
    const bool hot = level > 0.62f;  // loud words turn it orange and shake it
    const Color color = hot ? ORANGE : WHITE;
    const int shake = hot ? nearest(sinf(t * 60)) : 0;
    eye(36 + shake, 48, 27, 25, 25, 0.28f, 2, color);
    eye(124 + shake, 48, 27, 25, 21, -0.28f, 2, color);
    line(12 + shake, 15, 56 + shake, 29, 5, color);
    line(103 + shake, 26, 147 + shake, 8 - nearest(level * 4), 5, color);
    const int high = 3 + nearest(level * 17), wide = 20 + nearest(level * 7);
    eye(82, 99, wide, high, high > 5 ? nearest(high * 0.55f) : 0, -0.08f, 0, color);
    if (high > 9) eye(82, 99 + nearest(high * 0.55f), nearest(wide * 0.5f), nearest(high * 0.36f), 0, 0, 0, RED);
  }

  void burnLanded(float t) {
    const float g = fmodf(t, 5);
    const int y = nearest(-46 + 72 * ease(g * 1.5f));  // the sunglasses drop in
    if (y < 20) {
      for (int side : {-1, 1}) eye(80 + side * 44, 50, 27, 27, 24, side * -0.09f, 0, WHITE);
    }
    screen.box(8, y, 144, 46, BLACK);
    screen.box(8, y, 144, 8, WHITE);
    for (int x : {14, 86}) {
      screen.box(x, y + 8, 60, 16, WHITE);
      screen.box(x + 4, y + 24, 52, 6, WHITE);
      screen.box(x + 10, y + 30, 40, 5, WHITE);
      screen.box(x + 10, y + 11, 6, 6, BLACK);
      screen.box(x + 16, y + 17, 6, 6, BLACK);
      screen.box(x + 22, y + 11, 6, 6, BLACK);
    }
    if (g > 0.9f && g < 1.6f) {
      const int sparks[3][2] = {{18, 12}, {146, 20}, {150, 78}};
      for (const auto &spark : sparks) {
        screen.box(spark[0] - 5, spark[1], 12, 2, WHITE);
        screen.box(spark[0], spark[1] - 5, 2, 12, WHITE);
      }
    }
    mouth(86, 99, 24, 7, 9, 5, WHITE);
  }

  void sleepy(float t) {
    const float breath = sinf(t * 1.4f), open = (breath + 1) / 2;
    const int bob = nearest(breath * 3);
    for (int side : {-1, 1}) mouth(80 + side * 42, 58 + bob, 22, 9, 0, 5, GRAY);  // closed eyes
    eye(80, 96 + bob, 4 + nearest(open * 3), 3 + nearest(open * 5), 0, 0, 0, GRAY);
    eye(80, 96 + bob, 1 + nearest(open * 3), nearest(open * 5), 0, 0, 0, BLACK);
    for (int i = 0; i < 3; i++) {
      const float rise = fmodf(t * 0.35f + i / 3.0f, 1);
      if (rise < 0.94f) {
        letterZ(nearest(104 + rise * 34 + sinf(rise * 7) * 4), nearest(44 - rise * 42), 8 + nearest(rise * 10), WHITE);
      }
    }
  }

  void zipped(float t) {
    for (int side : {-1, 1}) eye(80 + side * 44, 50, 27, 27, blinks(t, 5) ? 40 : 38, 0, 0, WHITE);
    screen.box(50, 99, 60, 4, WHITE);
    for (int i = 0; i < 6; i++) screen.box(54 + i * 10, 93, 4, 16, WHITE);
    screen.box(112, 96 + nearest(sinf(t * 1.3f) * 2), 8, 10, AMBER);  // the zip's tab
  }

  void lostPc(float t) {
    const int look = nearest(sinf(t * 1.1f) * 12);
    const bool blink = blinks(t, 3.1f);
    for (int side : {-1, 1}) {
      const int x = 80 + side * 42 + look;
      if (blink) screen.box(x - 22, 54, 44, 4, AMBER);
      else eye(x, 50, 23, 25, 19, side * 0.3f, 0, AMBER);
    }
    mouth(80, 106, 14, -7, 0, 4, AMBER);
    if (fmodf(t, 1.4f) < 0.9f) {  // a blinking question mark
      screen.box(74, 6, 12, 4, AMBER);
      screen.box(84, 6, 4, 12, AMBER);
      screen.box(78, 16, 8, 4, AMBER);
      screen.box(78, 16, 4, 8, AMBER);
      screen.box(78, 28, 4, 4, AMBER);
    }
  }
};
