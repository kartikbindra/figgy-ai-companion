#include "audio.h"

#include <string.h>

static uint32_t le32(const uint8_t *bytes)
{
    return (uint32_t)bytes[0] | (uint32_t)bytes[1] << 8 | (uint32_t)bytes[2] << 16 | (uint32_t)bytes[3] << 24;
}

size_t fg_wav_data_size(const uint8_t *header, size_t count)
{
    // Kokoro writes PCM using the standard 44-byte mono WAV header.
    if (count < FG_WAV_HEADER_BYTES || memcmp(header, "RIFF", 4) || memcmp(header + 8, "WAVEfmt ", 8) ||
        le32(header + 16) != 16 || le32(header + 20) != 0x10001 || le32(header + 24) != 24000 ||
        le32(header + 28) != 48000 || le32(header + 32) != 0x00100002 || memcmp(header + 36, "data", 4)) return 0;
    uint32_t bytes = le32(header + 40);
    if (bytes % 2 || bytes > 90 * 24000 * 2 || le32(header + 4) != bytes + 36) return 0;
    return bytes;
}
