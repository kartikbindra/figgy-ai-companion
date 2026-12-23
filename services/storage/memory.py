"""Source-grounded memory extraction and local search hints. No model inference."""
import hashlib
import re

from services.personality.crisis import CRISIS_REPLY, STILL_UNSAFE, is_crisis

STOP_WORDS = set("""the and you your this that with for from have has had what how why when where about just can could would should please tell
    give something know remember recall said chat conversation really even user replied figgy his him her she they them their there here our its it's
    was were are been being did does doing done don didn isn wasn doesn won cant who which will all any some more most much many very still again also too
    than then now not but out into over only because get got getting going gonna went gone make made take took want need feel think thought thing things
    good bad new old one two first last next day days today tonight yesterday tomorrow week month year time times lot bit way back put let see look
    like okay yeah actually maybe sure name called named""".split())

# A statement about himself starts a sentence or a clause. "He says I live in a bubble" does not.
CLAUSE = (r"(?:^|[.!?;,]\s*|\b(?:and|but|because|that)\s+)(?:(?:actually|well|btw|by the way|fyi|also|yeah|yes|so|now|honestly|hey|figgy|ok|okay)[\s,]+)*")
NOT_REAL = re.compile(r"\b(?:story|stories|fiction\w*|pretend|imagine|role-?play|character|poem|script|lyrics|novel|suppose|if i|i wish|"
                      r"sa(?:id|ys|ying)|told|asked|thinks?|joking|kidding)\b", re.I)
VAGUE = (r"(?!(?:you|your|it|its|it's|that|this|these|those|them|they|him|her|he|she|when|how|why|what|if|being|having|myself|everyone|everybody|everything|"
         r"nobody|nothing|people|today|life|my life|the way|the fact|the idea)\b)")
NOT_A_NAME = set("""later when back if after before at on in a an the crazy maybe tomorrow today tonight now again anything whatever asap once sometime
    soon please and or but because what mad stupid dumb lazy old names out over up only never not when it that this monday tuesday wednesday thursday
    friday saturday sunday""".split())
NOT_A_PLACE = (r"(?!(?:a|an|the|my|your|his|her|our|their|this|that|constant|fear|denial|hope|hell|peace|chaos|debt|misery|poverty|silence|darkness|pain|regret|"
               r"tears|hostel|pg|flat|dorm|here|there|one|two)\b)")
MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*"
JOB = (r"(?:student|engineer|developer|programmer|coder|teacher|professor|doctor|nurse|designer|writer|manager|lawyer|accountant|artist|musician|freelancer|"
       r"intern|analyst|consultant|founder|scientist|researcher|photographer|driver|chef|architect|editor|journalist|pilot|officer|electrician|mechanic)")
ONE_OF = r"mother|mom|mum|mummy|father|dad|papa|wife|husband|girlfriend|boyfriend|boss"
RELATION = (r"(?:best |older |younger |elder |little |big )?(?:" + ONE_OF + r"|dog|cat|pet|puppy|kitten|parrot|brother|sister|son|daughter|partner|friend|roommate|"
            r"flatmate|manager|teacher|professor|cousin|uncle|aunt|neighbou?r|landlord)")
# He is asking for something already stored. Keeping the question would only get in the way later.
LOOKUP = re.compile(r"(?:so |and |hey |figgy |ok |okay )*(?:what(?:'s| is| are| was| were| did| do| does| can't)|where|who|when|which|how old|how many|do you|did i|have i|am i|is my)\b"
                    r"(?! (?:should|can|could|do i do)\b)[^.!?]*\b(?:my|i|me)\b[^.!?]*\?*", re.I)


def compact(text, limit):
    text = ' '.join(text.split())
    return text if len(text) <= limit else text[:limit - 1].rsplit(' ', 1)[0] + '…'


def trim(value):
    """Cut a phrase where the next thought begins."""
    value = re.sub(r"\s+(?:(?:and|but|so)\s+(?:i|i'm|my|he|she|it|we|they|you)\b|because|since|which|but|so much|a lot|these days|right now|now|anymore|though|"
                   r"tbh|lol|bro|yaar)\b.*$", '', value.strip(), flags=re.I)
    return re.sub(r'\bmy\b', 'their', value, flags=re.I).strip(' \'"')


def facts(message):
    """Yield (key, content) for what he plainly says about himself."""
    message = message.replace('’', "'").strip()
    if NOT_REAL.search(message):
        return

    def find(pattern, flags=re.I):
        return re.finditer(CLAUSE + pattern, message, flags)

    def digest(value):
        return hashlib.sha256(value.casefold().encode()).hexdigest()[:16]

    for match in (*find(r"(?:my name is|my name's|mera naam)\s+([\w-]+)"), *re.finditer(r"(?:^|[.!?]\s+)(?:please |just |you can )?call me\s+([\w-]+)\s*(?=[.!,]|$)", message, re.I)):
        if match[1].casefold() not in NOT_A_NAME:
            yield 'user_name', 'Name: ' + match[1]
    for match in (*find(r"i(?: currently| now)? live in\s+" + NOT_A_PLACE + r"([^.!?,;\n]{2,60})"), *find(r"(?:main|mai|mein)\s+([\w ]{2,30}?)\s+(?:mein|me|mai)\s+reht[ai]\b"),
                  *find(r"(?i:i(?:'ve| have)?(?: just| recently)? moved to)\s+([A-Z][^.!?,;\n]{1,40})", 0)):
        place = re.sub(r'\s+(?:and|with|for|near|from|after|last|this)\b.*$', '', trim(match[1]), flags=re.I)
        if place and len(place.split()) <= 4:
            yield 'location', 'Lives in ' + place
    for match in find(r"(?i:i(?:'m| am) from)\s+([A-Z][\w-]+(?: [A-Z][\w-]+)*)", 0):
        yield 'hometown', 'Comes from ' + match[1]

    adverb = r"(?:(?:really|absolutely|just|also|still|kinda|fucking|truly)\s+)*"
    for verb, meaning in ((r"(?:i " + adverb + r"(?:like|love|enjoy|adore)|i(?:'m| am) (?:really )?into)", 'Enjoys '),
                          (r"i " + adverb + r"(?:hate|dislike|despise|can't stand|cannot stand|don't (?:really )?like|do not like)", 'Dislikes ')):
        for match in find(verb + r"\s+" + VAGUE + r"([^.!?,;\n]{2,70})"):
            taste = trim(match[1])
            if taste and not re.search(r'\b(?:answers?|responses?|questions?|replies|jokes?|advice)\b', taste, re.I):
                # One key for both, so changing his mind replaces the old taste.
                yield 'interest:' + digest(taste), meaning + taste
    for match in find(r"mujhe\s+([\w ]{2,40}?)\s+(?:bahut |bohot |bilkul )*(pasand|acch?[ai] lagt[ai])\s+(nahi)?"):
        yield 'interest:' + digest(match[1]), ('Dislikes ' if match[3] else 'Enjoys ') + match[1]
    for match in re.finditer(r"\bmy fav(?:ou?rite)?\s+([\w ]{3,30}?)\s+(?:is|are)\s+" + VAGUE + r"([^.!?,;\n]{2,60})", message, re.I):
        yield 'favourite:' + match[1].casefold(), f'Favourite {match[1].lower()}: {trim(match[2])}'

    am = r"i(?:'m| am)\s+"
    for match in find(am + r"(?:a |an )?(?:pure |strict )?(vegetarian|vegan|eggetarian|non-vegetarian)\b"):
        yield 'diet', 'Is ' + match[1].lower()
    for match in find(am + r"(?:really |very )?allergic to\s+([^.!?,;\n]{2,50})"):
        yield 'allergy:' + digest(trim(match[1])), 'Allergic to ' + trim(match[1])
    for match in find(r"i (?:don't|do not|never) eat\s+" + VAGUE + r"([^.!?,;\n]{3,40})"):
        yield 'food:' + digest(trim(match[1])), "Doesn't eat " + trim(match[1])
    for match in find(am + r"(diabetic|lactose intolerant|colou?r ?blind|left-handed|an introvert|an extrovert)\b"):
        yield 'trait:' + match[1].lower(), 'Is ' + match[1].lower()
    for match in find(am + r"(single|married|engaged|divorced)\s*(?=[.!,]|$)"):
        yield 'relationship_status', 'Is ' + match[1].lower()
    for match in find(r"(?:i(?:'m| am| just turned| turned)|i(?:'ve| have) turned)\s+(\d{1,2})\s*(?:years? old\b|(?=[.!,]|$))"):
        yield 'age', 'Aged ' + match[1]
    for match in find(r"(?:my birthday(?:'s| is)(?: on)?|i was born on)\s+([^.!?,;\n]{3,30})"):
        if re.search(r'\b' + MONTH + r'\b|\d', match[1], re.I):
            yield 'birthday', 'Birthday: ' + trim(match[1])

    for match in find(am + r"(an? (?:[\w-]+ ){0,3}?" + JOB + r")\b(?!')"):
        yield 'job', 'Is ' + match[1].lower()
    for match in find(r"i work (at|for|in|as)\s+(?!(?:night|nights|home|noon|the moment|least|once|free|hours|days|weeks|years|months|silence|peace|bed|my|\d|a living|"
                      r"myself|it|them|progress|all|this|that)\b)([^.!?,;\n]{2,50})"):
        yield 'work', f'Works {match[1].lower()} {trim(match[2])}'
    for match in find(r"i(?:'ve| have)? (?:just )?(?:quit|left|lost|resigned from) my job\b|" + CLAUSE + r"i (?:just )?(?:got|was) fired\b"):
        yield 'work', 'No longer works at the last job'
    for match in find(r"i(?:'m| am)? study(?:ing)? (at )?(?!(?:night|home|all|every|for|with|in|on|here|hard|too|so|late|now|today|it|this|that|alone|better|best|only|a lot|very)\b)"
                      r"([^.!?,;\n]{2,50})"):
        yield ('school', 'Studies at ' + trim(match[2])) if match[1] else ('study', 'Studies ' + trim(match[2]))

    named = r"(?:(?i:(?:'s|s') name is| is called| is named| called| named)\s+(\w[\w-]+)|,?\s+([A-Z][a-z][\w-]*))"
    for match in re.finditer(r"\b[Mm]y ((?i:" + RELATION + r"))" + named, message):
        who, name = match[1].lower(), match[2] or match[3]
        if name.casefold() not in NOT_A_NAME:
            yield 'person:' + who + ('' if re.fullmatch(ONE_OF, who) else ':' + name.casefold()), f"Their {who}'s name: {name[:1].upper() + name[1:]}"
    for match in re.finditer(r"(?:^|[.!?]\s+)(?:please )?(?:remember|don't forget|keep in mind)(?: this(?: meme| reference| joke| dialogue| line)?)?(?: that|:)\s+(?!(?:time|day|one|night|when)\b)([^\n]{3,160})", message, re.I):
        yield 'note:' + digest(match[1]), 'Asked you to remember: ' + match[1].strip()


def extract(message, reply, turn_id, date, *, episode=True):
    """Facts require explicit self-disclosure; episodes remain labeled quotes."""
    if is_crisis(message) or reply in (CRISIS_REPLY, STILL_UNSAFE):
        return []
    records = []
    def add(key, content, kind='fact'):
        records.append({'key': key, 'content': content, 'kind': kind})

    for key, content in facts(message):
        add(key, content)
    relationship = re.search(r'\bmy (long[ -]distance(?: relationship)? )?(girlfriend|boyfriend|partner|wife|husband)\b', message, re.I)
    if relationship:
        description = ('long-distance ' if relationship.group(1) else '') + relationship.group(2).lower()
        add('relationship', 'Has mentioned their ' + description + '.')

    text = message.casefold()
    temporary = re.search(r'\b(?:right now|for now|tonight|today|this time|this reply)\b', text)
    if not temporary:
        for pattern, key, content in (
            (r'(?:stop asking|fewer|less|too many|even stop asking)\s+(?:follow.up\s+)?questions|don.t (?:keep |always )?(?:end|finish).*question', 'questions', 'Ask fewer follow-up questions; do not end every reply with a question.'),
            (r'(?:i prefer|please keep|keep|i like).{0,20}(?:short|brief|concise)\s+(?:answers|responses|replies)', 'length', 'Prefer short, concise replies unless more detail is requested.'),
            (r'(?:i prefer|i like).{0,15}(?:detailed|long|thorough)\s+(?:answers|responses|replies)', 'length', 'Prefer detailed explanations when useful.'),
            (r'(?:stop|no more|too many|less|fewer)\s+(?:the |your )?(?:jokes|roasts)|keep (?:the )?humou?r occasional', 'humor', 'Keep humor occasional; avoid routine jokes or roasts.'),
            (r'(?:when i vent|i prefer you to listen|listen before|stop giving advice)', 'advice', 'Listen before offering fixes or advice when the user is venting.'),
        ):
            if re.search(pattern, text):
                add('preference:' + key, content, 'preference')

    # Keep meaningful, first-person experiences and substantial requests as episodes,
    # not inferred identity facts. Generic commands/recall probes add no useful memory.
    generic = recall_intent(text) or re.fullmatch(r'(?:thought of the day|give me (?:a|the) thought of the day|continue.*)[.!?\s]*', text)
    meaningful = re.search(r'\b(?:i|my|we|yesterday|last week|remember when)\b', text) or len(message) >= 100
    if episode and not generic and not asks_about_himself(message) and meaningful and len(message.strip()) >= 25:
        content = f'{date[:10]} — User said: “{compact(message, 300)}”'
        if reply.strip():
            content += f' Figgy replied: “{compact(reply, 150)}”'
        add('episode:' + turn_id, content, 'episode')
    return records


def asks_about_himself(text):
    return bool(LOOKUP.fullmatch(text.strip().replace('’', "'")))


def answers(text, known):
    """Whether anything known is about what he asks. A sister's name does not answer a question about a brother."""
    terms = [*search_terms(text), *asked_facts(text)]
    known = ' '.join(known).casefold()
    return bool(known) and (not terms or any(re.search(r'\b' + re.escape(term[:6]), known) for term in terms))


def recall_intent(text):
    return bool(re.search(r'what.{0,35}(?:know|remember|learned|learnt|noticed).{0,20}about me|tell me about myself|remember (?:me|when|what|anything)|roast me|inside joke|our (?:old|past|previous) (?:chats|conversations)', text, re.I))


# What he asks, and the words the stored facts use for it.
ASKS = tuple((re.compile(pattern, re.I), words) for pattern, words in (
    (r"\bwhat (?:do|did) i (?:like|love|enjoy)|\bwhat am i into|\bmy (?:hobb\w+|interests?|favou?rites?)\b|\bthings i (?:like|love|enjoy)", ('enjoys', 'favourite')),
    (r"\bwhat (?:do|did|don't|do not) i (?:hate|dislike|like)|\bthings i (?:hate|dislike)", ('dislikes',)),
    (r"\bwhere (?:do|am) i\b|\b(?:which|what) (?:city|town|place)|\bmy (?:city|town|hometown|address)\b", ('lives', 'comes')),
    (r"\bwhat do i do\b|\bwhere do i work|\bmy (?:job|work|office|profession)\b", ('works', 'job', *re.findall(r'\w+', JOB))),
    (r"\bwhat (?:do|am) i study|\bmy (?:college|course|degree|school|university|studies)\b", ('studies',)),
    (r"\bhow old am i|\bmy (?:age|birthday)\b|\bwhen was i born", ('aged', 'birthday')),
    (r"\b(?:eat|cook|dinner|lunch|breakfast|hungry|restaurant|food|order in|recipe|snack)\b", ('vegetarian', 'vegan', 'eggetarian', 'allergic', 'eat')),
))
SIMILAR = tuple((set(words.split()), tuple(extra.split())) for words, extra in (
    ('pet pets animal', 'dog cat puppy kitten parrot pet'), ('dog', 'puppy pet'), ('cat', 'kitten pet'),
    ('gym fitness workout exercise treadmill', 'gym fitness workout exercise treadmill'),
    ('job office boss career fired', 'job office boss fired works'), ('mom mum mother mummy', 'mom mum mother mummy'),
    ('dad father papa', 'dad father papa'), ('parents', 'mom mum mother dad father parents'), ('sibling siblings', 'brother sister'),
    ('exam exams test marks results', 'exam test marks results'), ('favorite favourite', 'favourite'),
    ('rent landlord flat apartment', 'rent landlord flat apartment'), ('salary money broke', 'salary money broke rent'),
    ('girlfriend boyfriend partner relationship romantic', 'girlfriend boyfriend partner relationship romantic'),
    ('alone solitude cancel cancelled plans', 'alone myself cancel plans'), ('joke jokes humor humour roast', 'joke humor roast'),
))


def asked_facts(text):
    text = text.replace('’', "'")
    return list(dict.fromkeys(word for pattern, words in ASKS if pattern.search(text) for word in words))


def search_terms(text):
    terms = list(dict.fromkeys(word for word in re.findall(r'\w{3,}', text.casefold()) if word not in STOP_WORDS and not word.isdigit()))[:20]
    said = set(terms)
    return list(dict.fromkeys([*terms, *(word for words, extra in SIMILAR if said & words for word in extra)]))
