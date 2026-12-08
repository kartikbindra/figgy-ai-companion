#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define FG_RECORD_SAMPLES (6 * 16000)
#define FG_WAV_HEADER_BYTES 44

void fg_audio_init(void);
bool fg_has_mic(void);
bool fg_has_speaker(void);
size_t fg_capture(int16_t *pcm, size_t capacity, bool (*keep_recording)(void));
bool fg_play_wav(int (*read_bytes)(void *, char *, size_t), void *context, bool (*keep_playing)(void));
void fg_ring(void);
size_t fg_wav_data_size(const uint8_t *header, size_t count);
