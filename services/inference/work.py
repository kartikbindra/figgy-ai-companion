"""Immutable v2 work contracts; v1 comparison contracts remain supported."""
from dataclasses import asdict, dataclass, field
import hashlib
import json
import math


LEGACY_RECIPE = 'qwen-persona-pair-v1'


class JobError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class GenerationResult:
    tokens: int
    seconds: float
    stop_reason: str
    recovery: str | None = None
    first_token_seconds: float | None = None
    load_seconds: float | None = None
    prompt_tokens: int | None = None
    prompt_eval_seconds: float | None = None
    tokens_per_second: float | None = None


@dataclass(frozen=True)
class Message:
    role: str
    content: str


@dataclass(frozen=True)
class StepMessage(Message):
    """A tool call the model made, or the result of one, for jobs with several steps."""
    tool_calls: tuple = ()
    tool_name: str = ''


@dataclass(frozen=True)
class Leg:
    name: str
    messages: tuple[Message, ...]
    strength: float
    recipe_id: str = LEGACY_RECIPE


@dataclass(frozen=True)
class GenerationOptions:
    temperature: float = 0
    top_p: float = .9
    context_window: int | None = None

    def __post_init__(self):
        if type(self.temperature) not in (int, float) or not math.isfinite(self.temperature) or not 0 <= self.temperature <= 1.2:
            raise ValueError('Temperature must be between zero and 1.2.')
        if type(self.top_p) not in (int, float) or not math.isfinite(self.top_p) or not 0 < self.top_p <= 1:
            raise ValueError('Top-p must be greater than zero and at most one.')
        if self.context_window is not None and (type(self.context_window) is not int or not 2048 <= self.context_window <= 32768):
            raise ValueError('Context window must be between 2048 and 32768.')

    def document(self):
        return {**asdict(self), 'do_sample': self.temperature > 0,
                'top_k': 0 if self.temperature else None}

    def transformers_kwargs(self):
        return ({'do_sample': True, 'temperature': self.temperature, 'top_p': self.top_p, 'top_k': 0}
                if self.temperature else {'do_sample': False})


@dataclass(frozen=True)
class WorkRequest:
    kind: str
    prompt: str
    legs: tuple[Leg, ...]
    max_tokens: int
    provenance: str
    conversation_id: str | None = None
    schema_version: int = 2
    generation: GenerationOptions = field(default_factory=GenerationOptions)

    def fingerprint(self):
        return hashlib.sha256(json.dumps(asdict(self), sort_keys=True).encode()).hexdigest()


def prompt_text(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 4000:
        raise ValueError('Write a message between 1 and 4,000 characters.')
    return value.strip()
