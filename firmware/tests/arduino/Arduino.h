// Just enough of Arduino to run the drawing code on a PC.
#pragma once
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <initializer_list>
using std::abs;
using std::max;
using std::min;
enum { LOW, HIGH, OUTPUT, MSBFIRST, SPI_MODE0, HSPI };
inline void pinMode(int, int) {}
inline void digitalWrite(int, int) {}
inline void delay(int) {}
