"""Speech input and playback for the standalone Figgy terminal client."""
import asyncio
from dataclasses import dataclass
import json
import os
from pathlib import Path
from queue import Queue
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import time

from services.personality.compose import COMPANION_PERSONA
from services.personality.private_labels import hide_private_name
from services.providers import edge_speech, kokoro_speech


VOICE_SAMPLE = 'Hello. I am Figgy. How does this voice sound to you?'
SENTENCE = re.compile(r'[.!?。！？।]+[”\'"\])]*(?=\s)|\n\s*\n')
ABBREVIATION = re.compile(r'(?:\b(?:Mr|Mrs|Ms|Dr|Prof|St|vs|etc|no|e\.g|i\.e)|\b[A-Z])\.$', re.IGNORECASE)
SPEECH_SETUP = '''
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$options = [Console]::In.ReadToEnd() | ConvertFrom-Json
'''
SYSTEM_SPEECH = '''
Add-Type -AssemblyName System.Speech
$speaker = [System.Speech.Synthesis.SpeechSynthesizer]::new()
try {
    if ($options.list) {
        $speaker.GetInstalledVoices() | Where-Object Enabled | ForEach-Object {
            [PSCustomObject]@{ id = $_.VoiceInfo.Name; locale = $_.VoiceInfo.Culture.Name }
        } | ConvertTo-Json -Compress
    } else {
        if ($options.voice -ne 'default') { $speaker.SelectVoice($options.voice) }
        $speaker.Rate = $options.rate
        $speaker.Speak($options.text)
    }
} finally { $speaker.Dispose() }
'''
DICTATION = '''
Add-Type -AssemblyName System.Speech
$installed = [System.Speech.Recognition.SpeechRecognitionEngine]::InstalledRecognizers()
if ($options.list) {
    $installed | ForEach-Object { $_.Culture.Name } | Sort-Object -Unique
    exit
}
$chosen = $installed | Where-Object { $_.Culture.Name -eq $options.locale } | Select-Object -First 1
if (-not $chosen) { throw "Install the Windows speech recognition language $($options.locale) first." }
$recognizer = [System.Speech.Recognition.SpeechRecognitionEngine]::new($chosen.Id)
try {
    $recognizer.SetInputToDefaultAudioDevice()
    $recognizer.LoadGrammar([System.Speech.Recognition.DictationGrammar]::new())
    $recognizer.InitialSilenceTimeout = [TimeSpan]::FromSeconds($options.seconds)
    $result = $recognizer.Recognize([TimeSpan]::FromSeconds($options.seconds))
    if ($result) { [Console]::WriteLine($result.Text) }
} finally { $recognizer.Dispose() }
'''
PLAY_MP3 = '''
Add-Type -AssemblyName PresentationCore,WindowsBase
$player = [System.Windows.Media.MediaPlayer]::new()
$script:failed = $false
$script:ended = $false
$player.add_MediaFailed({ $script:failed = $true })
$player.add_MediaEnded({ $script:ended = $true })
try {
    $player.Open([uri]::new($options.path))
    $player.Play()
    $deadline = [DateTime]::UtcNow.AddSeconds(180)
    while (-not ($script:ended -or $script:failed) -and [DateTime]::UtcNow -lt $deadline) {
        $frame = [System.Windows.Threading.DispatcherFrame]::new()
        $timer = [System.Windows.Threading.DispatcherTimer]::new()
        $timer.Interval = [TimeSpan]::FromMilliseconds(100)
        $timer.add_Tick({ $frame.Continue = $false })
        $timer.Start()
        [System.Windows.Threading.Dispatcher]::PushFrame($frame)
        $timer.Stop()
    }
    if (-not $script:ended) { throw 'Windows could not finish MP3 playback.' }
} finally { $player.Close() }
'''


def run(command, stdin=None, *, stop=None, timeout=20):
    deadline = time.monotonic() + timeout
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          creationflags=getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0),
                          start_new_session=os.name != 'nt') as process:
        try:
            while stop is None or not stop.is_set():
                if time.monotonic() >= deadline:
                    raise RuntimeError('The speech operation timed out.')
                try:
                    output, error = process.communicate(input=stdin, timeout=.15)
                except subprocess.TimeoutExpired:
                    stdin = None
                    continue
                if process.returncode:
                    details = re.sub(r'\x1b\[[\d;]*m', '', error.decode('utf-8', errors='replace')).strip()
                    raise RuntimeError(details.splitlines()[0] if details else 'The speech operation failed.')
                return output.decode('utf-8-sig', errors='replace').strip()
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate()
    return ''


def powershell(script, options, *, stop=None, timeout=20):
    executable = shutil.which('powershell.exe') if os.name == 'nt' else None
    if not executable:
        raise RuntimeError('System speech and microphone dictation require Windows PowerShell.')
    return run([executable, '-NoProfile', '-NonInteractive', '-STA', '-Command', SPEECH_SETUP + script],
               json.dumps(options).encode('ascii'), stop=stop, timeout=timeout)


def languages():
    return powershell(DICTATION, {'list': True}).splitlines()


def dictate(locale, seconds):
    return powershell(DICTATION, {'locale': locale, 'seconds': seconds}, timeout=seconds + 25)


def voice_mode(settings):
    weights = sorted(settings.fusion, key=lambda pair: pair[1], reverse=True)
    if not weights:
        return settings.persona
    if len(weights) > 1 and weights[0][1] == weights[1][1]:
        return COMPANION_PERSONA
    return weights[0][0]


def catalog(engine):
    if engine == 'kokoro':
        return [{'id': key, 'name': voice['name'], 'locale': voice['locale'], 'voice': voice['id'], 'available': voice['available']}
                for key, voice in kokoro_speech.catalog()['voices'].items()]
    if engine == 'edge':
        return asyncio.run(edge_speech.list_voices())
    if engine == 'system':
        result = powershell(SYSTEM_SPEECH, {'list': True})
        voices = json.loads(result) if result else []
        return [{'id': 'default', 'locale': ''}, *([voices] if isinstance(voices, dict) else voices)]
    raise ValueError('Voice source must be kokoro, edge, or system.')


def plain_text(text):
    text = re.sub(r'```[^\n]*\n?', '', text)
    text = re.sub(r'\[([^\]]+)\]\([^)]*\)', r'\1', text)
    text = re.sub(r'([,.;:!?])\s*—+\s*|\s*—+\s*([,.;:!?])|\s*—+\s*',
                  lambda match: (match[1] or match[2] or ';') + ' ', text)
    return hide_private_name(' '.join(re.sub(r'[*#_`]', '', text).split()))


def clip_boundary(text, limit, *, streaming):
    if len(text) <= limit and not streaming:
        return len(text)
    boundaries = []
    for match in SENTENCE.finditer(text, 0, limit + 1):
        end = match.end()
        prefix = text[:end].rstrip('”\'"\u005d)')
        if end <= limit and not prefix.endswith('..') and not ABBREVIATION.search(prefix):
            boundaries.append(end)
    if boundaries:
        return boundaries[-1]
    if len(text) > limit:
        space = text.rfind(' ', limit // 2, limit + 1)
        return space if space >= 0 else limit
    return 0


@dataclass(frozen=True)
class Voice:
    engine: str
    identifier: str
    rate: float | None = None
    pitch: int = 0

    def validated(self):
        if self.engine == 'kokoro' and (self.identifier == 'auto' or self.identifier in kokoro_speech.VOICES
                                        or self.identifier in kokoro_speech.VOICE_IDS):
            return self
        if self.engine == 'edge' and edge_speech.VOICE_ID.fullmatch(self.identifier):
            return self
        if self.engine == 'system' and self.identifier:
            return self
        raise ValueError('Choose a voice using /voices <kokoro|edge|system>.')

    def speak(self, text, mode, stop):
        if stop.is_set():
            return
        text = plain_text(text)
        if not any(character.isalnum() for character in text):
            return
        if self.engine == 'system':
            rate = round(10 * ((self.rate or 1) - 1))
            powershell(SYSTEM_SPEECH, {'text': text, 'voice': self.identifier, 'rate': min(10, rate)}, stop=stop, timeout=180)
            return
        limit = 400 if self.engine == 'edge' else kokoro_speech.MAX_TEXT_LENGTH
        with TemporaryDirectory(prefix='figgy-speech-') as folder:
            while text and not stop.is_set():
                end = clip_boundary(text, limit, streaming=False)
                clip, text = text[:end].strip(), text[end:].lstrip()
                if self.engine == 'edge':
                    output = Path(folder) / 'figgy.mp3'
                    audio = asyncio.run(edge_speech.synthesize({'text': clip, 'voice': self.identifier,
                                                               'rate': self.rate or 1.5, 'pitch': self.pitch}))
                else:
                    output = Path(folder) / 'figgy.wav'
                    options = {'text': clip, 'persona': mode if self.identifier == 'auto' else self.identifier}
                    if self.rate is not None:
                        options['rate'] = self.rate
                    audio = kokoro_speech.synthesize(options)
                if not stop.is_set():
                    output.write_bytes(audio)
                    play(output, stop)


def play(path, stop):
    if os.name == 'nt':
        if path.suffix == '.wav':
            run([sys.executable, '-c', 'import sys,winsound; winsound.PlaySound(sys.argv[1], winsound.SND_FILENAME | winsound.SND_NODEFAULT)',
                 str(path)], stop=stop, timeout=180)
        else:
            powershell(PLAY_MP3, {'path': str(path)}, stop=stop, timeout=185)
    elif shutil.which('afplay'):
        run(['afplay', str(path)], stop=stop, timeout=180)
    elif shutil.which('ffplay'):
        run(['ffplay', '-nodisp', '-autoexit', '-loglevel', 'error', str(path)], stop=stop, timeout=180)
    else:
        raise RuntimeError('Audio playback needs afplay or ffplay on this platform.')


class SpeechQueue:
    def __init__(self, voice, mode):
        self.voice, self.mode = voice, mode
        self.clips = Queue()
        self.stop = threading.Event()
        self.error = None
        self.pending = ''
        self.worker = threading.Thread(target=self.play_clips, daemon=True)
        self.worker.start()

    def play_clips(self):
        try:
            while (clip := self.clips.get()) is not None and not self.stop.is_set():
                self.voice.speak(clip, self.mode, self.stop)
        except Exception as exc:
            self.error = exc

    def feed(self, text, *, final=False):
        self.pending += text
        while self.pending:
            boundary = clip_boundary(self.pending, 400, streaming=not final)
            if not boundary:
                break
            self.clips.put(self.pending[:boundary])
            self.pending = self.pending[boundary:].lstrip()

    def finish(self):
        self.clips.put(None)
        while self.worker.is_alive():
            self.worker.join(.15)
        if self.error is not None:
            raise self.error

    def cancel(self):
        self.stop.set()
        self.clips.put(None)
        self.worker.join(.3)
