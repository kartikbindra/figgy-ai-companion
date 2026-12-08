"""Source-grounded memory extraction and local search hints. No model inference."""
import hashlib
import re

STOP_WORDS = set('the and you your this that with for from have has had what how why when where about just can could would should please tell give something know remember recall said chat conversation really even'.split())


def compact(text, limit):
    text = ' '.join(text.split())
    return text if len(text) <= limit else text[:limit - 1].rsplit(' ', 1)[0] + '…'


def extract(message, reply, turn_id, date):
    """Facts require explicit self-disclosure; episodes remain labeled quotes."""
    records = []
    def add(key, content, kind='fact'):
        records.append({'key': key, 'content': content, 'kind': kind})

    for pattern, key, template in (
        (r'(?:^|[.!?]\s+)(?:my name is|call me)\s+([\w-]+)', 'user_name', 'Name: {}'),
        (r'(?:^|[.!?]\s+)i live in\s+([^.!?\n]{2,60})', 'location', 'Lives in {}'),
    ):
        match = re.search(pattern, message, re.IGNORECASE)
        if match:
            add(key, template.format(match.group(1).strip()))
    for match in re.finditer(r'(?:^|[.!?]\s+)i (?:like|love|enjoy)\s+([^.!?\n]{2,70})', message, re.IGNORECASE):
        interest = match.group(1).strip()
        if not re.search(r'\b(?:answers?|responses?|questions?|replies|jokes?|advice)\b', interest, re.I):
            key = hashlib.sha256(interest.casefold().encode()).hexdigest()[:16]
            add('interest:' + key, 'Enjoys ' + interest)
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
    if not generic and meaningful and len(message.strip()) >= 25:
        content = f'{date[:10]} — User said: “{compact(message, 300)}”'
        if reply.strip():
            content += f' Figgy replied: “{compact(reply, 150)}”'
        add('episode:' + turn_id, content, 'episode')
    return records


def recall_intent(text):
    return bool(re.search(r'what.{0,35}(?:know|remember|learned|learnt|noticed).{0,20}about me|tell me about myself|remember (?:me|when|what|anything)|roast me|inside joke|our (?:old|past|previous) (?:chats|conversations)', text, re.I))


def search_terms(text):
    terms = list(dict.fromkeys(word for word in re.findall(r'\w{3,}', text.casefold()) if word not in STOP_WORDS))[:20]
    aliases = (
        ({'girlfriend', 'boyfriend', 'partner', 'relationship', 'romantic'}, ('girlfriend', 'boyfriend', 'partner', 'relationship', 'romantic')),
        ({'alone', 'solitude', 'cancel', 'cancelled', 'plans'}, ('alone', 'myself', 'cancel', 'plans')),
        ({'joke', 'jokes', 'humor', 'humour', 'roast'}, ('joke', 'humor', 'roast')),
    )
    expanded = set(terms)
    for triggers, additions in aliases:
        if expanded & triggers:
            terms.extend(word for word in additions if word not in expanded)
            expanded.update(additions)
    return terms
