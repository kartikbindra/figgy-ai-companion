"""Optional machine-local speaking preferences shared by Figgy's companions."""

import json
import logging
from pathlib import Path


STYLE_PATH = Path(__file__).resolve().parents[2] / '.neuron-dj' / 'figgy-speaking-style.json'
LOGGER = logging.getLogger(__name__)


def load_speaking_style():
    try:
        document = json.loads(STYLE_PATH.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return '', ()
    except (OSError, ValueError):
        LOGGER.warning('Could not read Figgy speaking style from %s', STYLE_PATH)
        return '', ()

    if isinstance(document, dict):
        guidance = document.get('guidance')
        examples = document.get('examples', [])
        if (isinstance(guidance, str) and guidance.strip()
                and isinstance(examples, list)
                and all(isinstance(example, str) and example.strip() for example in examples)):
            return guidance.strip(), tuple(example.strip() for example in examples)

    LOGGER.warning('Invalid Figgy speaking style in %s', STYLE_PATH)
    return '', ()
