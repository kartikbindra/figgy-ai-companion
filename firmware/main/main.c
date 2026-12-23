#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "cJSON.h"
#include "driver/gpio.h"
#include "driver/ledc.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include "sdkconfig.h"

#include "audio.h"
#include "network.h"
#include "state.h"

typedef enum { QUIET, RECORDING, UPLOADING, WAITING, PLAYING } work_phase;

static const char *const phase_name[] = {"idle", "listening", "thinking", "speaking", "reconnecting", "offline"};
static const int led_pins[] = {CONFIG_FIGGY_LED_RED_GPIO, CONFIG_FIGGY_LED_GREEN_GPIO, CONFIG_FIGGY_LED_BLUE_GPIO};
static bool led_available[3];
static SemaphoreHandle_t mutex;
static struct {
    fg_timer timer;
    fg_link link;
    fg_phase remote_phase;
    work_phase work;
    char activity[33], offered[33], playing[33], stopped[33], finished[33];
    uint64_t waiting_until, stop_until;
    bool record_requested, ring_requested;
    int16_t *recording;
    size_t record_bytes;
} state;

static uint64_t now_ms(void) { return esp_timer_get_time() / 1000; }
static void lock(void) { xSemaphoreTake(mutex, portMAX_DELAY); }
static void unlock(void) { xSemaphoreGive(mutex); }

static void init_led(void)
{
    ledc_timer_config_t timer = {.speed_mode = LEDC_LOW_SPEED_MODE, .duty_resolution = LEDC_TIMER_8_BIT,
        .timer_num = LEDC_TIMER_0, .freq_hz = 1000, .clk_cfg = LEDC_AUTO_CLK};
    if (ledc_timer_config(&timer) != ESP_OK) return;
    for (int i = 0; i < 3; ++i) {
        if (!GPIO_IS_VALID_OUTPUT_GPIO(led_pins[i])) continue;
        ledc_channel_config_t channel = {.gpio_num = led_pins[i], .speed_mode = LEDC_LOW_SPEED_MODE,
            .channel = i, .timer_sel = LEDC_TIMER_0, .duty = 0};
#ifdef CONFIG_FIGGY_LED_ACTIVE_LOW
        channel.flags.output_invert = 1;
#endif
        led_available[i] = ledc_channel_config(&channel) == ESP_OK;
    }
}

static void show_led(fg_rgb color)
{
    const uint8_t levels[] = {color.red, color.green, color.blue};
    static fg_rgb last;
    if (last.red == color.red && last.green == color.green && last.blue == color.blue) return;
    last = color;
    for (int i = 0; i < 3; ++i) {
        if (!led_available[i]) continue;
        ledc_set_duty(LEDC_LOW_SPEED_MODE, i, levels[i]);
        ledc_update_duty(LEDC_LOW_SPEED_MODE, i);
    }
}

static fg_phase device_phase(void)
{
    switch (state.work) {
    case RECORDING: return FG_LISTENING;
    case UPLOADING: case WAITING: return FG_THINKING;
    case PLAYING: return FG_SPEAKING;
    case QUIET: break;
    }
    if (!state.link.connected) return state.link.failures <= 2 ? FG_RECONNECTING : FG_OFFLINE;
    return state.remote_phase == FG_LISTENING ? FG_IDLE : state.remote_phase;
}

static bool record_more(void)
{
    lock();
    bool active = state.work == RECORDING && state.record_requested;
    unlock();
    return active;
}

static bool play_more(void)
{
    lock();
    bool active = state.work == PLAYING;
    unlock();
    return active;
}

static void audio_task(void *unused)
{
    char last_audio[33] = "";
    while (true) {
        lock();
        bool capture = state.work == RECORDING;
        bool play = fg_has_speaker() && state.work != RECORDING && state.offered[0] &&
            strcmp(last_audio, state.offered) && strcmp(state.stopped, state.offered);
        bool ring = state.ring_requested && state.work == QUIET && !play;
        if (play) {
            state.work = PLAYING;
            memcpy(last_audio, state.offered, sizeof(last_audio));
            memcpy(state.playing, state.offered, sizeof(state.playing));
        }
        if (ring) state.ring_requested = false;
        unlock();

        if (capture) {
            size_t capacity = FG_RECORD_SAMPLES;
            int16_t *samples = heap_caps_malloc(capacity * sizeof(int16_t), MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
            if (!samples) {
                capacity = 3 * 16000;
                samples = malloc(capacity * sizeof(int16_t));
            }
            size_t count = samples ? fg_capture(samples, capacity, record_more) : 0;
            lock();
            if (count >= 3200 && state.link.connected && state.work == RECORDING) {
                state.recording = samples;
                state.record_bytes = count * sizeof(int16_t);
                state.work = UPLOADING;
            } else {
                free(samples);
                if (state.work == RECORDING) state.work = QUIET;
            }
            state.record_requested = false;
            unlock();
        } else if (play) {
            char endpoint[64];
            snprintf(endpoint, sizeof(endpoint), "/api/device/audio/%s", last_audio);
            esp_http_client_handle_t client = fg_http_open(endpoint, NULL, NULL, 0);
            bool played = client && fg_play_wav(fg_http_read, client, play_more);
            fg_http_close(client);
            lock();
            if (state.work == PLAYING) state.work = QUIET;
            if (!played && strcmp(state.stopped, last_audio)) {
                ESP_LOGW("figgy-audio", "Handheld reply audio ended early.");
            }
            state.playing[0] = '\0';
            memcpy(state.finished, last_audio, sizeof(state.finished));
            unlock();
        } else if (ring) {
            fg_ring();
        }
        vTaskDelay(pdMS_TO_TICKS(20));
    }
}

static void read_id(const cJSON *json, const char *key, char out[33])
{
    const char *value = cJSON_GetStringValue(cJSON_GetObjectItemCaseSensitive(json, key));
    if (value && strlen(value) == 32 && strspn(value, "0123456789abcdef") == 32) memcpy(out, value, 33);
    else out[0] = '\0';
}

static cJSON *heartbeat(uint64_t now)
{
    char payload[320], timer[100], stop[36], finished[36];
    lock();
    if (state.timer.phase == FG_NO_TIMER) strcpy(timer, "null");
    else snprintf(timer, sizeof(timer), "{\"kind\":\"pomodoro\",\"phase\":\"%s\",\"paused\":%s,\"remaining\":%u}",
        state.timer.phase == FG_FOCUS ? "focus" : "break", state.timer.paused ? "true" : "false",
        fg_timer_seconds(&state.timer, now));
    if (state.stopped[0] && now < state.stop_until) snprintf(stop, sizeof(stop), "\"%s\"", state.stopped);
    else strcpy(stop, "null");
    if (state.finished[0]) snprintf(finished, sizeof(finished), "\"%s\"", state.finished);
    else strcpy(finished, "null");
    snprintf(payload, sizeof(payload), "{\"phase\":\"%s\",\"timer\":%s,\"stop\":%s,\"finished\":%s}",
        phase_name[device_phase()], timer, stop, finished);
    unlock();

    esp_http_client_handle_t client = fg_http_open("/api/device/heartbeat", "application/json", payload, strlen(payload));
    if (!client) return NULL;
    char response[512];
    int size = esp_http_client_read_response(client, response, sizeof(response)-1);
    bool complete = esp_http_client_is_complete_data_received(client);
    fg_http_close(client);
    if (size <= 0 || !complete) return NULL;
    response[size] = '\0';
    return cJSON_Parse(response);
}

static void update_link(cJSON *reply, uint64_t now)
{
    lock();
    fg_link_result(&state.link, cJSON_IsObject(reply), now);
    if (state.link.connected) {
        char stopped[33];
        const char *phase = cJSON_GetStringValue(cJSON_GetObjectItemCaseSensitive(reply, "phase"));
        state.remote_phase = FG_OFFLINE;
        for (unsigned i = 0; phase && i < sizeof(phase_name)/sizeof(phase_name[0]); ++i) {
            if (!strcmp(phase, phase_name[i])) state.remote_phase = i;
        }
        bool waiting_with_activity = state.work == WAITING && state.activity[0];
        read_id(reply, "activity", state.activity);
        read_id(reply, "audio", state.offered);
        read_id(reply, "stop", stopped);
        if (state.playing[0] && !strcmp(stopped, state.playing)) {
            memcpy(state.stopped, stopped, sizeof(state.stopped));
            state.work = QUIET;
        }
        if (state.activity[0] && (!strcmp(stopped, state.activity) || !strcmp(state.stopped, state.activity))) {
            state.remote_phase = FG_IDLE;
            if (state.work == WAITING || state.work == PLAYING) state.work = QUIET;
        }
        if (waiting_with_activity && !state.activity[0]) state.work = QUIET;
    } else {
        state.activity[0] = state.offered[0] = '\0';
        if (state.work == WAITING) state.work = QUIET;
    }
    unlock();
}

static void network_task(void *unused)
{
    if (!fg_network_init()) {
        lock();
        state.link.failures = 4;
        unlock();
        vTaskDelete(NULL);
        return;
    }
    while (true) {
        uint64_t now = now_ms();
        lock();
        uint64_t retry = state.link.retry_at;
        int16_t *samples = state.recording;
        size_t bytes = state.record_bytes;
        state.recording = NULL;
        unlock();
        if (now >= retry) {
            fg_network_tick();
            cJSON *reply = heartbeat(now);
            update_link(reply, now_ms());
            cJSON_Delete(reply);
        }
        if (samples) {
            esp_http_client_handle_t sent = fg_http_open("/api/device/recording", "application/octet-stream", samples, bytes);
            bool accepted = sent != NULL;
            fg_http_close(sent);
            free(samples);
            lock();
            if (state.work == UPLOADING) state.work = accepted ? WAITING : QUIET;
            state.waiting_until = now_ms() + 90000;
            unlock();
        }
        vTaskDelay(pdMS_TO_TICKS(80));
    }
}

void app_main(void)
{
    mutex = xSemaphoreCreateMutex();
    if (!mutex) return;
    init_led();
    int button_pin = CONFIG_FIGGY_BUTTON_GPIO;
    bool button_available = GPIO_IS_VALID_GPIO(button_pin);
    if (button_available) {
        gpio_config_t config = {.pin_bit_mask = 1ULL << button_pin, .mode = GPIO_MODE_INPUT,
            .pull_up_en = GPIO_PULLUP_ENABLE, .intr_type = GPIO_INTR_DISABLE};
        button_available = gpio_config(&config) == ESP_OK;
    }
    fg_audio_init();
    bool audio_ready = xTaskCreate(audio_task, "figgy_audio", 6144, NULL, 5, NULL) == pdPASS;
    if (xTaskCreate(network_task, "figgy_network", 6144, NULL, 4, NULL) != pdPASS) state.link.failures = 4;
    fg_button button = {0};
    while (true) {
        uint64_t now = now_ms();
        lock();
        if (fg_advance_timer(&state.timer, now)) state.ring_requested = true;
        if (state.work == WAITING && now >= state.waiting_until) state.work = QUIET;
        bool activity = state.activity[0] && strcmp(state.activity, state.stopped) && strcmp(state.activity, state.finished);
        bool reply_active = state.work == PLAYING || activity;
        fg_action action = fg_read_button(&button, button_available && !gpio_get_level(button_pin), reply_active, now);
        switch (action) {
        case FG_STOP:
            if (state.playing[0]) memcpy(state.stopped, state.playing, sizeof(state.stopped));
            else if (state.activity[0]) memcpy(state.stopped, state.activity, sizeof(state.stopped));
            else if (state.offered[0]) memcpy(state.stopped, state.offered, sizeof(state.stopped));
            state.stop_until = now + 8000;
            if (state.work != UPLOADING) state.work = QUIET;
            state.remote_phase = FG_IDLE;
            break;
        case FG_TAP:
            if (state.work == RECORDING) state.record_requested = false;
            else if (state.work == QUIET && state.link.connected && state.remote_phase != FG_OFFLINE
                     && audio_ready && fg_has_mic()) {
                state.work = RECORDING;
                state.record_requested = true;
            }
            break;
        case FG_HOLD: fg_toggle_timer(&state.timer, now); break;
        case FG_CANCEL_TIMER: state.timer = (fg_timer){0}; break;
        case FG_NONE: break;
        }
        fg_rgb color = fg_indicator(device_phase(), button.pressed, state.timer.paused, now);
        unlock();
        show_led(color);
        vTaskDelay(pdMS_TO_TICKS(20));
    }
}
