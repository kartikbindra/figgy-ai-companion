// IMA ADPCM: 4 bits per sample. Matches scripts/figgy_adpcm.py on the PC.
#pragma once

#include <Arduino.h>

class Adpcm {
public:
  void reset() { value = index = 0; }

  int16_t decode(uint8_t code) {
    const int step = STEPS[index];
    int change = step >> 3;
    if (code & 4) change += step;
    if (code & 2) change += step >> 1;
    if (code & 1) change += step >> 2;
    value = code & 8 ? max(-32768, value - change) : min(32767, value + change);
    index = constrain(index + SHIFTS[code & 7], 0, 88);
    return value;
  }

  uint8_t encode(int16_t sample) {
    const int step = STEPS[index];
    int gap = sample - value;
    uint8_t code = 0;
    if (gap < 0) code = 8, gap = -gap;
    if (gap >= step) code |= 4, gap -= step;
    if (gap >= step >> 1) code |= 2, gap -= step >> 1;
    if (gap >= step >> 2) code |= 1;
    decode(code);  // stay in step with the PC
    return code;
  }

private:
  int value = 0, index = 0;
  static constexpr int8_t SHIFTS[8] = {-1, -1, -1, -1, 2, 4, 6, 8};
  static constexpr int16_t STEPS[89] = {
    7, 8, 9, 10, 11, 12, 13, 14, 16, 17, 19, 21, 23, 25, 28, 31, 34, 37, 41, 45, 50, 55, 60, 66, 73, 80, 88, 97, 107,
    118, 130, 143, 157, 173, 190, 209, 230, 253, 279, 307, 337, 371, 408, 449, 494, 544, 598, 658, 724, 796, 876, 963,
    1060, 1166, 1282, 1411, 1552, 1707, 1878, 2066, 2272, 2499, 2749, 3024, 3327, 3660, 4026, 4428, 4871, 5358, 5894,
    6484, 7132, 7845, 8630, 9493, 10442, 11487, 12635, 13899, 15289, 16818, 18500, 20350, 22385, 24623, 27086, 29794,
    32767};
};
