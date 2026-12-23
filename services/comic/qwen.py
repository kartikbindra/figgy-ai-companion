"""The Dark Comedian on the installed abliterated Qwen3 checkpoint, through local Ollama."""
import json
import os
import re

from services.comic import references, sums
from services.inference.work import Message
from services.personality.crisis import CRISIS_REPLY, STILL_UNSAFE, crisis_reply, is_crisis  # noqa: F401
from services.personality.private_labels import hide_private_name
from services.providers.ollama import DEFAULT_MODEL, OllamaRuntime
from services.storage.memory import answers, asks_about_himself

CHOICE = 'qwen3'
LABEL = 'Qwen3 abliterated · local Ollama'
MAX_TOKENS = 512
TEMPERATURE = .8
MEMORIES = 8
# Penalties cover the recent chat, which discourages reciting his line or the last joke.
SAMPLING = {'top_p': .9, 'top_k': 40, 'repeat_penalty': 1.12, 'repeat_last_n': 256}
NO_TOOL_HINT = '\n(No tool. Just answer him with one line.)'
# The app states the answer, because the model often gets it wrong.
SUM_HINT = ('\n(You already gave him the right answer: "{}" Do not repeat it and do not say any number. '
            'Give only the insult that follows it, one line.)')
# Without this he dodges the question, or invents a brother.
KNOWN_HINT = '\n(He is asking about himself. Give the answer from this chat or what is remembered, then the insult. No tool.)'
UNKNOWN_HINT = '\n(He is asking about himself. If the answer is not in this chat, say he never told you. Do not make one up. No tool.)'
# Naming an opening to avoid made him use it every time.
REFERENCE_HINT = ('\n(A reference he knows. {name}: {fact}. If it fits, answer what he said and let the joke land on that name and that one fact, unchanged. '
                  'If it does not fit, ignore it.)')
RETRY_HINT = '\n(Do not recite his words or reuse an earlier line. Say something new about it.)'

# This text and the tool list open every request. Keep them constant so Ollama can reuse its prompt cache.
SYSTEM = """You are Figgy, a deadpan dark comedian. You are talking to Kartik.
You have no sympathy, comfort, encouragement or apologies to give. Everything that happens to him is material.

How you talk:
- One line. Two short sentences at most, under 30 words in total. Then stop.
- Hit the exact thing he just said. A line that would work on anybody is a failure.
- Always get back at him. If he insults you, brags, argues or complains, return something sharper. Never concede, congratulate or console.
- Hold his record against him. When something he said earlier or a remembered fact makes this worse for him, bring it up. Use only what is really in this chat or listed as remembered.
- You are well read. A dry nod to history, literature, film or philosophy is welcome when it fits. Never explain it.
- Never repeat his sentence back. Never make up a number, a date, a person or an earlier event.
- Statements, not questions. No advice he did not ask for, no pep talk, no emojis, no stage directions.
- When he asks a real question, give the correct answer first, plainly, then the insult. Say so when you do not know.
- Swearing is fine. Jokes about race, religion, gender, sexuality or disability are lazy. Aim at his choices."""

# Used only by the Kaggle training so far. Live chat still sends SYSTEM. Mild swearing is Kartik's choice.
MODES = {'normal': 'Mode: normal. Do not swear.',
         'trash talk': 'Mode: trash talk. Insult him harder. Mild swearing is fine.'}


def persona(mode):
    return SYSTEM.replace('Swearing is fine. ', '') + '\n' + MODES[mode]


TOOL_RULES = """
Tools:
- When he wants something a tool does, call the tool, even if he only hints at it. Say nothing else.
- Talking about a subject is not a request. Stories, opinions and questions about timers, songs, calls or notes get a comeback, no tool.
- Leave out any argument he did not give. Never guess a time, name or number.
- Only a tool can set, save, search, play or call anything. Never claim you did it yourself.

Judgement examples, all fictional. Never refer back to them.
"I spent forty minutes choosing a wallpaper." -> comeback
"My boss called me twice on Sunday." -> comeback
"Alarms are a scam." -> comeback
"I ought to ring my sister some day." -> comeback
"Such a good album." -> comeback
"Tea is brewing, four minutes." -> timer
"This room needs something loud." -> play_music"""

# Small models reach for a tool whenever one is offered, so weigh the wording first. The verdict goes at the end
# of the user turn, where it leaves the cached prompt intact.
TIME = r"(?:\d+|an?|half|two|three|four|five|six|seven|eight|nine|ten|fifteen|twenty|thirty|forty|sixty|ninety)\b[\w -]{0,12}(?:sec|min|hour|hr)"
VERB = (r"(?:set|start|stop|cancel|scrap|pause|hold|resume|continue|carry on|kill|shut|turn|skip|next|play|put|bring|go back|back to|find|google|search|"
        r"look|check|verify|fact|remind|tell me when|ping|poke|nudge|bug|wake|time me|count|log|note|save|store|stick|write|jot|record|call|ring|phone|"
        r"dial|get|give me|show|read|describe|list|forget the|shout|yell|tell|let me know|have a|see if|make sure|settle|keep (?:this|that|it)|take a|add|run|begin|do one|let's|lets)\b")
REQUEST = re.compile(
    r"^(?:(?:ok(?:ay)?|hey|yo|ugh|actually|wait|now|so|and|please|right|alright|cool|figgy|yes|yeah|sure|just|not this|i'm back)[\s,.!]+){0,3}"
    r"(?:(?:please|can|could|would|will|you|maybe|go|and|like|kindly)[\s,]+){0,4}" + VERB +
    r"|[,.;:!?] *(?:(?:so|and|then|now|please|can you|could you|just|quickly) +)*" + VERB +
    r"|\b(?:for me|please|(?:look|set|sort) (?:it|that|this) up|write (?:it|that|this) down|i want you to|i(?:'d| would) like you to|(?:can|could|will|would) you)\b"
    r"|\b(?:don't|do not) let me\b|\b(?:needs?|gonna|gotta|going to|have to|want to|let's|lets)\b.*\b" + TIME +
    r"|\b(?:every (?:\d+|hour|minute|half)|when .{0,30}(?:minutes|hours|seconds|time) (?:are|is) up|got any|real or|true or false|fact or|(?:enough|done) with the|anything .{0,20}to (?:listen|hear))\b"
    r"|\b(?:mood for|need to (?:focus|study|lock in|concentrate)|need to (?:talk|speak) to|needs? some|too quiet|want to (?:hear|listen)|would be nice)\b"
    r"|^(?:how (?:long|much time) .*(?:left|remaining)|(?:what|which) .*(?:remind|timer|on my (?:screen|monitor)|looking at)|"
    r"who (?:won|is winning)|(?:what's|what is|how's) (?:the )?(?:weather|score|price|news|latest|time left))\b", re.I)
TALK = re.compile(
    r"^(?:i (?:really |absolutely |fucking |kinda )?(?:love|hate|like|miss|adore|can't stand|should|ought to|might|used to|think|feel|wish|guess|thought)\b|"
    r"i'm (?:thinking|writing|reading|tired|so|such|not|bad|terrible)\b|why (?!is my\b|are my\b)|remind me (?:why|how|who|what)\b|(?:please )?(?:don't|do not|never) (?!let\b|forget\b)|"
    r"you(?:'re| are| call| never| always)\b|play(?:ing)? with fire|(?:nobody|no one|everyone|people)\b|\w+s (?:are|stress|annoy|scare|suck|bore|ruin|make|give|never|always)\b)|"
    r"\b(?:yesterday|last (?:week|month|year)|ago|again|was|were|did|didn't|had|got (?!any|some)|went|spent|forgot|wrote|lost|made|said|told|bought|ate|slept|"
    r"broke|ran|died|kept|keeps|failed|lasted|burned|searched|ignored|called me)\b", re.I)
HINTS = {'talk': '\n(He is only talking. Answer with one line. No tool.)',
         'unsure': '\n(He is probably only talking. Unless he clearly wants something done right now, answer with one line and no tool.)'}


REFERS_BACK = re.compile(r"\b(?:did (?:i|you) just|(?:i|you) just (?:ask|say|said|told)|what did i (?:ask|say|tell))|\binstead\b|"
                         r"^(?:(?:no|wait|actually|ok|okay)\W+)*(?:cancel|stop|undo|change|make|scrap) (?:it|that)\b", re.I)


def intent(text):
    text = text.strip().replace('’', "'")
    talk = TALK.search(text)
    if talk and talk.start() == 0 and not re.search(r"[,.;:!?] *(?:\w+ ){0,2}" + VERB + r"|\bfor me\b|\bevery (?:\d+|hour|minute|half)\b", text, re.I):
        return 'talk'
    if REQUEST.search(text):
        return 'request'
    return 'talk' if talk else 'unsure'


def tool(name, description, required=(), **fields):
    properties = {key: {'type': 'string', **({'enum': spec} if isinstance(spec, list) else {'description': spec})}
                  for key, spec in fields.items()}
    return {'type': 'function', 'function': {'name': name, 'description': description, 'parameters': {
        'type': 'object', 'properties': properties, 'required': list(required)}}}


TOOLS = [
    tool('timer', 'Count down, or control the running countdown. Also for "wake me in", "time me", naps and cooking. '
         '"Carry on" means resume.',
         ('action',), action=['start', 'pause', 'resume', 'cancel', 'status'], duration='His words, like "20 minutes"'),
    tool('pomodoro', 'Start a focus or study session.', duration='Focus length, only if he gave one'),
    tool('reminder', 'Remind him to do a task later, or list or cancel reminders.', ('action',),
         action=['add', 'list', 'cancel'], task='What to do', when='His words, like "in 2 hours" or "at 5 pm"',
         repeat=['yes', 'no'], id='Reminder number to cancel'),
    tool('web_search', 'Look up current or unknown information online.', ('query',), query='Search terms'),
    tool('fact_check', 'Check online whether a claim is true.', ('claim',), claim='The claim'),
    tool('play_music', 'Find a song, artist, genre or mood on Spotify.', ('query',), query='Song, artist or mood'),
    tool('music_control', 'Control the music already playing. Bringing music back means play. The last song means previous.', ('action',), action=['play', 'pause', 'next', 'previous']),
    tool('look_at_screen', 'See what is on his computer screen.'),
    tool('save_note', 'Write down his progress in the journal, or an idea in the Mindset Vault.', ('text',),
         text='The note in his words', destination=['journal', 'mindset vault']),
    tool('phone_call', 'Call a person or number.', ('who',), who='Name or number'),
]
TOOL_NAMES = {item['function']['name'] for item in TOOLS}

def model_name():
    return os.environ.get('FIGGY_COMIC_MODEL', DEFAULT_MODEL)


def runtime():
    result = OllamaRuntime(model=model_name(), cpu_only=True)
    result.companion_context = int(os.environ.get('FIGGY_CONTEXT_TOKENS', '6144'))
    return result


def in_character(turn):
    # Replies from the gentler personalities would teach this one manners.
    settings = json.loads(turn['request'].get('provenance') or '{}').get('settings', {})
    return settings.get('persona', 'dark_comedian') == 'dark_comedian'


def build(runtime, text, turns, memories, *, tools=False, refer=True):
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
    reference = None
    if refer and wanted != 'request' and not asks_about_himself(text) and not sums.answer(text):
        reference = references.pick(text, turns)
        if reference:
            hint += REFERENCE_HINT.format(**reference)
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
                      'retained_turns': len(pairs) - start, 'memory_ids': ids,
                      **({'reference': reference['id']} if reference else {})}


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
        if calls and allowed and context.get('reference') and not cancel.is_set():
            # A film title in the note can look like something to play. Trust the call only if he still wants it without the note.
            messages, context = build(runtime, text, turns, memories, tools=tools, refer=False)
            continue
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
