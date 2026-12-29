"""Speak a sentence in small pieces, so that it can start before it is finished.

Kokoro plans a whole sentence quickly and then spends about 90% of its time turning the plan into sound. That last stage works
on a window of the plan at a time here. Two things keep the joins clean: each window sees a little of its neighbours, and the
stage's normalisation uses the voice's average level instead of the sentence's own, which is unknown until the end. The averages
are in kokoro_levels.npz, made by `python -m scripts.learn_voice_levels`.
"""
from functools import cache
from pathlib import Path
import struct
import time

from services.inference.work import JobError
from services.providers import kokoro_speech


LEVELS = Path(__file__).with_name('kokoro_levels.npz')
# In frames of 1/80 s. A longer piece wastes less on its neighbours, and a shorter first piece is heard sooner.
FIRST, LATER, CONTEXT, SHORTEST = 48, 96, 8, 24
# The average levels do not fit a short sentence, which is mostly silence: "Oh." came out silent and "Sure thing." 4 to 8 dB
# too quiet. From here on, 19 test sentences stayed within 2.5 dB of the usual sound. Shorter ones are made whole.
WHOLE = 176
HARMONICS = 60  # Steps of the harmonic input in a frame
FRAME = 300  # Samples in a frame
# The first piece says how fast this computer is right now. Later pieces run a little faster for each frame, but not evenly.
# On an i5-12500H with the chat model writing, 1.0 left a pause in half the sentences, and this left none for about 0.1 s more.
CAUTION = 1.25


@cache
def _levels(voice):
    import numpy as np
    import torch

    with np.load(LEVELS) as saved:
        return torch.from_numpy(saved[voice + '.gain']), torch.from_numpy(saved[voice + '.shift'])


def norms(generator):
    """The normalising layers, always in the same order."""
    from kokoro.istftnet import AdaIN1d

    return [module for module in generator.modules() if isinstance(module, AdaIN1d)]


def _styled(generator, style, voice):
    """Each layer's gain and shift for this voice and style, by layer."""
    gains, shifts = _levels(voice)
    at, styled = 0, {}
    for layer in norms(generator):
        size = layer.norm.num_features
        gamma, beta = layer.fc(style).view(1, -1, 1).chunk(2, dim=1)
        gain, shift = (part[at:at + size].view(1, -1, 1) for part in (gains, shifts))
        styled[layer] = (1 + gamma) * gain, (1 + gamma) * shift + beta
        at += size
    return styled


def _block(block, x, styled):
    import torch

    for one, two, first, second, a, b in zip(block.convs1, block.convs2, block.adain1, block.adain2, block.alpha1, block.alpha2):
        gain, shift = styled[first]
        y = x * gain + shift
        y = one(y + (1 / a) * torch.sin(a * y) ** 2)
        gain, shift = styled[second]
        y = y * gain + shift
        x = x + two(y + (1 / b) * torch.sin(b * y) ** 2)
    return x


def _sound(generator, x, harmonics, styled):
    """Generator.forward of Kokoro 0.9.4 for one window, with the fixed levels."""
    import torch
    import torch.nn.functional as F

    for i in range(generator.num_upsamples):
        source = _block(generator.noise_res[i], generator.noise_convs[i](harmonics), styled)
        x = generator.ups[i](F.leaky_relu(x, .1))
        if i == generator.num_upsamples - 1:
            x = generator.reflection_pad(x)
        size = min(x.shape[-1], source.shape[-1])
        x = x[..., :size] + source[..., :size]
        blocks = generator.resblocks[i * generator.num_kernels:(i + 1) * generator.num_kernels]
        x = sum(_block(block, x, styled) for block in blocks) / generator.num_kernels
    x = generator.conv_post(F.leaky_relu(x))
    half = generator.post_n_fft // 2 + 1
    return generator.stft.inverse(torch.exp(x[:, :half]), torch.sin(x[:, half:])).squeeze()


def harmonic_input(generator, pitch):
    import torch

    source, _noise, _voiced = generator.m_source(generator.f0_upsamp(pitch[:, None]).transpose(1, 2))
    return torch.cat(generator.stft.transform(source.transpose(1, 2).squeeze(1)), dim=1)


def plans(pipeline, text, voice, rate):
    """Yield what the last stage would be given for each part of the text. Call with the voice lock held."""
    import torch

    generator = pipeline.model.decoder.generator
    caught = []

    def catch(*given):
        caught.append(given)
        return torch.zeros(1, 1, 1)

    results = iter(pipeline(text, voice=voice, speed=rate))
    while True:
        generator.forward = catch  # Shadows the method for this one step.
        try:
            result = next(results, None)
        finally:
            del generator.forward
        if result is None:
            return
        if caught:
            yield caught.pop()


def cut(frames):
    """Where each piece starts and ends. One piece means the usual way of making the sound."""
    if frames < WHOLE:
        return [(0, frames)]
    at, pieces = 0, []
    while at < frames:
        end = at + (LATER if pieces else FIRST)
        if frames - end < SHORTEST:
            end = frames
        pieces.append((at, end))
        at = end
    return pieces


class Trimmer:
    """The same trimming as kokoro_speech.trim, for sound that arrives in pieces."""

    def __init__(self):
        import numpy as np

        self.waiting, self.started = np.zeros(0, 'i2'), False
        self.rest = 0  # Samples of silence that may still follow what was heard

    def add(self, samples):
        """Return what can be played now. Silence is kept back until more is heard after it."""
        import numpy as np

        self.waiting = np.concatenate([self.waiting, samples])
        heard = (abs(self.waiting.astype('i4')) > kokoro_speech.QUIET).nonzero()[0]
        lead = last = 0
        if len(heard):
            if not self.started:
                lead = max(0, heard[0] - int(kokoro_speech.LEAD_SECONDS * kokoro_speech.SAMPLE_RATE))
            last = heard[-1] + 1
            self.started, self.rest = True, int(kokoro_speech.TAIL_SECONDS * kokoro_speech.SAMPLE_RATE)
        end = min(len(self.waiting), last + self.rest)
        self.rest -= end - last
        ready, self.waiting = self.waiting[lead:end], self.waiting[end:]
        return ready


def hold(ready, costs, lengths):
    """Seconds to wait before starting to play `ready` seconds of sound, so that no later piece comes too late.

    `costs` are the seconds each later piece is expected to take, and `lengths` the seconds of sound in each.
    """
    wait, busy, sound = 0, 0, ready
    for cost, length in zip(costs, lengths):
        busy += cost
        wait = max(wait, busy - sound)
        sound += length
    return wait


def _samples(sound):
    return sound.clamp(-1, 1).mul(32767).short().numpy()


def _next_piece(work):
    import torch

    # Taken for each piece, so that a listener who leaves cannot keep the voice busy. Set per call: the thread may differ.
    with kokoro_speech._voice_lock, torch.inference_mode():
        kokoro_speech._use_threads()
        return next(work, None)


def _work(text, voice, rate):
    """Yield (samples, seconds still to wait) for each piece."""
    pipeline = kokoro_speech.load_pipeline(voice[0])
    generator = pipeline.model.decoder.generator
    trimmer = Trimmer()
    for x, style, pitch in plans(pipeline, text, kokoro_speech._voice_pack(pipeline, voice), rate):
        frames = x.shape[-1]
        pieces = cut(frames)
        if len(pieces) == 1:
            yield trimmer.add(_samples(generator(x, style, pitch).squeeze())), 0
            continue
        styled, harmonics = _styled(generator, style, voice), harmonic_input(generator, pitch)
        sizes = [min(frames, end + CONTEXT) - max(0, start - CONTEXT) for start, end in pieces]
        ready = 0
        for index, (start, end) in enumerate(pieces):
            begun = time.perf_counter()
            left, right = max(0, start - CONTEXT), min(frames, end + CONTEXT)
            sound = _sound(generator, x[..., left:right], harmonics[..., left * HARMONICS:right * HARMONICS + 1], styled)
            sound = sound[(start - left) * FRAME:(end - left) * FRAME]
            samples = trimmer.add(_samples(sound))
            ready += len(samples) / kokoro_speech.SAMPLE_RATE
            pace = (time.perf_counter() - begun) / sizes[index] * CAUTION
            later = pieces[index + 1:]
            yield samples, hold(ready, [pace * size for size in sizes[index + 1:]],
                                [(b - a) * FRAME / kokoro_speech.SAMPLE_RATE for a, b in later])


def frame(samples, wait):
    """One piece for the app: its size in bytes, the seconds to wait, and 16-bit sound."""
    data = samples.astype('<i2').tobytes()
    return struct.pack('<If', len(data), wait) + data


def stream(body):
    """Check the request and make the first piece, then return an iterator of frames."""
    text, voice, rate = kokoro_speech.check(body)
    if voice not in kokoro_speech.BLENDS:
        raise ValueError('This voice cannot speak in pieces.')
    work = _work(text, voice, rate)

    def next_frame():
        try:
            while (piece := _next_piece(work)) is not None:
                if len(piece[0]):
                    return frame(*piece)
        except Exception as exc:
            raise JobError(502, 'The local Kokoro voice could not generate audio for this text.') from exc
        return None

    first = next_frame()
    if first is None:
        raise JobError(502, 'The local Kokoro voice could not generate audio for this text.')

    def frames():
        yield first
        while (following := next_frame()) is not None:
            yield following

    return frames()
