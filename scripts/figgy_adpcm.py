"""IMA ADPCM for the handheld link: 4 bits per sample, first sample in the high half of each byte."""
from array import array
import sys

STEPS = (
    7, 8, 9, 10, 11, 12, 13, 14, 16, 17, 19, 21, 23, 25, 28, 31, 34, 37, 41, 45, 50, 55, 60, 66, 73, 80, 88, 97, 107,
    118, 130, 143, 157, 173, 190, 209, 230, 253, 279, 307, 337, 371, 408, 449, 494, 544, 598, 658, 724, 796, 876, 963,
    1060, 1166, 1282, 1411, 1552, 1707, 1878, 2066, 2272, 2499, 2749, 3024, 3327, 3660, 4026, 4428, 4871, 5358, 5894,
    6484, 7132, 7845, 8630, 9493, 10442, 11487, 12635, 13899, 15289, 16818, 18500, 20350, 22385, 24623, 27086, 29794,
    32767)
SHIFTS = (-1, -1, -1, -1, 2, 4, 6, 8)


def _advance(code, value, index):
    step = STEPS[index]
    change = step >> 3
    if code & 4:
        change += step
    if code & 2:
        change += step >> 1
    if code & 1:
        change += step >> 2
    value = max(-32768, value - change) if code & 8 else min(32767, value + change)
    return value, min(88, max(0, index + SHIFTS[code & 7]))


def decode(data):
    """Return signed 16-bit little-endian PCM."""
    value = index = 0
    samples = array('h')
    for byte in data:
        for code in (byte >> 4, byte & 15):
            value, index = _advance(code, value, index)
            samples.append(value)
    if sys.byteorder == 'big':
        samples.byteswap()
    return samples.tobytes()


def encode(pcm):
    """Compress signed 16-bit little-endian PCM."""
    return encode_part(pcm)[0]


def encode_part(pcm, state=(0, 0)):
    """Compress the next part of a sound. Return the bytes and the state that the part after it starts from."""
    samples = array('h', pcm)
    if sys.byteorder == 'big':
        samples.byteswap()
    if len(samples) % 2:
        samples.append(0)
    value, index = state
    out = bytearray()
    high = None
    for sample in samples:
        step = STEPS[index]
        gap = sample - value
        code = 0
        if gap < 0:
            code, gap = 8, -gap
        if gap >= step:
            code |= 4
            gap -= step
        if gap >= step >> 1:
            code |= 2
            gap -= step >> 1
        if gap >= step >> 2:
            code |= 1
        value, index = _advance(code, value, index)
        if high is None:
            high = code << 4
        else:
            out.append(high | code)
            high = None
    return bytes(out), (value, index)
