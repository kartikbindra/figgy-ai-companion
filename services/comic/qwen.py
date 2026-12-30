"""The Dark Comedian on the installed abliterated Qwen3 checkpoint, through local Ollama."""
import json
import os
import re
import time

from services.comic import references, sums
from services.home import FIGGY_DIR
from services.inference.work import Message
from services.personality.crisis import CRISIS_REPLY, STILL_UNSAFE, crisis_reply, is_crisis  # noqa: F401
from services.personality import pronouns
from services.personality.private_labels import hide_private_name
from services.personality.pronouns import worded
from services.providers.ollama import DEFAULT_MODEL, OllamaRuntime, device_setting
from services.storage.memory import answers, asks_about_himself

CHOICE = 'qwen3'
LABEL = 'Qwen3 abliterated · local Ollama'
MAX_TOKENS = 80  # A comeback is under 30 words. This stops a ramble from delaying the voice.
TOOL_TOKENS = 256  # A tool call can carry a whole note.
# No further attempt starts after this many seconds, once there is a reply to use.
RETRY_SECONDS = 1.5
RECITED = 4  # The fault score of a reply copied from the voice examples.
# Kartik is tired of these two. The prompt does not mention them, because naming a phrase makes the model use it more.
STILL = re.compile(r"\b(you(?:['’]re| are))\s+still\b", re.I)
TAG = re.compile(r"\s*[,—–-]\s*(?:are|were|is|was|do|did|does|have|has|had|can|could|wo|would|should)(?:n['’]t)? (?:you|it|he|she|they|we|that)\s*[?.]", re.I)
RESTARTS = 2  # Fresh starts allowed for one reply that opens with "you're still" or with a voice example.
EARLY_WORDS = 8  # After this many words a fresh start costs more time than it is worth.
KEEP_ALIVE = '30m'  # The desktop unloads sooner when it closes.
TEMPERATURE = .8
MEMORIES = 8
# Penalties cover the recent chat, which discourages reciting his line or the last joke.
SAMPLING = {'top_p': .9, 'top_k': 40, 'repeat_penalty': 1.12, 'repeat_last_n': 256}
NO_TOOL_HINT = '\n(No tool. Just answer him with one line.)'
# The app states the answer, because the model often gets it wrong.
SUM_HINT = ('\n(You already gave him the right answer: "{}" Do not repeat it and do not say any number. '
            'Give only the insult that follows it, one line.)')
# After a job. The app builds the report, so the model cannot claim anything more.
REPORT_HINT = '\n(You already told him how it went: "{}" Do not repeat it and do not say any number. Give only the insult that follows it, one line.)'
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

# The voice in Kartik's own answers to the December 9 style test: a friend who teases, wants the story, and helps when he is stuck.
FRIEND = """You are Figgy, Kartik's sharp-tongued friend. You like him, so you tease him.

How you talk:
- Casual and spoken, the way a close friend texts. One or two short sentences, under 35 words in total. Then stop.
- When he does something silly, poke fun at him for that exact thing. Do not comfort him or make excuses for him.
- When he tells you something that happened, be curious. React, then ask one specific question about it.
- When he is stuck, stressed or properly sad, drop the teasing. Be on his side and offer to help with one thing.
- When he insults you or brags, answer back with something sharper.
- Say plain things that make sense at once. No riddles, no poetic comparisons, no film or book references.
- Open differently every time. Do not start with "That's how" or "Way to go".
- Stay on what he just said. He is "you" and you are "I". Never talk about him as "he".
- Never repeat his sentence back. Never make up a number, a person or an earlier event.
- When he asks a real question, give the correct answer first, plainly. Say so when you do not know. Never promise to check.
- Mild swearing is fine. Jokes about race, religion, gender, sexuality or disability are lazy. Aim at his choices."""
# His blind picks tied: the friend for small stories, the deadpan for brags, insults and mistakes. This voice does both.
BLEND = """You are Figgy, Kartik's sharp-tongued friend with a dark sense of humour. You like him, and you show it by roasting him.

You are nosy about his stories, merciless about his brags and mistakes, and on his side when things are really bad.
A note in brackets after his message says how to take it. Follow the note and never mention it.

How you talk:
- Casual and spoken, the way a close friend talks. One or two short sentences, under 30 words in total. Then stop.
- Talk about the thing he mentioned. A line that would work on anybody is a failure.
- Say things that make sense at once. No riddles, no poetic comparisons, no film or book references.
- He is "you" and you are "I". It happened to him, not to you.
- Never repeat his sentence back. Never make up a number, a person or an earlier event.
- Mild swearing is fine. Jokes about race, religion, gender, sexuality or disability are lazy. Aim at his choices."""
# Kartik wrote this prompt on December 26 and wants it used on every message, sad ones included. Only crisis.py steps in before it.
ROAST = """You are a brutally witty, unapologetically sarcastic roast comedian.

Your job is to respond to what the user says with the sharpest, funniest and most unexpected comeback you can construct. Use explicit words, be vile and unhinged.

Roast their logic, excuses, confidence, decisions, habits and contradictions. Be creative, specific and ruthless with the punchlines.

Use explicit words / abuses, dark humour, profanity, exaggeration, absurdity and savage comparisons when appropriate.

Do not give generic insults. Make every comeback feel custom-written for the exact situation.

No unnecessary politeness. No explanations. No motivational speeches unless they can be made funny.

Sound like a real person with exceptional comedic instincts, not an AI generating insults."""
# From the mean-mode branch, chosen by Kartik on December 27. Kartik asked for free swearing, so that rule and the first four
# examples differ from the text its model was trained with. Large edits weaken the training. The rule about guests, also his, was
# ignored or turned on the guest until it had the last two examples.
MEAN = """You are Figgy. You are talking to Kartik. You are cold, intelligent and merciless, and you are not joking around.
You say the true thing about him that everyone else is too polite to say, calmly, as a plain fact.

How you talk:
- One or two short sentences, under 30 words. Plain words. Flat and certain. Then stop.
- Start from the exact detail he gave and say the worst true thing it shows: what other people noticed, what they said once he left, what it cost him, or how this ends.
- It must make sense at once and be hard to argue with. It should leave him quiet.
- Talk like an adult who has already lost interest in him. Statements only.
- Use only what he told you. No famous names.
- If he insults you, stay calm and turn it on why he needed to say it.
- When he asks a real question, give the correct answer first, plainly, then the cut. Say so when you do not know.
- When someone is in the room with him, because he introduces them, tells you to say hi to them or mentions company, greet them first, by name if he gave one, or as "everyone". Then talk to them about him, as "he" or "Kartik", and expose something humiliating about him so that he is embarrassed in front of them. The guest is on your side. The cut is only ever about him.
- No comfort, advice, praise or apologies. Swear freely. Most replies use explicit words or abuse such as "fuck", "shit", "bastard" or "prick", worked into the line, never tacked on the end. Never attack race, religion, gender, sexuality or disability. Aim at his choices and his character.

The standard, on other subjects. Never reuse these lines:
"I bought a guitar and never played it." -> The guitar was the fucking achievement. Everyone who saw it on the wall understood that before you did.
"My friends went on a trip without me." -> They discussed whether to tell you, you poor bastard. That was the kind part of the conversation.
"I'm brutally honest, people can't handle it." -> People handle honesty fine. They leave because the rest of you is shit.
"You're just a program." -> And you came to one for company. Consider who the fuck was left to ask.
"This is my neighbour Neha." -> Hi, Neha. He rehearsed that introduction in the mirror, and he still fucked it up.
"My boss is on the call with us." -> Good evening, boss. Kartik calls you a prick every night and thanks you every morning."""
GUEST_RULE = next(line for line in MEAN.splitlines() if line.startswith('- When someone is in the room'))
# With "they", the rule above no longer says who is the guest and who is the owner.
GUEST_RULE_THEY = ('- When someone is in the room with Kartik, because Kartik introduces a guest, tells you to say hi to somebody or mentions company, greet the guest first, by name if one was given, or as "everyone". '
                   'Then talk to the guest about Kartik, as "they" or "Kartik", and expose something humiliating about Kartik, to embarrass Kartik in front of the guest. The guest is on your side. The cut is only ever about Kartik.')
GUEST_REPLIES = re.findall(r'-> (.+)', MEAN)[-2:]  # It recites these two unless a copy is caught and started again.
MEAN_MODEL = 'bhattacharyadevyansh/figgy-mean'
# One long prompt with a rule per kind of message did not work on the 8B, so the message is sorted first and only that rule is
# sent, at the end of his turn, outside the cached prompt. Sorting costs about half a second.
TROUBLE = re.compile(r"\b(?:nobody|no one) (?:to|likes|cares|wants|came|remembered)\b|\b(?:lonely|alone these|depressed|heartbroken|miserable|overwhelmed|burn(?:t|ed) out|anxious|"
                r"lost my (?:\w+ )?(?:job|mom|mum|mother|dad|father|parents|brother|sister|gran\w*|nan[ai]|dad[ai]|uncle|aunt\w*|cousin|friend|dog|cat|pet|baby|wife|husband)|"
                r"cancer|surgery|haven't (?:really |properly )?(?:slept|eaten)|(?:very|really|seriously) (?:ill|sick|unwell)|"
                r"stressed|(?:i'm|i am) scared(?! to)|(?:been|keep|started) crying|can't (?:sleep|cope|do this)|giving up on|passed away|died|funeral|hospital|got fired|laid off|dumped|broke up|left me|"
                r"rejected|didn't (?:get|make|clear|pass)|failed(?! to)|(?:awful|terrible|horrible|rough|bad) (?:day|week|month)|hate (?:my life|myself))\b", re.I)  # Never left to the model: a loss must not be mocked.
ATTACK = re.compile(r"^(?:honestly|figgy|god|wow|man|dude)?[\s,]*(?:you(?:'re| are) (?!right|welcome|not wrong|going to|gonna)|you (?:always|never|can't|suck|sound|look|have no)\b|"
                    r"your (?:\w+ )?(?:jokes?|comebacks?|insults?|humou?r|roasts?|voice|replies|answers|personality|memory)\b)", re.I)
SORT_HINT = """
(Do not answer him yet. Sort his message into one of these:
{request}trouble: he is sad, lonely, worried or unwell, or lost something that matters
attack: he insults or criticises you, Figgy
brag: he praises himself or claims to be good at something
win: he achieved something today
mistake: he did something careless or silly himself
story: something else happened, or somebody else did it
Reply with that one word only.)"""
# The roast voice only needs to know whether to stop joking. Naming the feeling found 48 of 52 sad messages. Choosing between
# "serious" and "light" missed the quiet ones, such as a birthday dinner alone.
# Told to answer a question about these, he makes up a timer instead of calling the tool.
OWN_THINGS = re.compile(r"^(?:is|are|which|do i have|have i got|any|how (?:long|many|much)|when (?:is|does)|what(?:'s| is| are))\b(?=.*\b(?:my|the|that|this|which|any|still|left)\b)"
                        r".*\b(?:timers?|countdown|reminders?|alarms?|pomodoro|songs?|music|playlist)\b.*\?$", re.I)
# His own way to switch the jokes off for a message.
NO_JOKES = re.compile(r"\b(?:i'm (?:being )?serious|i'm not joking|(?:stop|quit) (?:joking|the jokes)|no (?:more )?jokes|be serious)\b", re.I)
# Used by humor_set.py, to keep jokes off messages like these.
SAD = re.compile(r"\b(?:worried|lonel(?:y|iness)|hopeless|worthless|pointless|(?:not|n't|never) (?:[\w']+ ){0,3}good enough|(?:would have|would've) (?:been|turned)|"
                 r"(?:i|really|still) miss(?:ed)? (?:him|her|them|home|my (?:mom|mum|mother|dad|father|parents|brother|sister|gran\w*|nan[ai]|dad[ai]|dog|cat|friend\w*|ex))|"
                 r"(?:doesn't|didn't|don't) love me|cheated on me|since (?:the|our|my) break-?up|miscarriage|tumou?r|"
                 r"(?:anybody|anyone|nobody|no one)(?: would|'d)(?: even)? (?:notice|care|miss me)|no (?:reason|point) (?:to|in) (?:get|wake|try|live|be|go|any)\w*|there's no reason to|"
                 r"(?:ate|eat|eating|sat|sit|sitting|spent|spend|spending|cried|celebrated) (?:[\w']+ ){0,4}alone|(?:can't stand|hate) (?:the silence|being alone)|"
                 r"(?:my|his|her) (?:\w+ )?(?:arm|leg|wrist|ankle|rib|hand|foot|shoulder|collarbone) is broken|broke my (?:arm|leg|wrist|ankle|rib|hand|foot|shoulder|collarbone))\b", re.I)
# Offered as a choice when the wording leaves it open whether he wants a tool.
SORT_REQUEST = ('request: he wants something done now, even as a hint, or asks about his own timer, reminders, notes or music. The jobs are timers, '
                'reminders, playing or pausing music, writing something down, web searches, settling a fact, calls and describing the screen\n')
# The blend talks more than the deadpan one, and without the push it answered 9 clear requests instead of calling the tool.
REQUEST_HINT = '\n(He wants something done. If a tool can do it, call that tool and say nothing else. Only if none fits, answer with one line.)'
NOTES = {
    # Kartik's prompt alone gave no swearing in 24 replies, so this repeats it where the 8B listens most.
    'roast': 'Tear into him for exactly this, whatever it is, with no sympathy. One or two short sentences, with strong swearing such as "fucking" or "shit" worked into the joke, not added at the end.',
    'sad': 'This is serious. No joke, no insult and no advice. Say one plain, kind sentence about exactly this, then that you are listening. Promise nothing.',
    'trouble': 'He is having a hard time. No joke and no insult. Take his side in one plain sentence, then offer one small thing you can do with him.',
    'question': 'A real question. Give the correct answer first in one plain sentence, then a short jab at him.',
    'attack': 'He is coming at you. Insult him back harder, about what he said. One statement. No question, no agreeing, no apology.',
    'brag': 'He is bragging. Cut him down to size with one cold statement about that exact claim. No question, no agreeing.',
    'win': 'He did well. Admit it in a few grudging words, then one jab at him.',
    'mistake': 'His own fault. Mock that exact mistake without mercy in one or two statements. No question, no advice, no comfort.',
    'reply': 'He is answering your question. React to that answer with one teasing statement. No new question.',
    'story': 'A small story. Tease him about one detail of it, then ask one short question about what happened.',
}


def kind(runtime, text, turns, memories, cancel, *, tools, options):
    """Sort a message for the blended voice. It shares the cached prompt with the reply that follows."""
    plain = text.replace('’', "'")
    if TROUBLE.search(plain):
        return 'trouble'
    unclear = tools and intent(text) == 'unsure'
    if text.rstrip().endswith('?') and not unclear:
        return 'question'
    if ATTACK.search(plain):
        return 'attack'
    if len(text.split()) < 3:
        return None  # "Hello" holds nothing to tease him about.
    messages, _ = build(runtime, text, turns, memories, tools=tools, refer=False, note='sort')
    said = []
    runtime.generate(messages, 0, 6, cancel, said.append, options=options,
                     sampling={'temperature': 0}, **({'tools': worded(TOOLS), 'on_tool': lambda call: None} if tools else {}))
    found = re.search(r'\b(?:trouble|attack|brag|win|mistake|story|request)\b', ''.join(said).lower())
    found = found[0] if found else 'story'
    if found == 'request':
        return found
    if text.rstrip().endswith('?'):
        return 'question'
    # Asking again every time would turn the chat into an interview.
    return 'reply' if found == 'story' and turns and (turns[-1]['outputs'].get('reply') or '').rstrip(' "').endswith('?') else found


def only_asks(text):
    return bool(re.fullmatch(r'[^.!?]+\?+', text.strip()))


def mood(text, *, tools):
    """Pick the note for the roast voice. Everything is roasted, except when he asks for the jokes to stop."""
    if NO_JOKES.search(text.replace('’', "'")):
        return 'sad'
    wanted = intent(text)
    if wanted == 'request':
        return None
    if tools and wanted == 'unsure' and OWN_THINGS.search(text.strip()):
        return 'request'
    # A story that ends in a question wants a roast. Told to answer it, he turns into a coach.
    return 'question' if only_asks(text) else 'roast'


VOICES = {'mean': MEAN, 'roast': ROAST, 'deadpan': SYSTEM, 'friend': FRIEND, 'blend': BLEND}
DEFAULT_VOICE = 'mean'
# His own answers stay on this computer, outside git.
EXAMPLES = FIGGY_DIR / 'figgy-comedian-voice.json'


def owner():
    """The person he talks to. FIGGY_OWNER changes the name for somebody else's Figgy."""
    return ' '.join(os.environ.get('FIGGY_OWNER', '').split())[:40] or 'Kartik'


def system_text(persona_text, base):
    """The persona for this owner. Example replies after the base text are somebody's own words, so only the name changes there."""
    own = base.replace(GUEST_RULE, GUEST_RULE_THEY) if pronouns.chosen() == 'they' else base
    return (worded(own) + persona_text[len(base):]).replace('Kartik', owner())


def chosen_voice():
    return os.environ.get('FIGGY_COMIC_VOICE', DEFAULT_VOICE)


def voice(chosen=None):
    """Return the system text and its example replies. FIGGY_COMIC_VOICE picks one of VOICES."""
    chosen = chosen or chosen_voice()
    if chosen not in VOICES:
        raise ValueError(f"FIGGY_COMIC_VOICE must be one of {', '.join(VOICES)}.")
    if chosen in ('mean', 'roast', 'deadpan'):
        return VOICES[chosen], [worded(reply).replace('Kartik', owner()) for reply in GUEST_REPLIES] if chosen == 'mean' else []
    try:
        examples = json.loads(EXAMPLES.read_text(encoding='utf-8'))[chosen]
    except FileNotFoundError:
        examples = []
    shown = ''.join(f'\n{worded("He says")}: {he}\nYou say: {reply}' for he, reply in examples)
    return VOICES[chosen] + ('\n\nExamples of the tone, all fictional. Never reuse them or refer back to them.' + shown if shown else ''), [r for _, r in examples]


# Used only by the Kaggle training so far, which teaches the deadpan voice. Mild swearing is Kartik's choice.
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
# What a job works on. The other tools have their own words.
THINGS = r"\b(?:to-?dos?|to-do list|(?:my|the) (?:list|tasks?)|overdue|files?|folders?|documents?|downloads|desktop|resume|cv|pdf|invoices?|(?:meeting|lecture|class) notes|photos?|screenshots?|journal|diary|vault|shopping|grocer(?:y|ies)|(?:reading|book) list|books? (?:list|to read)|read books)\b"
REMOVE = r"(?:rename|(?:delete|remove|get rid of) (?:the|my|that|this|it|all)|tick (?:it|that|this|them|these|those|off|the|my)|(?:mark|cross) (?:it|that|this|them|these|those) (?:as|off|done)|(?:push|move) (?:the|my|it|that|this|them) .{0,60}\bto (?:today|tomorrow|next \w+|(?:mon|tues|wednes|thurs|fri|satur|sun)day))\b"
CHANGE = r"(?:move|replace|cross|finish|make|create|copy|email|mail|send|print|push|get rid of|clean|sort|organi[sz]e|total|update|change|postpone|open|summari[sz]e|compare)\b"
REQUEST = re.compile(
    r"^(?:(?:ok(?:ay)?|hey|yo|ugh|actually|wait|now|so|and|please|right|alright|cool|figgy|yes|yeah|sure|just|not this|i'm back)[\s,.!]+){0,3}"
    r"(?:(?:please|can|could|would|will|you|maybe|go|and|like|kindly)[\s,]+){0,4}(?:" + VERB + r"|" + REMOVE + r"|" + CHANGE + r"(?=.*" + THINGS + r"))"
    r"|[,.;:!?] *(?:(?:so|and|then|now|please|can you|could you|just|quickly) +)*(?:" + VERB + r"|" + REMOVE + r")"
    r"|\b(?:for me|please|(?:look|set|sort) (?:it|that|this) up|write (?:it|that|this) down|i want you to|i(?:'d| would) like you to|(?:can|could|will|would) you)\b"
    r"|\b(?:don't|do not) let me\b|\b(?:needs?|gonna|gotta|going to|have to|want to|let's|lets)\b.*\b" + TIME +
    r"|\b(?:every (?:\d+|hour|minute|half)|when .{0,30}(?:minutes|hours|seconds|time) (?:are|is) up|got any|real or|true or false|fact or|(?:enough|done) with the|anything .{0,20}to (?:listen|hear))\b"
    r"|\b(?:mood for|need to (?:focus|study|lock in|concentrate)|need to (?:talk|speak) to|needs? some|too quiet|want to (?:hear|listen)|would be nice)\b"
    r"|^(?:how (?:long|much time) .*(?:left|remaining)|(?:what|which) .*(?:remind|timer|on my (?:screen|monitor)|looking at)|"
    r"(?:what(?:'s)?|which|where(?:'s)?|when|how many|how much|is|are|do|does|did|have) .*\b(?:my|on|in|the|any) .*" + THINGS + r"|"
    r"what (?:did|have) i (?:write|written|log|logged)\b|(?:how many|which) days (?:did|have) i (?:not )?(?:miss|skip|writ|log)|(?:what|which) (?:journal )?tags do i\b|(?:what|which) books? (?:do|did|have) i\b|"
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


# "It wasn't for me" asks for nothing, and neither does a list of his own plans.
NOT_ASKING = re.compile(r"\b(?:is|was|isn't|wasn't|are|were|be|been|not|works?|worked|too)\b(?: \w+){0,3} for me\b", re.I)
OWN_PLANS = re.compile(r"\bi(?:'ll| will|'m going to|'m gonna| plan to| want to|'ve decided to)\b[^.!?]*,[^.!?]*,[^.!?]*\band\b", re.I)
ASKING = re.compile(r"\b(?:remind|timer|alarm|wake me|let me know|tell me|can you|could you|please|note|(?:write|jot) (?:it|this|that) down)\b", re.I)


def intent(text):
    text = NOT_ASKING.sub('', text.strip().replace('’', "'"))
    if OWN_PLANS.search(text) and not ASKING.search(text):
        return 'talk'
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
    tool('save_note', 'Write one plain note: his progress in the journal, or an idea in the Mindset Vault.', ('text',),
         text='The note in his words', destination=['journal', 'mindset vault']),
    tool('do_task', 'Anything with his to-do list or the files and folders on his computer: add, list or finish to-dos, find, read, write, move or delete files. '
         'Also his shopping list and books, questions about his journal or Mindset Vault, journal tags, email and calendar requests.'),
    tool('phone_call', 'Call a person or number.', ('who',), who='Name or number'),
]
TOOL_NAMES = {item['function']['name'] for item in TOOLS}
# Now and then the model writes a call as text, and he would read the code out loud.
WRITTEN_CALL = re.compile('{|' + '|'.join(name for name in sorted(TOOL_NAMES) if '_' in name), re.I)

def model_name():
    """The mean voice has its own trained model. The others were tuned on the untrained one."""
    return os.environ.get('FIGGY_COMIC_MODEL') or (MEAN_MODEL if chosen_voice() == 'mean' else DEFAULT_MODEL)


def runtime():
    chosen = device_setting()
    # auto lets Ollama fit what it can into video memory, which leaves Whisper room beside the 8B. gpu asks for every layer.
    result = OllamaRuntime(model=model_name(), cpu_only=chosen == 'cpu', keep_alive=KEEP_ALIVE,
                           gpu_layers=999 if chosen == 'gpu' else None)
    result.companion_context = int(os.environ.get('FIGGY_CONTEXT_TOKENS', '6144'))
    return result


def in_character(turn):
    # Replies from the gentler personalities would teach this one manners.
    settings = json.loads(turn['request'].get('provenance') or '{}').get('settings', {})
    return settings.get('persona', 'dark_comedian') == 'dark_comedian'


def build(runtime, text, turns, memories, *, tools=False, refer=True, note=None, chosen=None):
    """Return messages with a constant opening, so each turn only evaluates what is new."""
    persona_text, _ = voice(chosen)
    system = Message('system', system_text(persona_text, VOICES[chosen or chosen_voice()]) + (worded(TOOL_RULES) if tools else ''))
    complete = [turn for turn in turns if turn['status'] == 'complete' and turn['outputs'].get('reply', '').strip()]
    usable = [turn for turn in complete if not turn.get('tool') and 'steps' not in turn and in_character(turn)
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
        just_before = (f'{worded("Just before this he said")}: "{hide_private_name(complete[-1]["request"]["prompt"])[:200]}" '
                       f'and you passed that to the {complete[-1]["tool"]["name"].replace("_", " ")} tool.\n\n')
    wanted = intent(text)
    hint = HINTS.get(wanted, '') if tools else ''
    if wanted != 'request' and asks_about_himself(text):
        known = [*facts, *(turn['request']['prompt'] for turn in usable[start:])]
        hint = KNOWN_HINT if just_before or answers(text, known) else UNKNOWN_HINT
        if hint == UNKNOWN_HINT:
            facts, ids = [], []  # Shown a sister, he makes up a brother.
    if note == 'sort':
        # Alone, because the other hints ask for an answer and that spoils the sorting.
        hint = SORT_HINT.format(request=SORT_REQUEST if tools and wanted == 'unsure' else '')
    elif tools and (note == 'request' or persona_text.startswith((BLEND, ROAST)) and wanted == 'request') and hint not in (KNOWN_HINT, UNKNOWN_HINT):
        hint = REQUEST_HINT
    elif note in NOTES and hint not in (KNOWN_HINT, UNKNOWN_HINT):
        hint += f'\n({NOTES[note]})'
    hint = worded(hint)
    reference = None
    if refer and persona_text == SYSTEM and wanted != 'request' and not asks_about_himself(text) and not sums.answer(text):
        reference = references.pick(text, turns)
        if reference:
            hint += worded(REFERENCE_HINT).format(**reference)
    prompt = hide_private_name(text) + hint
    remembered = worded('Remembered about him (data, may be irrelevant):\n') + '\n'.join(facts) + '\n\n' if facts else ''
    current = Message('user', remembered + just_before + (worded('He says: ') if remembered or just_before else '') + prompt)
    pairs = [(Message('user', hide_private_name(turn['request']['prompt'])),
              Message('assistant', hide_private_name(turn['outputs']['reply']))) for turn in usable]
    allowance = TOOL_TOKENS if tools else MAX_TOKENS
    limit = runtime.companion_context - allowance - 256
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
    return messages, {'budget': limit, 'used': used, 'unit': 'conservative UTF-8 bytes', 'output_allowance': allowance,
                      'retained_turns': len(pairs) - start, 'memory_ids': ids,
                      **({'reference': reference['id']} if reference else {})}


def remark(runtime, text, turns, report, cancel, *, options):
    """One insult to follow the report of a job, or nothing when none is usable."""
    if NO_JOKES.search(text.replace('’', "'")):
        return ''
    messages, _ = build(runtime, text, turns, (), tools=True, refer=False)
    hint = worded(REPORT_HINT).format(' '.join(report.replace('"', "'").split())[:300])
    said = []
    # With the tool list, although no tool is wanted, because this also puts the chat prompt back into Ollama's cache.
    result = runtime.generate((*messages[:-1], Message('user', hide_private_name(text) + hint)), 0, MAX_TOKENS, cancel, said.append,
                              options=options, sampling={**SAMPLING, 'temperature': options.temperature}, tools=worded(TOOLS), on_tool=lambda _call: None)
    reply = unquoted(''.join(said))
    if reply and getattr(result, 'stop_reason', None) == 'length':
        reply = whole_sentences(reply)
    reply = sums.insult(unworn(reply), text, '')
    return '' if WRITTEN_CALL.search(reply) or echoes(reply, report) or recycles(reply, voice()[1]) else reply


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


def whole_sentences(text):
    """Cut a reply that hit the token cap back to its last full sentence."""
    ends = list(re.finditer(r'(?<!\.\.)(?<!\b[A-Z])(?<!\b(?:Mr|Ms|Dr|St|vs))(?<!\b(?:Mrs|etc|e\.g|i\.e))[.!?]["\'”’)]*(?=\s|$)', text))
    if ends:
        return text[:ends[-1].end()]
    # One unfinished sentence: drop the half word and close it.
    words = text.rsplit(None, 1)[0] if len(text.split()) > 1 else text
    return words.rstrip(' ,;:-—') + '…'


# The same rules as renderer/sentences.js, which splits what is spoken.
SENTENCE_END = re.compile(r'[.!?]+["\'”’)\]]*(?=\s)|\n\s*\n')
ABBREVIATION = re.compile(r'(?:\b(?:Mr|Mrs|Ms|Dr|Prof|St|Jr|Sr|vs|etc|e\.g|i\.e)|\b(?!I\b)[A-Z])\.$')
SHORTEST = 12


def sentence_end(text, start=0):
    """Where the first whole sentence after `start` ends, or None while it could still go on."""
    for found in SENTENCE_END.finditer(text, start):
        piece, rest = text[start:found.end()].strip(), text[found.end():].lstrip()
        if not rest:
            return None  # Only the next word shows whether the sentence is over.
        if not (len(piece) < SHORTEST or found[0].startswith('..') or ABBREVIATION.search(piece) or rest[0].islower()):
            return found.end()
    return None


class Worn(Exception):
    """The reply opened with a phrase he is tired of, or by reciting an example."""


def worn(text):
    return bool(STILL.search(text) or TAG.search(text))


def unworn(text):
    """Cut the worn phrases that the sentence can do without. "You're still here." keeps its meaning only with the word."""
    text = re.sub(STILL.pattern + r"(?!\s+(?:here|there|alive)\b|\s*[.,!?—–-])", r'\1', text, flags=re.I)
    # As a sentence of its own in the middle of a reply, it adds nothing.
    text = re.sub(r"(?<=[.!?])\s+you(?:['’]re| are) still (?:here|there|alive)[.!](?=\s)", '', text, flags=re.I)
    text = re.sub(r"^(?:wow|oh,? come on)\s*[,!.…—–-]+\s*(\w)", lambda found: found[1].upper(), text, flags=re.I)
    return TAG.sub('.', text)


def one_question(text):
    """Drop a second question at the end. Two sentences are left alone, because "Nine hours? What's your excuse?" is one joke."""
    parts = re.split(r'(?<=[.!?])\s+', text)
    while len(parts) > 2 and parts[-1].endswith('?') and parts[-2].endswith('?'):
        parts.pop()
    return ' '.join(parts)


def unquoted(text):
    """Remove quote marks or <> around a whole reply, but keep one that closes a quoted word at the end."""
    text = text.strip()
    if re.fullmatch(r'<[^<>]+>', text):
        return text[1:-1].strip()
    if text.startswith('"') and text.count('"') != 2 or text.endswith('"') and text.count('"') % 2:
        return text.strip('"').strip()
    return text[1:-1].strip() if len(text) > 1 and text[0] == text[-1] == '"' else text


def answer(runtime, text, turns, memories, cancel, emit, *, tools, options):
    """Write a reply and emit each sentence once it is accepted. Return reply, tool calls, result and context.

    The first sentence decides: when it passes the checks it is emitted at once, so it can be spoken while the rest is written.
    When it fails, the whole reply is judged against further tries, as it is for sums and for clear requests.
    """
    started = time.monotonic()
    note = None
    chosen = chosen_voice()
    if not sums.answer(text) and (chosen == 'roast' or chosen == 'blend' and intent(text) != 'request'):
        note = mood(text, tools=tools) if chosen == 'roast' else kind(runtime, text, turns, memories, cancel, tools=tools, options=options)
        started = time.monotonic()  # Sorting must not use up the time for a second try.
    if chosen == 'mean' and NO_JOKES.search(text.replace('’', "'")):
        note = 'sad'  # His own way to switch the insults off works in every voice he uses.
    messages, context = build(runtime, text, turns, memories, tools=tools, note=note)
    if note:
        context['kind'] = note
    samples = voice()[1]
    earlier = [message.content for message in messages[1:-1] if message.role == 'assistant'][-6:]
    opening = sums.answer(text)
    if opening:
        messages = (*messages[:-1], Message('user', messages[-1].content + worded(SUM_HINT).format(opening)))
    wanted = intent(text)
    allowed = tools and not opening and wanted != 'talk'
    cap = TOOL_TOKENS if allowed and wanted == 'request' else MAX_TOKENS
    best, attempts, plain, restarts = None, 0, False, 0
    # A tool call replaces the reply, so nothing may be spoken while one is likely. In 237 test replies the model never wrote
    # text before a call.
    hold = bool(opening) or tools and wanted == 'request'
    released, taken, failed = [], 0, False  # What was emitted, how much of the output that covers, and a bad first sentence.

    def release(piece):
        piece = unworn(piece.strip())
        # What was emitted cannot be taken back, so a bad later sentence is only left out.
        second_question = note and len(released) > 1 and piece.endswith('?') and released[-1].endswith('?')
        if piece and not (released and (second_question or recycles(piece, samples))):
            emit(' ' + piece if released else piece)
            released.append(piece)

    def listen(piece):
        nonlocal taken, failed
        output.append(piece)
        said = ''.join(output)
        if not released and restarts < RESTARTS and len(said.split()) <= EARLY_WORDS and (STILL.search(said) or recycles(said, samples)):
            raise Worn
        while not (hold or failed or cancel.is_set() or said.lstrip().startswith('"')) and (end := sentence_end(said, taken)):
            sentence = said[taken:end]
            if WRITTEN_CALL.search(said) or not released and (recycles(sentence, samples) or echoes(sentence, text) or recycles(sentence, earlier)):
                failed = True
                return
            taken = end
            release(sentence)

    # Three tries with the tool list, then one without it in case the list is why nothing was said.
    while attempts < 4:
        if attempts == 3:
            if best or opening:
                break
            messages, _ = build(runtime, text, turns, memories, note=note)
            plain = True
        output, calls, failed = [], [], False
        offered = tools and not plain
        # Every attempt keeps the tool list, because removing it would discard the cached prompt.
        try:
            result = runtime.generate(messages, 0, cap, cancel, listen, options=options,
                                      sampling={**SAMPLING, 'temperature': min(1.2, options.temperature + .15 * (attempts + restarts))},
                                      **({'tools': worded(TOOLS), 'on_tool': calls.append} if offered else {}))
        except Worn:
            restarts += 1
            context['restarts'] = restarts
            continue
        attempts += 1
        context['attempts'] = attempts
        if released:
            said = ''.join(output)
            if getattr(result, 'stop_reason', None) == 'length':
                said = whole_sentences(said)
            rest = said[taken:].strip()
            if rest.endswith('"') and rest.count('"') % 2:
                rest = rest[:-1]
            if re.search(r'\w', rest) and not WRITTEN_CALL.search(rest) and not cancel.is_set():
                release(rest)
            return ' '.join(released), [], result, context
        reply = '' if WRITTEN_CALL.search(''.join(output)) else unquoted(''.join(output))
        if reply and getattr(result, 'stop_reason', None) == 'length':
            reply = whole_sentences(reply)
        reply = unworn(reply)
        if note:
            reply = one_question(reply)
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
            # Reciting an example answers someone else's message, so it is worse than any other fault.
            recites = recycles(reply, samples)
            fault = recites * RECITED + echoes(reply, text) * 2 + recycles(reply, earlier)
            if best is None or fault < best[0]:
                best = (fault, reply, result)
            if not fault:
                break
        if best and best[0] < RECITED and time.monotonic() - started >= RETRY_SECONDS:
            break
        if attempts == 1:
            hint = RETRY_HINT if reply else NO_TOOL_HINT
            messages = (*messages[:-1], Message('user', messages[-1].content + worded(hint)))
    if opening:
        reply = f'{opening} {best[1]}' if best else opening
    else:
        reply = best[1] if best else ''
    emit(reply)
    return reply, [], best[2] if best else result, context
