#pragma once

#include <stdbool.h>
#include <stdint.h>

typedef enum { FG_IDLE, FG_LISTENING, FG_THINKING, FG_SPEAKING, FG_RECONNECTING, FG_OFFLINE } fg_phase;
typedef enum { FG_NONE, FG_TAP, FG_STOP, FG_HOLD, FG_CANCEL_TIMER } fg_action;
typedef enum { FG_NO_TIMER, FG_FOCUS, FG_BREAK } fg_timer_phase;

typedef struct {
    bool raw, pressed, consumed;
    uint64_t changed, down;
} fg_button;

typedef struct {
    fg_timer_phase phase;
    unsigned completed;
    bool paused;
    uint64_t deadline, remaining;
} fg_timer;

typedef struct {
    uint64_t retry_at;
    unsigned failures;
    bool connected;
} fg_link;

typedef struct { uint8_t red, green, blue; } fg_rgb;

fg_action fg_read_button(fg_button *button, bool pressed, bool reply_active, uint64_t now);
void fg_toggle_timer(fg_timer *timer, uint64_t now);
bool fg_advance_timer(fg_timer *timer, uint64_t now);
unsigned fg_timer_seconds(const fg_timer *timer, uint64_t now);
void fg_link_result(fg_link *link, bool success, uint64_t now);
fg_rgb fg_indicator(fg_phase phase, bool pressed, bool timer_ready, uint64_t now);
