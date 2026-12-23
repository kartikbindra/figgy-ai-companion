#include "audio.h"

#include <limits.h>
#include <string.h>

#include "driver/i2s_std.h"
#include "esp_log.h"
#include "sdkconfig.h"

static i2s_chan_handle_t microphone, speaker;

static i2s_chan_handle_t open_i2s(i2s_port_t port, bool input, int bclk, int ws, int data)
{
    if (bclk < 0 || ws < 0 || data < 0) return NULL;
    i2s_chan_handle_t channel;
    i2s_chan_config_t config = I2S_CHANNEL_DEFAULT_CONFIG(port, I2S_ROLE_MASTER);
    config.dma_desc_num = 3;
    config.dma_frame_num = 128;
    config.auto_clear = true;
    esp_err_t result = i2s_new_channel(&config, input ? NULL : &channel, input ? &channel : NULL);
    if (result != ESP_OK) return NULL;
    i2s_std_config_t standard = {
        .clk_cfg = I2S_STD_CLK_DEFAULT_CONFIG(input ? 16000 : 24000),
        .slot_cfg = I2S_STD_PHILIPS_SLOT_DEFAULT_CONFIG(
            input ? I2S_DATA_BIT_WIDTH_32BIT : I2S_DATA_BIT_WIDTH_16BIT, I2S_SLOT_MODE_STEREO),
        .gpio_cfg = {.mclk = I2S_GPIO_UNUSED, .bclk = bclk, .ws = ws,
                     .dout = input ? I2S_GPIO_UNUSED : data, .din = input ? data : I2S_GPIO_UNUSED},
    };
    result = i2s_channel_init_std_mode(channel, &standard);
    if (result != ESP_OK) {
        i2s_del_channel(channel);
        return NULL;
    }
    return channel;
}

void fg_audio_init(void)
{
    microphone = open_i2s(I2S_NUM_0, true, CONFIG_FIGGY_MIC_BCLK, CONFIG_FIGGY_MIC_WS, CONFIG_FIGGY_MIC_DATA);
    speaker = open_i2s(I2S_NUM_1, false, CONFIG_FIGGY_SPEAKER_BCLK, CONFIG_FIGGY_SPEAKER_WS, CONFIG_FIGGY_SPEAKER_DATA);
    if (!microphone || !speaker) ESP_LOGW("figgy-audio", "Check the I2S microphone and amplifier pin configuration.");
}

bool fg_has_mic(void) { return microphone != NULL; }
bool fg_has_speaker(void) { return speaker != NULL; }

size_t fg_capture(int16_t *pcm, size_t capacity, bool (*keep_recording)(void))
{
    if (!microphone || i2s_channel_enable(microphone) != ESP_OK) return 0;
    int32_t samples[256][2];
    size_t total = 0;
    int slot = 0;
#ifdef CONFIG_FIGGY_MIC_RIGHT_SLOT
    slot = 1;
#endif
    while (total < capacity && keep_recording()) {
        size_t bytes = 0;
        esp_err_t result = i2s_channel_read(microphone, samples, sizeof(samples), &bytes, 100);
        if (result != ESP_OK || !bytes) break;
        for (size_t i = 0; i < bytes / sizeof(samples[0]) && total < capacity; ++i) {
            int32_t value = samples[i][slot] >> CONFIG_FIGGY_MIC_SHIFT;
            pcm[total++] = value > INT16_MAX ? INT16_MAX : value < INT16_MIN ? INT16_MIN : (int16_t)value;
        }
    }
    i2s_channel_disable(microphone);
    return total;
}

static bool write_pcm(const int16_t *mono, size_t frames)
{
    int16_t stereo[256][2];
    for (size_t i = 0; i < frames; ++i) stereo[i][0] = stereo[i][1] = mono[i];
    size_t bytes = frames * sizeof(stereo[0]);
    size_t written = 0;
    return i2s_channel_write(speaker, stereo, bytes, &written, 40) == ESP_OK && written == bytes;
}

static bool read_exact(int (*read_bytes)(void *, char *, size_t), void *context, void *out, size_t count)
{
    char *destination = out;
    while (count) {
        int bytes = read_bytes(context, destination, count);
        if (bytes <= 0 || (size_t)bytes > count) return false;
        count -= bytes;
        destination += bytes;
    }
    return true;
}

bool fg_play_wav(int (*read_bytes)(void *, char *, size_t), void *context, bool (*keep_playing)(void))
{
    uint8_t header[FG_WAV_HEADER_BYTES];
    if (!speaker || !read_exact(read_bytes, context, header, sizeof(header))) return false;
    size_t remaining = fg_wav_data_size(header, sizeof(header));
    if (!remaining || !keep_playing() || i2s_channel_enable(speaker) != ESP_OK) return false;
    bool complete = true;
    int16_t mono[256];
    while (remaining && keep_playing()) {
        size_t count = remaining < sizeof(mono) ? remaining : sizeof(mono);
        if (!read_exact(read_bytes, context, mono, count) || !keep_playing() || !write_pcm(mono, count / 2)) {
            complete = false;
            break;
        }
        remaining -= count;
    }
    if (complete && !remaining && keep_playing()) {
        memset(mono, 0, sizeof(mono));
        write_pcm(mono, 256);
        write_pcm(mono, 256);
    }
    i2s_channel_disable(speaker);
    return complete && !remaining;
}

void fg_ring(void)
{
    if (!speaker || i2s_channel_enable(speaker) != ESP_OK) return;
    int16_t mono[256];
    for (unsigned block = 0; block < 15; ++block) {
        for (unsigned i = 0; i < 256; ++i) {
            int amplitude = block < 13 ? (13 - (int)block) * 80 : 0;
            mono[i] = ((block * 256 + i) / 16) % 2 ? amplitude : -amplitude;
        }
        if (!write_pcm(mono, 256)) break;
    }
    i2s_channel_disable(speaker);
}
