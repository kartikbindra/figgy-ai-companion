"""Microsoft Edge's online text-to-speech catalog and MP3 synthesis."""
import asyncio
import re

from services.inference.jobs import JobError


FIGGY_VOICE = 'en-GB-RyanNeural'

# Keep the suggestions from Figgy's original voice picker when Microsoft lists them.
ORIGINAL_PICKS = {
    'en-US-GuyNeural': 'Dark Comedian',
    FIGGY_VOICE: 'Existentialist',
    'en-US-ChristopherNeural': 'Unhinged Villain',
    'en-US-EricNeural': 'Hopeless Romantic',
    'en-US-RogerNeural': 'First-Principles Thinker',
    'en-US-AnaNeural': 'Dark Comedian',
    'en-AU-WilliamNeural': 'Dark Comedian',
}
VOICE_ID = re.compile(r'(?P<locale>[a-z]{2,3}(?:-[A-Z][a-z]{3})?-[A-Z]{2}(?:-[A-Za-z0-9]+)*)-(?P<name>[A-Za-z0-9]+Neural)')


def edge_tts_module():
    try:
        import edge_tts
    except ImportError as exc:
        raise JobError(503, 'Microsoft Edge voices need the edge-tts package in the Figgy environment.') from exc
    return edge_tts


async def list_voices():
    edge_tts = edge_tts_module()
    try:
        async with asyncio.timeout(12):
            catalog = await edge_tts.list_voices()
    except Exception as exc:
        raise JobError(502, 'The Microsoft Edge voice list is unavailable. Try again in a moment.') from exc
    voices = []
    for voice in catalog:
        identifier, locale = voice['ShortName'], voice['Locale']
        if VOICE_ID.fullmatch(identifier):
            name = identifier.removeprefix(locale + '-').removesuffix('Neural')
            voices.append({'id': identifier, 'name': name, 'locale': locale, 'suggested_for': ORIGINAL_PICKS.get(identifier)})
    return sorted(voices, key=lambda voice: (voice['locale'], voice['name']))


async def synthesize(body):
    if set(body) - {'text', 'voice', 'rate', 'pitch'}:
        raise ValueError('Speech accepts text, voice, rate, and pitch.')
    text, voice = body.get('text'), body.get('voice', FIGGY_VOICE)
    rate, pitch = body.get('rate', 1), body.get('pitch', 0)
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= 400:
        raise ValueError('Enter 1 to 400 characters of text to speak.')
    match = VOICE_ID.fullmatch(voice) if isinstance(voice, str) and len(voice) <= 80 else None
    if not match:
        raise ValueError('Choose a Microsoft Edge voice from the catalog.')
    if type(rate) not in (int, float) or not .75 <= rate <= 2.5:
        raise ValueError('Speaking speed must be between 0.75 and 2.5.')
    if type(pitch) is not int or not -30 <= pitch <= 30:
        raise ValueError('Pitch must be an integer between -30 and 30 Hz.')

    edge_tts = edge_tts_module()
    audio = bytearray()
    # The library's shorthand parser expects a region immediately after the language.
    # Use the catalog's full name format for locales that include a script as well.
    full_voice = f"Microsoft Server Speech Text to Speech Voice ({match['locale']}, {match['name']})"
    try:
        async with asyncio.timeout(20):
            stream = edge_tts.Communicate(text.strip(), full_voice, rate=f'{round((rate - 1) * 100):+d}%',
                                          pitch=f'{pitch:+d}Hz', connect_timeout=8, receive_timeout=10)
            async for chunk in stream.stream():
                if chunk['type'] == 'audio':
                    audio.extend(chunk['data'])
    except Exception as exc:
        raise JobError(502, 'Microsoft Edge could not synthesize this audio. Try again or choose another voice.') from exc
    if not audio:
        raise JobError(502, 'Microsoft Edge returned no audio for this voice.')
    return bytes(audio)
