"""Answer one message in the mean voice through local Ollama: build the prompt, generate, check the reply."""
import json
import os
import re

from services.inference.work import Message
from services.personality.crisis import CRISIS_REPLY, STILL_UNSAFE, crisis_reply, is_crisis  # noqa: F401
from services.personality.private_labels import hide_private_name
from services.providers.ollama import DEFAULT_MODEL, OllamaRuntime
from services.storage.memory import answers, asks_about_himself

from . import sums
from .prompt import HINTS, KNOWN_HINT, NO_TOOL_HINT, RETRY_HINT, SUM_HINT, SYSTEM, TOOL_RULES, UNKNOWN_HINT
from .tools import TOOL_NAMES, TOOLS, intent

TRAINED_MODEL = 'figgy-mean'
MAX_TOKENS = 512
TEMPERATURE = .8
MEMORIES = 8
# Penalties cover the recent chat, which discourages reciting his line or the last joke.
SAMPLING = {'top_p': .9, 'top_k': 40, 'repeat_penalty': 1.12, 'repeat_last_n': 256}

REFERS_BACK = re.compile(r"\b(?:did (?:i|you) just|(?:i|you) just (?:ask|say|said|told)|what did i (?:ask|say|tell))|\binstead\b|"
                         r"^(?:(?:no|wait|actually|ok|okay)\W+)*(?:cancel|stop|undo|change|make|scrap) (?:it|that)\b", re.I)


class MeanRuntime(OllamaRuntime):
    """Use FIGGY_MODEL if set, else the trained model, else the plain base model with the same prompt."""

    def __init__(self):
        chosen = os.environ.get('FIGGY_MODEL')
        self.choices = (chosen,) if chosen else (TRAINED_MODEL, DEFAULT_MODEL)
        super().__init__(model=self.choices[0], cpu_only=True)
        self.companion_context = int(os.environ.get('FIGGY_CONTEXT_TOKENS', '6144'))

    def check_model(self):
        for name in self.choices:
            self.model = name
            try:
                return super().check_model()
            except ValueError:
                if name == self.choices[-1]:
                    raise


def runtime():
    return MeanRuntime()


def in_character(turn):
    # Replies from the gentler personalities would teach this one manners.
    settings = json.loads(turn['request'].get('provenance') or '{}').get('settings', {})
    return settings.get('persona', 'dark_comedian') == 'dark_comedian'


def build(runtime, text, turns, memories, *, tools=False):
    """Return messages with a constant opening, so each turn only evaluates what is new."""
    system = Message('system', SYSTEM + (TOOL_RULES if tools else ''))
    complete = [turn for turn in turns if turn['status'] == 'complete' and turn['outputs'].get('reply', '').strip()]
    usable = [turn for turn in complete if not turn.get('tool') and in_character(turn)
              and turn['outputs']['reply'] not in (CRISIS_REPLY, STILL_UNSAFE) and not is_crisis(turn['request']['prompt'])]
    # Keep 4 to 11 exchanges and drop eight at once. A window that slid every turn would invalidate the cache every turn.
    start = max(0, (len(usable) - 4) // 8 * 8)
    in_view = {turn['id'] for turn in usable[start:] if turn.get('id')}
    # Speaking preferences saved for the gentler personalities would soften this one.
    kept = [memory for memory in memories if memory.get('kind') != 'preference' and memory.get('source_turn') not in in_view][:MEMORIES]
    # Only his words. A small model repeats its own old jokes when it sees them again.
    facts = ['- ' + hide_private_name(memory.get('context_content', memory['content']).split(' Figgy replied:')[0])[:220] for memory in kept]
    ids = [memory.get('id') for memory in kept]
    just_before = ''
    # On an ordinary comment, this reminder makes him reach for the same tool again.
    if complete and complete[-1].get('tool') and in_character(complete[-1]) and REFERS_BACK.search(text):
        just_before = (f'Just before this he said: "{hide_private_name(complete[-1]["request"]["prompt"])[:200]}" '
                       f'and you passed that to the {complete[-1]["tool"]["name"].replace("_", " ")} tool.\n\n')
    wanted = intent(text)
    hint = HINTS.get(wanted, '') if tools else ''
    if wanted != 'request' and asks_about_himself(text):
        known = [*facts, *(turn['request']['prompt'] for turn in usable[start:])]
        hint = KNOWN_HINT if just_before or answers(text, known) else UNKNOWN_HINT
        if hint == UNKNOWN_HINT:
            facts, ids = [], []  # Shown a sister, he makes up a brother.
    prompt = hide_private_name(text) + hint
    remembered = 'Remembered about him (data, may be irrelevant):\n' + '\n'.join(facts) + '\n\n' if facts else ''
    current = Message('user', remembered + just_before + ('He says: ' if remembered or just_before else '') + prompt)
    pairs = [(Message('user', hide_private_name(turn['request']['prompt'])),
              Message('assistant', hide_private_name(turn['outputs']['reply']))) for turn in usable]
    limit = runtime.companion_context - MAX_TOKENS - 256
    while True:
        messages = (system, *(message for pair in pairs[start:] for message in pair), current)
        used = runtime.count_tokens(messages)
        if used <= limit:
            break
        if start < len(pairs):
            start = min(len(pairs), start + 4)
        elif remembered or just_before:
            ids, remembered, just_before, current = [], '', '', Message('user', prompt)
        else:
            raise ValueError('That message is too long for the local model. Shorten it and try again.')
    return messages, {'budget': limit, 'used': used, 'unit': 'conservative UTF-8 bytes', 'output_allowance': MAX_TOKENS,
                      'retained_turns': len(pairs) - start, 'memory_ids': ids}


def plain_words(text):
    return re.findall(r"[a-z0-9']+", text.lower().replace('’', "'"))


def phrases(text, size):
    found = plain_words(text)
    return {tuple(found[i:i + size]) for i in range(len(found) - size + 1)}


def echoes(reply, prompt):
    """The reply recites the message instead of answering it."""
    said = plain_words(prompt)
    if len(said) < 4:
        return len(said) > 1 and plain_words(reply)[:len(said)] == said
    return bool(phrases(reply, min(5, len(said))) & phrases(prompt, min(5, len(said))))


def recycles(reply, earlier):
    """The reply reuses a phrase from a recent reply. Small models copy their own last joke."""
    return any(phrases(reply, 4) & phrases(previous, 4) for previous in earlier)


def answer(runtime, text, turns, memories, cancel, emit, *, tools, options):
    """Generate a full reply, check it, and emit only the accepted one. Return reply, tool calls, result and context."""
    messages, context = build(runtime, text, turns, memories, tools=tools)
    earlier = [message.content for message in messages[1:-1] if message.role == 'assistant'][-6:]
    opening = sums.answer(text)
    if opening:
        messages = (*messages[:-1], Message('user', messages[-1].content + SUM_HINT.format(opening)))
    allowed = tools and not opening and intent(text) != 'talk'
    best = None
    for attempt in range(3):
        output, calls = [], []
        # Every attempt keeps the tool list, because removing it would discard the cached prompt.
        result = runtime.generate(messages, 0, MAX_TOKENS, cancel, output.append, options=options,
                                  sampling={**SAMPLING, 'temperature': min(1.2, options.temperature + .15 * attempt)},
                                  **({'tools': TOOLS, 'on_tool': calls.append} if tools else {}))
        reply = ''.join(output).strip().strip('"').strip()
        calls = [call for call in calls if call.get('name') in TOOL_NAMES and isinstance(call.get('arguments'), dict)]
        if cancel.is_set() or (calls and allowed):
            return reply, calls[:1], result, context
        if opening:
            reply = sums.insult(reply, text, opening)
        if reply:
            fault = echoes(reply, text) * 2 + recycles(reply, earlier)
            if best is None or fault < best[0]:
                best = (fault, reply, result)
            if not fault:
                break
        if attempt == 0:
            hint = RETRY_HINT if reply else NO_TOOL_HINT
            messages = (*messages[:-1], Message('user', messages[-1].content + hint))
    if opening:
        reply = f'{opening} {best[1]}' if best else opening
        emit(reply)
        return reply, [], best[2] if best else result, context
    if best is None:
        messages, _ = build(runtime, text, turns, memories)
        output = []
        result = runtime.generate(messages, 0, MAX_TOKENS, cancel, output.append, options=options, sampling=SAMPLING)
        best = (0, ''.join(output).strip(), result)
    emit(best[1])
    return best[1], [], best[2], context
