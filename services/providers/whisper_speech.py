"""Offline English transcription for the Figgy desktop microphone."""
from functools import lru_cache
import logging
import subprocess
import threading

from services.providers.ollama import device_setting

MODEL = 'small.en'
# Whisper takes about 450 MB of video memory and needs room to work.
# With less than this free, for example when more of the 8B is on the GPU, it stays on the CPU.
GPU_FREE_MB = 1024
LOGGER = logging.getLogger(__name__)
_loading = threading.Lock()
_gpu_failed = False


def free_video_memory():
    """Free memory on the first NVIDIA GPU in MB, or 0 when that cannot be told."""
    try:
        found = subprocess.run(['nvidia-smi', '--query-gpu=memory.free', '--format=csv,noheader,nounits'],
                               stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=5,
                               creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        return int(found.stdout.split()[0])
    except (OSError, subprocess.TimeoutExpired, ValueError, IndexError):
        return 0


def use_gpu():
    device = device_setting()
    if device == 'cpu' or _gpu_failed:
        return False
    import ctranslate2

    return ctranslate2.get_cuda_device_count() > 0 and (device == 'gpu' or free_video_memory() >= GPU_FREE_MB)


def load_model():
    with _loading:  # The warm-up at launch and the first recording must not both load it.
        return _load_model()


@lru_cache(maxsize=1)
def _load_model():
    global _gpu_failed
    from faster_whisper import WhisperModel
    from faster_whisper.utils import download_model
    from huggingface_hub.errors import LocalEntryNotFoundError
    import numpy as np

    try:
        path = download_model(MODEL, local_files_only=True)
    except LocalEntryNotFoundError:
        return None
    if use_gpu():
        try:
            model = WhisperModel(path, device='cuda', compute_type='int8', local_files_only=True)
            # Missing CUDA libraries only show at the first transcription, so run one now.
            segments, _ = model.transcribe(np.zeros(16000, np.float32), language='en', beam_size=1,
                                           temperature=0, vad_filter=False)
            list(segments)
            return model
        except (OSError, RuntimeError, ValueError) as error:
            _gpu_failed = True
            LOGGER.warning('Whisper cannot use the GPU, so it is on the CPU: %s', error)
    return WhisperModel(path, device='cpu', compute_type='int8', cpu_threads=4, local_files_only=True)


def _decode(model, audio):
    segments, _ = model.transcribe(
        audio, language='en', beam_size=3, temperature=0, condition_on_previous_text=False,
        hotwords='Figgy', vad_filter=True,
        vad_parameters={'threshold': .35, 'min_speech_duration_ms': 180, 'speech_pad_ms': 250},
    )
    # The segments are produced as they are read, so a failure can happen here too.
    return ' '.join(
        segment.text.strip() for segment in segments
        if segment.avg_logprob >= -1.05 and segment.no_speech_prob < .65 and segment.text.strip()
    )


def transcribe(frames):
    """Transcribe signed 16-bit little-endian PCM at 16 kHz. None means the model is absent."""
    global _gpu_failed
    import numpy as np

    model = load_model()
    if model is None:
        return None
    audio = np.frombuffer(frames, dtype='<i2').astype(np.float32) / 32768
    try:
        return _decode(model, audio)
    except (OSError, RuntimeError) as error:
        if getattr(getattr(model, 'model', None), 'device', None) != 'cuda':
            raise
        LOGGER.warning('Whisper failed on the GPU, so it moves to the CPU: %s', error)
        with _loading:
            _gpu_failed = True
            _load_model.cache_clear()
        return _decode(load_model(), audio)


if __name__ == '__main__':
    from faster_whisper.utils import download_model

    print(download_model(MODEL))
