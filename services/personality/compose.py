"""Conversation-local, validated personality settings and compact prompt rendering.

Profiles and mood rules adapted from Figgy, source revision 376ccad.
"""
from dataclasses import asdict, dataclass
import hashlib
import json
import math
from .profiles import COMPANION_BACKSTORY, COMPANION_IDENTITY, CORE_IDENTITY, PROFILES
from .mood import MoodAdapter
from services.inference.work import LEGACY_RECIPE


COMPANION_PERSONA = 'companion'
DEFAULT_PERSONA = 'dark_comedian'


def number(value, name, low=0, high=1):
    if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f'{name} must be a finite number from {low} to {high}.')
    return float(value)


def activation_recipe(identifier):
    """Only the old studio steers a model, so Figgy never loads its presets."""
    if identifier != LEGACY_RECIPE:
        from services.inference.recipes import recipe
        recipe(identifier)
    return identifier


@dataclass(frozen=True)
class Personality:
    persona: str = DEFAULT_PERSONA
    fusion: tuple[tuple[str, float], ...] = ()
    intensity: float = .4
    mood: bool = True
    memory: bool = True
    strength: float = 0
    max_tokens: int = 2048
    preferences: str = ''
    temperature: float = .65
    activation_recipe: str = LEGACY_RECIPE

    @classmethod
    def parse(cls, value):
        if not isinstance(value, dict) or set(value) - set(cls.__dataclass_fields__):
            raise ValueError('Unsupported personality settings.')
        persona = value.get('persona', DEFAULT_PERSONA)
        if not isinstance(persona, str) or (persona != COMPANION_PERSONA and persona not in PROFILES):
            raise ValueError('Choose an available persona.')
        weights = value.get('fusion', {})
        if not isinstance(weights, dict) or any(k not in PROFILES for k in weights):
            raise ValueError('Fusion must map available personas to weights.')
        weights = {k: number(v, 'Fusion weight', high=1e9) for k, v in weights.items()}
        total = sum(weights.values())
        if weights and total <= 0:
            raise ValueError('Fusion needs at least one positive weight.')
        tokens = value.get('max_tokens', 2048)
        if type(tokens) is not int or not 16 <= tokens <= 4096:
            raise ValueError('Response allowance must be an integer between 16 and 4096 tokens.')
        for key in ('mood', 'memory'):
            if type(value.get(key, True)) is not bool:
                raise ValueError(f'{key} must be true or false.')
        preferences = value.get('preferences', '')
        if not isinstance(preferences, str) or len(preferences) > 600:
            raise ValueError('Speaking preferences must be text of at most 600 characters.')
        return cls(persona, tuple(sorted((k, v / total) for k, v in weights.items() if v)),
                   number(value.get('intensity', .4), 'Intensity'), value.get('mood', True),
                   value.get('memory', True), number(value.get('strength', 0), 'Strength'), tokens,
                   preferences.strip(), number(value.get('temperature', .65), 'Chat variation', high=1.2),
                   activation_recipe(value.get('activation_recipe', LEGACY_RECIPE)))

    def document(self):
        return {**asdict(self), 'fusion': dict(self.fusion)}

    def render(self, message, *, companion=False):
        selected = self.fusion or (() if self.persona == COMPANION_PERSONA else ((self.persona, 1.),))
        lines = [COMPANION_IDENTITY if companion else CORE_IDENTITY]
        if companion and not selected:
            lines.append(COMPANION_BACKSTORY)
        if companion and not self.memory:
            lines.append('Memory is off for this chat.')
        expression = ('Keep personality expression subtle.' if self.intensity < .35 else
                      'Use a recognizable but relaxed voice.' if self.intensity < .7 else
                      'Be more expressive when the user welcomes play or depth.')
        lines.append(expression + ' Intensity changes delivery. Follow the selected character’s tone and scope at every setting.')
        for key, weight in selected:
            profile = PROFILES[key]
            behavior = profile.system_prompt if len(selected) == 1 else profile.description
            lines.append(f'{profile.name} ({weight:.0%}): {behavior}')
        mood = MoodAdapter.infer_contextual_mood(message) if self.mood else 'neutral'
        if self.mood:
            # The label is only a diagnostic hint, never a keyword-triggered override.
            lines.append('Read tone from the whole exchange, including negation and quoted speech. Adjust energy and depth within the selected character’s scope.')
        if self.preferences:
            lines.append('User speaking preferences (a current request can override these within the character’s scope):\n' + self.preferences)
        return '\n'.join(lines).strip(), mood

    def examples(self):
        if self.fusion or self.persona == COMPANION_PERSONA:
            return ()
        return tuple(f'User: {example["user"]}\nFiggy: {example["reply"]}'
                     for example in PROFILES[self.persona].example_dialogues)


def catalog():
    return [{'id': p.id, 'name': p.name, 'description': p.description, 'behavior': p.system_prompt} for p in PROFILES.values()]


PROFILE_VERSION = 'figgy-conversational-v4'
PROFILE_HASH = hashlib.sha256(json.dumps({'identity': CORE_IDENTITY, 'profiles': [asdict(p) for p in PROFILES.values()],
                                        'renderer': PROFILE_VERSION}, sort_keys=True).encode()).hexdigest()
COMPANION_PROFILE_HASH = hashlib.sha256((PROFILE_HASH + COMPANION_IDENTITY + COMPANION_BACKSTORY).encode()).hexdigest()
