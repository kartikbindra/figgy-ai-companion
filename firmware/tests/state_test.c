#include <assert.h>
#include <stdio.h>

#include "audio.h"
#include "state.h"

static void button_rejects_bounce_and_stops_on_press(void)
{
    fg_button button = {0};
    assert(fg_read_button(&button, true, true, 10) == FG_NONE);
    assert(fg_read_button(&button, false, true, 15) == FG_NONE);
    assert(fg_read_button(&button, true, true, 20) == FG_NONE);
    assert(fg_read_button(&button, true, true, 49) == FG_NONE);
    assert(fg_read_button(&button, true, true, 50) == FG_STOP);
    assert(fg_read_button(&button, true, false, 1100) == FG_NONE);
    assert(fg_read_button(&button, false, false, 1110) == FG_NONE);
    assert(fg_read_button(&button, false, false, 1140) == FG_NONE);
}

static fg_action gesture(fg_button *button, uint64_t start, uint64_t duration)
{
    assert(fg_read_button(button, true, false, start) == FG_NONE);
    assert(fg_read_button(button, true, false, start + 30) == FG_NONE);
    assert(fg_read_button(button, false, false, start + duration) == FG_NONE);
    return fg_read_button(button, false, false, start + duration + 30);
}

static void button_distinguishes_tap_hold_and_cancel(void)
{
    fg_button button = {0};
    assert(gesture(&button, 10, 200) == FG_TAP);
    assert(gesture(&button, 600, 900) == FG_HOLD);
    assert(gesture(&button, 2400, 3500) == FG_CANCEL_TIMER);
}

static void timer_survives_link_failure_and_reconnect(void)
{
    fg_link link = {0};
    fg_timer timer = {0};
    fg_toggle_timer(&timer, 0);
    assert(fg_timer_seconds(&timer, 0) == 1500);
    fg_link_result(&link, false, 100);
    assert(!link.connected && link.retry_at == 600);
    fg_link_result(&link, false, 600);
    assert(link.retry_at == 1600);
    fg_link_result(&link, false, 1600);
    assert(link.retry_at == 3600);
    fg_link_result(&link, false, 3600);
    assert(link.retry_at == 7600);
    fg_link_result(&link, false, 7600);
    assert(link.retry_at == 15600);
    fg_link_result(&link, false, 15600);
    assert(link.retry_at == 23600);
    assert(fg_timer_seconds(&timer, 60000) == 1440);
    fg_link_result(&link, true, 65000);
    assert(link.connected && link.retry_at == 65500 && !link.failures);
    fg_toggle_timer(&timer, 65000);
    assert(timer.paused && fg_timer_seconds(&timer, 80000) == 1435);
    fg_toggle_timer(&timer, 80000);
    assert(!timer.paused && fg_timer_seconds(&timer, 81000) == 1434);
}

static void timer_finishes_four_focus_periods_and_waits_on_each_break(void)
{
    fg_timer timer = {0};
    uint64_t now = 100;
    fg_toggle_timer(&timer, now);
    for (unsigned round = 1; round <= 4; ++round) {
        assert(timer.phase == FG_FOCUS && fg_timer_seconds(&timer, now) == 1500);
        now += 1500000;
        assert(fg_advance_timer(&timer, now));
        assert(timer.phase == FG_BREAK && timer.paused && timer.completed == round);
        unsigned break_seconds = round == 4 ? 900 : 300;
        assert(fg_timer_seconds(&timer, now) == break_seconds);
        now += 10000;
        assert(!fg_advance_timer(&timer, now));
        fg_toggle_timer(&timer, now);
        now += break_seconds * 1000;
        assert(fg_advance_timer(&timer, now));
        if (round < 4) fg_toggle_timer(&timer, now);
    }
    assert(timer.phase == FG_NO_TIMER && !fg_advance_timer(&timer, now));
}

static void indicator_prioritizes_local_feedback(void)
{
    fg_rgb value = fg_indicator(FG_OFFLINE, true, false, 0);
    assert(value.red == value.green && value.green == value.blue && value.blue > 0);
    value = fg_indicator(FG_OFFLINE, false, true, 0);
    assert(value.red && value.green && !value.blue);
    value = fg_indicator(FG_LISTENING, false, false, 0);
    assert(value.green > value.red && value.green > value.blue);
    value = fg_indicator(FG_SPEAKING, false, false, 0);
    assert(value.blue > value.green && value.blue > value.red);
}

static void only_supported_wave_files_reach_the_speaker(void)
{
    uint8_t header[FG_WAV_HEADER_BYTES] = {
        'R','I','F','F', 40,0,0,0, 'W','A','V','E', 'f','m','t',' ', 16,0,0,0,
        1,0,1,0, 0xc0,0x5d,0,0, 0x80,0xbb,0,0, 2,0,16,0, 'd','a','t','a', 4,0,0,0
    };
    assert(fg_wav_data_size(header, sizeof(header)) == 4);
    assert(fg_wav_data_size(header, sizeof(header)-1) == 0);
    header[22] = 2;
    assert(fg_wav_data_size(header, sizeof(header)) == 0);
    header[22] = 1;
    header[40] = 3;
    assert(fg_wav_data_size(header, sizeof(header)) == 0);
    header[43] = 127;
    assert(fg_wav_data_size(header, sizeof(header)) == 0);
}

int main(void)
{
    button_rejects_bounce_and_stops_on_press();
    button_distinguishes_tap_hold_and_cancel();
    timer_survives_link_failure_and_reconnect();
    timer_finishes_four_focus_periods_and_waits_on_each_break();
    indicator_prioritizes_local_feedback();
    only_supported_wave_files_reach_the_speaker();
    puts("6 handheld state and audio format tests passed");
    return 0;
}
