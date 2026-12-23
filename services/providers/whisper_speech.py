"""Offline English transcription for the Figgy desktop microphone."""
from functools import lru_cache

MODEL = 'small.en'


@lru_cache(maxsize=1)
def load_model():
    from faster_whisper import WhisperModel
    from faster_whisper.utils import download_model
    from huggingface_hub.errors import LocalEntryNotFoundError

    try:
        path = download_model(MODEL, local_files_only=True)
    except LocalEntryNotFoundError:
        return None
    return WhisperModel(path, device='cpu', compute_type='int8', cpu_threads=4, local_files_only=True)


def transcribe(frames):
    """Transcribe signed 16-bit little-endian PCM at 16 kHz. None means the model is absent."""
    import numpy as np

    model = load_model()
    if model is None:
        return None
    audio = np.frombuffer(frames, dtype='<i2').astype(np.float32) / 32768
    segments, _ = model.transcribe(
        audio, language='en', beam_size=3, temperature=0, condition_on_previous_text=False,
        hotwords='Figgy', vad_filter=True,
        vad_parameters={'threshold': .35, 'min_speech_duration_ms': 180, 'speech_pad_ms': 250},
    )
    return ' '.join(
        segment.text.strip() for segment in segments
        if segment.avg_logprob >= -1.05 and segment.no_speech_prob < .65 and segment.text.strip()
    )


if __name__ == '__main__':
    from faster_whisper.utils import download_model

    print(download_model(MODEL))
