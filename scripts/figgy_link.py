"""Share one desktop and one handheld session with the Figgy Phone listener."""
from base64 import b64encode
from collections import deque
import re
from threading import Lock
from time import monotonic
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


Phase = Literal['idle', 'listening', 'thinking', 'speaking', 'reconnecting', 'offline']
ACTIVITY_PATTERN = r'^[a-f0-9]{32}$'
LIVE_SECONDS = 60  # crowded Wi-Fi can silence the handheld for a while
AUDIO_SECONDS = 180  # how long an unplayed reply is kept
MAX_RECORDING = 16000 * 2 * 25
MAX_REPLY_AUDIO = 24_000 * 2 * 90 + 44


class TimerState(BaseModel):
    model_config = ConfigDict(extra='forbid')
    kind: Literal['timer', 'pomodoro']
    phase: Literal['focus', 'break'] | None
    paused: bool
    remaining: int = Field(ge=0, le=86400, strict=True)


class HandheldState(BaseModel):
    model_config = ConfigDict(extra='forbid')
    phase: Phase
    timer: TimerState | None = None
    stop: str | None = Field(default=None, pattern=ACTIVITY_PATTERN)
    finished: str | None = Field(default=None, pattern=ACTIVITY_PATTERN)


class DesktopState(BaseModel):
    model_config = ConfigDict(extra='forbid')
    phase: Phase
    timer: TimerState | None = None
    activity: str | None = Field(default=None, pattern=ACTIVITY_PATTERN)
    ready_for_recording: bool = False


def valid_activity(value):
    return isinstance(value, str) and re.fullmatch(ACTIVITY_PATTERN, value) is not None


def timer_status(timer, elapsed):
    if timer is None:
        return None
    data = timer.model_dump()
    if not timer.paused:
        data['remaining'] = max(0, timer.remaining - int(elapsed))
    return data


class FiggyLink:
    def __init__(self, persona, *, clock=monotonic):
        self.persona = persona
        self.clock = clock
        self.lock = Lock()
        self.desktop = DesktopState(phase='offline')
        self.device = HandheldState(phase='offline')
        self.desktop_seen = self.device_seen = float('-inf')
        self.recording = None
        self.audio = None
        self.stop = None
        self.clip = None, bytearray()
        self.past_clips = deque(maxlen=20)
        self.delivered = None
        self.packed = None, b''

    def _live_activity(self, now):
        if now - self.desktop_seen <= LIVE_SECONDS and self.desktop.activity:
            return self.desktop.activity
        return self._audio_activity(now)

    def _audio_activity(self, now):
        if (self.audio and self.audio[0] != self.stop and now - self.audio[2] <= AUDIO_SECONDS
                and now - self.device_seen <= LIVE_SECONDS):
            return self.audio[0]
        return None

    def status(self):
        persona = self.persona()
        with self.lock:
            now = self.clock()
            desktop_age = now - self.desktop_seen
            device_age = now - self.device_seen
            device_online = device_age <= LIVE_SECONDS
            desktop_online = desktop_age <= LIVE_SECONDS
            activity = self._live_activity(now)
            handheld_phase = self.device.phase if device_online else 'offline'
            desktop_phase = self.desktop.phase if desktop_online else 'offline'
            return {
                'persona': persona,
                'desktop': {'online': desktop_online, 'phase': desktop_phase,
                            'timer': timer_status(self.desktop.timer, desktop_age) if desktop_online else None},
                'device': {'online': device_online, 'phase': handheld_phase,
                           'timer': timer_status(self.device.timer, device_age) if device_online else None},
                'activity': activity if activity != self.stop else None,
            }

    def request_stop(self, activity):
        # A delayed or retried stop must never interrupt a different reply.
        with self.lock:
            if activity == self.stop:
                return True
            if activity != self._live_activity(self.clock()):
                return False
            self.stop = activity
            return True

    def sync_desktop(self, state):
        with self.lock:
            now = self.clock()
            self.desktop, self.desktop_seen = state, now
            recording = None
            if self.recording and now - self.recording[1] > 12:
                self.recording = None
            if state.ready_for_recording and self.recording:
                recording = b64encode(self.recording[0]).decode('ascii')
                self.recording = None
            return {'recording': recording, 'stop': self.stop, 'device_activity': self._audio_activity(now),
                    'device_online': now - self.device_seen <= LIVE_SECONDS}

    def heartbeat(self, state):
        with self.lock:
            now = self.clock()
            if now - self.device_seen > LIVE_SECONDS:
                self.audio = None
            self.device, self.device_seen = state, now
            if state.stop and state.stop == self._live_activity(now):
                self.stop = state.stop
            if self.audio and self.audio[0] == state.finished:
                self.audio = None
            activity = self._live_activity(now)
            audio = self._audio_activity(now)
            return {
                'phase': self.desktop.phase if now - self.desktop_seen <= LIVE_SECONDS else 'offline',
                'activity': activity,
                'stop': self.stop,
                'audio': audio if audio == activity else None,
            }

    def add_to_clip(self, clip, offset, data):
        """Append one numbered block. Return False if an earlier one is missing.

        Weak Wi-Fi can deliver a repeated block late, after newer ones. It must not undo them.
        """
        with self.lock:
            if offset == 0 and clip != self.clip[0] and clip not in self.past_clips:
                self.past_clips.append(self.clip[0])
                self.clip = clip, bytearray()
            name, packed = self.clip
            if name != clip or offset > len(packed):
                return False
            if offset + len(data) > len(packed):
                packed[offset:] = data
            return True

    def finish_clip(self, clip, decode):
        """Queue a complete clip. Asking again after a lost answer does not queue it twice."""
        with self.lock:
            if clip == self.delivered:
                return True
            if clip != self.clip[0]:
                return False
            packed = bytes(self.clip[1])
        if not self.queue_recording(decode(packed)):
            return False
        with self.lock:
            self.delivered = clip
            self.past_clips.append(clip)
            self.clip = None, bytearray()
        return True

    def queue_recording(self, frames):
        with self.lock:
            now = self.clock()
            if (now - self.device_seen > LIVE_SECONDS or now - self.desktop_seen > LIVE_SECONDS
                    or not self.desktop.ready_for_recording
                    or self._live_activity(now) or (self.recording and now - self.recording[1] <= 12)):
                return False
            self.recording = (frames, now)
            return True

    def publish_audio(self, activity, wav):
        if len(wav) > MAX_REPLY_AUDIO:
            return False
        with self.lock:
            now = self.clock()
            if activity != self.desktop.activity or activity == self.stop or now - self.device_seen > LIVE_SECONDS:
                return False
            self.audio = (activity, wav, now)
            return True

    def compressed(self, activity, wav, encode):
        """Keep the last compressed reply, so resuming a download starts at once."""
        name, packed = self.packed
        if name != activity:
            packed = encode(wav[44:])
            self.packed = activity, packed
        return packed

    def get_audio(self, activity):
        with self.lock:
            if (self.audio and self.audio[0] == activity != self.stop
                    and self.clock() - self.audio[2] <= AUDIO_SECONDS):
                return self.audio[1]
            return None
