"""Learn the average levels that let each voice speak in pieces. Run it again only for a new voice or Kokoro model.

    python -m scripts.learn_voice_levels
"""
import numpy as np
import torch

from services.providers import kokoro_pieces, kokoro_speech


SENTENCES = (
    'Oh, look who finally decided to show up today.',
    'I have seen better plans written on the back of a napkin.',
    'What did you expect, a medal?',
    'Your code works, which is more than I can say for you.',
    'Fine, I set the timer, but we both know you will ignore it.',
    'You call that a workout? My screen saver moves more than you do.',
)


@torch.inference_mode()
def learn(voice):
    pipeline = kokoro_speech.load_pipeline(voice[0])
    generator = pipeline.model.decoder.generator
    layers = [layer.norm for layer in kokoro_pieces.norms(generator)]
    seen = {layer: [] for layer in layers}

    def note(layer, given):
        seen[layer].append((given[0].mean(-1).squeeze(0), given[0].var(-1, unbiased=False).squeeze(0)))

    hooks = [layer.register_forward_pre_hook(note) for layer in layers]
    try:
        torch.manual_seed(0)
        for sentence in SENTENCES:
            for _ in pipeline(sentence, voice=kokoro_speech._voice_pack(pipeline, voice)):
                pass
    finally:
        for hook in hooks:
            hook.remove()
    gains, shifts = [], []
    for layer in layers:
        mean, spread = (torch.stack(part).mean(0) for part in zip(*seen[layer]))
        gain = layer.weight / torch.sqrt(spread + layer.eps)
        gains.append(gain)
        shifts.append(layer.bias - mean * gain)
    return torch.cat(gains).numpy(), torch.cat(shifts).numpy()


def main():
    levels = {}
    for voice in kokoro_speech.BLENDS:
        levels[voice + '.gain'], levels[voice + '.shift'] = learn(voice)
    np.savez_compressed(kokoro_pieces.LEVELS, **levels)
    print(f'Wrote {kokoro_pieces.LEVELS} ({kokoro_pieces.LEVELS.stat().st_size // 1024} KB)')


if __name__ == '__main__':
    main()
