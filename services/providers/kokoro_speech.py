"""Local Kokoro-82M speech synthesis for Figgy's conversation modes."""
from dataclasses import dataclass
from functools import cache
from importlib.util import find_spec
import io
import os
import threading
import wave

from services.inference.work import JobError
from services.personality.compose import COMPANION_PERSONA


MAX_TEXT_LENGTH = 4000
SAMPLE_RATE = 24000
MODEL_ID = 'hexgrad/Kokoro-82M'
# On an i5-12500H, 6 threads speak a sentence a fifth sooner than 4, and more than 6 gain nothing.
TORCH_THREADS = 6
# Kokoro rests about 0.25 s before the first word and 0.7 s after the last. Replies are spoken a sentence at a time, so that
# would delay every reply and leave a stop of almost a second between sentences.
LEAD_SECONDS, TAIL_SECONDS = .03, .3
QUIET = 100  # Of 32,767. Kokoro's rests are far below it, and a soft first consonant is above it.
_voice_lock = threading.Lock()


@dataclass(frozen=True)
class VoicePreset:
    name: str
    voice: str
    rate: float = 1

    @property
    def locale(self):
        return 'en-GB' if self.voice.startswith('b') else 'en-US'


# The mode-to-voice mapping was selected by listening to identical Kokoro-82M
# samples at 1x speed. Repeated voices are intentional.
VOICES = {
    COMPANION_PERSONA: VoicePreset('Heart', 'af_heart'),
    'dark_comedian': VoicePreset('Puck', 'am_puck'),
    'existentialist': VoicePreset('Michael', 'am_michael'),
    'first_principles': VoicePreset('Fenrir', 'am_fenrir'),
    'ted_mosby': VoicePreset('Fable', 'bm_fable'),
    'homelander': VoicePreset('Michael', 'am_michael'),
}
# The user's two picks for the desktop app, after listening on 28 December 2026. The first letter still names the accent.
BLENDS = {
    'bm_puck_fable': (VoicePreset('Puck + Fable', 'bm_puck_fable'), {'am_puck': .5, 'bm_fable': .5}),
    'am_puck_michael': (VoicePreset('Puck + Michael', 'am_puck_michael'), {'am_puck': .6, 'am_michael': .4}),
}
VOICE_IDS = frozenset(preset.voice for preset in VOICES.values()) | BLENDS.keys()


def available():
    return find_spec('kokoro') is not None and find_spec('torch') is not None


def catalog():
    installed = available()

    def describe(preset):
        return {'id': preset.voice, 'name': preset.name, 'locale': preset.locale, 'rate': preset.rate,
                'available': installed}

    return {
        'available': installed,
        'engine': 'kokoro',
        'model': MODEL_ID,
        'voices': {key: describe(preset) for key, preset in VOICES.items()},
        'blends': {key: describe(preset) for key, (preset, _mix) in BLENDS.items()},
    }


@cache
def load_model():
    from kokoro import KModel

    return merge_weights(KModel(repo_id=MODEL_ID).to('cpu').eval())


def merge_weights(model):
    """Work out the split weights once. Kokoro stores them in a form for training and would rebuild them for every sentence."""
    from torch.nn.utils import remove_weight_norm

    for module in model.modules():
        if hasattr(module, 'weight_g'):
            remove_weight_norm(module)
    return model


@cache
def load_pipeline(language):
    from kokoro import KPipeline

    return KPipeline(lang_code=language, repo_id=MODEL_ID, model=load_model())


def _voice_pack(pipeline, voice):
    if voice not in BLENDS:
        return voice
    _preset, mix = BLENDS[voice]
    # The pipeline keeps each voice it has loaded, so only the sum is repeated.
    return sum(pipeline.load_single_voice(name) * share for name, share in mix.items())


def _use_threads():
    # Set before each reply, because loading Whisper resets the count.
    import torch

    torch.set_num_threads(min(TORCH_THREADS, os.cpu_count() or TORCH_THREADS))


def trim(samples):
    """Shorten the silence at both ends of 16-bit samples."""
    heard = (abs(samples.astype('i4')) > QUIET).nonzero()[0]
    if not len(heard):
        return samples
    return samples[max(0, heard[0] - int(LEAD_SECONDS * SAMPLE_RATE)):heard[-1] + 1 + int(TAIL_SECONDS * SAMPLE_RATE)]


def _selection(persona):
    if persona in VOICES:
        return VOICES[persona]
    if persona in BLENDS:
        return BLENDS[persona][0]
    if persona in VOICE_IDS:
        return VoicePreset(persona.removeprefix('af_').removeprefix('am_').removeprefix('bf_').removeprefix('bm_').title(), persona)
    raise ValueError('Choose an available Figgy voice mode.')


def check(body):
    """Return the text, voice and rate of a request that can be spoken."""
    if set(body) - {'text', 'rate', 'persona'}:
        raise ValueError('Local speech accepts text, rate, and persona.')
    persona = body.get('persona', COMPANION_PERSONA)
    if not isinstance(persona, str):
        raise ValueError('Choose an available Figgy voice mode.')
    preset = _selection(persona)
    text = body.get('text')
    rate = body.get('rate', preset.rate)
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= MAX_TEXT_LENGTH:
        raise ValueError(f'Enter 1 to {MAX_TEXT_LENGTH} characters of text to speak.')
    if type(rate) not in (int, float) or not .75 <= rate <= 2.5:
        raise ValueError('Speaking speed must be between 0.75 and 2.5.')
    if not available():
        raise JobError(503, 'Install the Kokoro voice extra to use local speech. See the voice setup guide.')
    return text.strip(), preset.voice, rate


def synthesize(body):
    text, voice, rate = check(body)

    try:
        parts = []
        with _voice_lock, io.BytesIO() as buffer:
            with wave.open(buffer, 'wb') as output:
                output.setnchannels(1)
                output.setsampwidth(2)
                output.setframerate(SAMPLE_RATE)
                pipeline = load_pipeline(voice[0])
                _use_threads()
                for result in pipeline(text, voice=_voice_pack(pipeline, voice), speed=rate):
                    if result.audio is None:
                        continue
                    samples = result.audio.detach().cpu().clamp(-1, 1).mul(32767).short().numpy()
                    parts.append(samples)
                if not parts:
                    raise RuntimeError('Kokoro produced no audio.')
                import numpy as np

                output.writeframes(trim(np.concatenate(parts)).tobytes())
            return buffer.getvalue()
    except JobError:
        raise
    except Exception as exc:
        raise JobError(502, 'The local Kokoro voice could not generate audio for this text.') from exc
