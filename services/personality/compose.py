"""Validated chat settings and the system prompt. Figgy has one personality, defined in services/mean/prompt.py."""
from dataclasses import asdict, dataclass
import hashlib
import math

from services.inference.recipes import LEGACY_RECIPE, recipe
from services.mean.prompt import NAME, SYSTEM

PERSONA, PERSONA_NAME = 'dark_comedian', 'Dark Comedian'  # The id is stored in saved chats, so keep it.
RETIRED = {'fusion', 'intensity', 'mood'}  # Saved by older versions. Ignored, so old chats still open.


def number(value, name, low=0, high=1):
    if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f'{name} must be a finite number from {low} to {high}.')
    return float(value)


@dataclass(frozen=True)
class Personality:
    persona: str = PERSONA
    memory: bool = True
    strength: float = 0
    max_tokens: int = 2048
    preferences: str = ''
    temperature: float = .65
    activation_recipe: str = LEGACY_RECIPE

    @classmethod
    def parse(cls, value):
        if not isinstance(value, dict) or set(value) - set(cls.__dataclass_fields__) - RETIRED:
            raise ValueError('Unsupported personality settings.')
        if not isinstance(value.get('persona', PERSONA), str):
            raise ValueError('The persona must be text.')
        tokens = value.get('max_tokens', 2048)
        if type(tokens) is not int or not 16 <= tokens <= 4096:
            raise ValueError('Response allowance must be an integer between 16 and 4096 tokens.')
        if type(value.get('memory', True)) is not bool:
            raise ValueError('memory must be true or false.')
        preferences = value.get('preferences', '')
        if not isinstance(preferences, str) or len(preferences) > 600:
            raise ValueError('Speaking preferences must be text of at most 600 characters.')
        # A chat saved with a personality that no longer exists carries on with this one.
        return cls(PERSONA, value.get('memory', True), number(value.get('strength', 0), 'Strength'), tokens,
                   preferences.strip(), number(value.get('temperature', .65), 'Chat variation', high=1.2),
                   recipe(value.get('activation_recipe', LEGACY_RECIPE))['id'])

    def document(self):
        return asdict(self)

    def render(self, *, companion=False):
        # Experiments compare prompts, so they leave out who he is.
        text = SYSTEM if companion else SYSTEM.replace(f' You are talking to {NAME}.', '')
        if self.preferences:
            text += '\nWhat he asked for about how you talk:\n' + self.preferences
        return text


PROFILE_VERSION = 'figgy-mean-v1'
PROFILE_HASH = hashlib.sha256(SYSTEM.encode()).hexdigest()


def catalog():
    return [{'id': PERSONA, 'name': PERSONA_NAME, 'description': 'Cold, serious and merciless.', 'behavior': SYSTEM}]
