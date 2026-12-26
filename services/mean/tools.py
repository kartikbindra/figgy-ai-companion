"""The tools Figgy can ask the app to run, and the check for whether he wants one at all."""
import re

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
