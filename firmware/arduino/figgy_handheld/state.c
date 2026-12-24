#include "state.h"

#define FOCUS_MS (25 * 60 * 1000)
#define SHORT_BREAK_MS (5 * 60 * 1000)
#define LONG_BREAK_MS (15 * 60 * 1000)

fg_action fg_read_button(fg_button *button, bool pressed, bool reply_active, uint64_t now)
{
    if (pressed != button->raw) {
        button->raw = pressed;
        button->changed = now;
    }
    if (pressed == button->pressed || now - button->changed < 30) return FG_NONE;
    button->pressed = pressed;
    if (pressed) {
        button->down = now;
        button->consumed = reply_active;
        return reply_active ? FG_STOP : FG_NONE;
    }
    if (button->consumed) return FG_NONE;
    uint64_t held = now - button->down;
    if (held >= 3500) return FG_CANCEL_TIMER;
    return held >= 900 ? FG_HOLD : FG_TAP;
}

static uint64_t remaining_ms(const fg_timer *timer, uint64_t now)
{
    if (timer->paused) return timer->remaining;
    return timer->deadline > now ? timer->deadline - now : 0;
}

void fg_toggle_timer(fg_timer *timer, uint64_t now)
{
    if (timer->phase == FG_NO_TIMER) {
        *timer = (fg_timer){.phase = FG_FOCUS, .deadline = now + FOCUS_MS};
    } else if (timer->paused) {
        timer->deadline = now + timer->remaining;
        timer->paused = false;
    } else {
        timer->remaining = remaining_ms(timer, now);
        timer->paused = true;
    }
}

bool fg_advance_timer(fg_timer *timer, uint64_t now)
{
    if (timer->phase == FG_NO_TIMER || timer->paused || now < timer->deadline) return false;
    if (timer->phase == FG_FOCUS) {
        timer->phase = FG_BREAK;
        timer->completed++;
        timer->remaining = timer->completed == 4 ? LONG_BREAK_MS : SHORT_BREAK_MS;
    } else if (timer->completed == 4) {
        *timer = (fg_timer){0};
        return true;
    } else {
        timer->phase = FG_FOCUS;
        timer->remaining = FOCUS_MS;
    }
    timer->paused = true;
    return true;
}

unsigned fg_timer_seconds(const fg_timer *timer, uint64_t now)
{
    return (unsigned)((remaining_ms(timer, now) + 999) / 1000);
}

void fg_link_result(fg_link *link, bool success, uint64_t now)
{
    link->connected = success;
    if (success) {
        link->failures = 0;
        link->retry_at = now + 500;
        return;
    }
    unsigned exponent = link->failures < 4 ? link->failures++ : 4;
    link->retry_at = now + (500u << exponent);
}

fg_rgb fg_indicator(fg_phase phase, bool pressed, bool timer_ready, uint64_t now)
{
    if (pressed) return (fg_rgb){36, 36, 36};
    if (timer_ready && now % 500 < 250) return (fg_rgb){24, 18, 0};
    switch (phase) {
    case FG_LISTENING: return (fg_rgb){0, 28, 5};
    case FG_THINKING: return (fg_rgb){18, 0, 24};
    case FG_SPEAKING: return (fg_rgb){0, 6, 36};
    case FG_RECONNECTING: return (fg_rgb){26, (now % 1000 < 500) ? 10 : 0, 0};
    case FG_OFFLINE: return (fg_rgb){12, 0, 0};
    case FG_IDLE: return (fg_rgb){0, 4, 4};
    }
    return (fg_rgb){0};
}
