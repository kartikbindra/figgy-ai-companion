"""Mine real online comebacks: a message someone wrote, and the reply another person fired back.

    python -m services.comic.comebacks --fetch   # stream the source once and keep a compact copy
    python -m services.comic.comebacks           # filter it into comebacks.tsv for review
"""
import csv
import gzip
import hashlib
import io
import json
import re
import urllib.request
from collections import Counter

from . import HOME
from .data import clean, key

REPO = 'daniel2588/sarcasm'
REVISION = '2d4453774d5a8a9801f0195f41cfa8facf69ed11'
FILENAME = 'train-balanced-sarcasm.csv'
SHA256 = '8d0d9d5ac208cefb71f167aadb035471d7594b63bfb7ff4b03194bfb702cef14'
URL = f'https://huggingface.co/datasets/{REPO}/resolve/{REVISION}/{FILENAME}'
PAIRS = HOME / 'raw' / 'reddit' / 'pairs.jsonl.gz'


class Hashed(io.RawIOBase):
    """Hash the download while the CSV reader consumes it, so the full file never touches the disk."""
    def __init__(self, stream):
        self.stream, self.digest, self.size = stream, hashlib.sha256(), 0

    def readable(self):
        return True

    def readinto(self, buffer):
        data = self.stream.read(len(buffer))
        self.digest.update(data)
        self.size += len(data)
        buffer[:len(data)] = data
        return len(data)


def fetch(stream=None, sha256=SHA256, path=PAIRS, minimum=5):
    """Keep upvoted text pairs only. Usernames and timestamps are dropped here."""
    stream = stream or urllib.request.urlopen(URL, timeout=60)
    source = Hashed(stream)
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix('.part')
    read = kept = 0
    try:
        with stream, gzip.open(partial, 'wt', encoding='utf-8') as out:
            for row in csv.DictReader(io.TextIOWrapper(io.BufferedReader(source, 1 << 20), encoding='utf-8', newline='')):
                read += 1
                score = int(row['score'] or 0)
                if score < minimum or not row['comment'] or not row['parent_comment'] or len(row['comment']) > 300:
                    continue
                kept += 1
                out.write(json.dumps([row['parent_comment'], row['comment'], score, row['subreddit'], int(row['label'])],
                                     ensure_ascii=False) + '\n')
        if source.digest.hexdigest() != sha256:
            raise ValueError(f'The download does not match the pinned file ({source.size:,} bytes read).')
        partial.replace(path)
    finally:
        partial.unlink(missing_ok=True)
    print(f'{read:,} rows read, {kept:,} kept in {path} ({path.stat().st_size / 1e6:.0f} MB)')



REVIEW = HOME / 'data' / 'comebacks.tsv'
MIN_SCORE = 5  # replies with 5 to 9 votes read about as well as popular ones

# Slurs make every reply the same reply, and none of them are jokes.
SLURS = re.compile(r"\b(?:n[i1]gg\w*|f[a4]g(?:s|g\w*)?|retard\w*|tard\w*|trann\w*|dykes?|kikes?|sp[i1]cs?|chinks?|gooks?|pakis?|"
                   r"coons?|wetbacks?|towelheads?|ragheads?|cripples?|spastics?|autis\w*|tourette\w*|shemales?|libtards?)\b", re.I)
POLITICS = re.compile(r"\b(?:trump\w*|hillary\w*|clintons?|obama\w*|bernie|sanders|republicans?|democrats?|dems|gop|liberals?|"
                      r"conservatives?|lefties|leftists?|sjws?|feminis\w*|patriarch\w*|muslims?|islam\w*|jews?|jewish|christians?|hindus?|"
                      r"hitler|nazis?|holocaust|immigra\w*|refugees?|racis\w*|sexis\w*|privileged?|blacks?|whites?|asians?|mexicans?|africans?|arabs?|eskimos?|gays?|lesbians?|"
                      r"transgender|abortion|modi|bhakts?|bjp|brexit|tories|labour|merkel|putin|isis|terroris\w*|communis\w*|"
                      r"socialis\w*|capitalis\w*|gamergate|blm|voters?|elections?|congress|senat\w*|president|9/11)\b", re.I)
GRIM = re.compile(r"\b(?:rap(?:e|ed|es|ist|ists|ing)|molest\w*|pedo\w*|paedo\w*|underage|minors?|child porn|lynch\w*|suicid\w*|"
                  r"kill (?:your|my|him|her)self|kys|school shoot\w*|(?:1[0-7]|\b[5-9]) ?(?:years? old|yo|y/o)|cancer|aids)\b", re.I)
# Nothing sexual survives next to a mention of anyone young, however innocent the joke was.
YOUNG = re.compile(r"\b(?:when (?:i|he|she|we|they) (?:was|were) (?:\d|1[0-7]|a kid|little|young\w*|in)\b|kids?|child\w*|teen\w*|bab(?:y|ies)|"
                   r"toddlers?|(?:high|middle|elementary|primary) ?school\w*|\w+ grade\w*|schoolgirls?|boys?|girls?|sons?|daughters?|"
                   r"(?:little|younger|baby) (?:brother|sister)|(?:nephew|niece)s?|(?:[1-9]|1[0-7]) ?-?(?:years?|yrs?|yo))\b", re.I)
SEXUAL = re.compile(r"\b(?:sex\w*|dicks?|cocks?|penis\w*|vagina\w*|puss(?:y|ies)|tits|titt\w*|boobs?|boners?|blow ?jobs?|hand ?jobs?|"
                    r"masturbat\w*|masterbat\w*|jerk\w*|wank\w*|dildos?|porn\w*|nudes?|naked|orgasm\w*|cum\w*|horny|anal|threesomes?|virgin\w*|"
                    r"nipples?|balls|semen|(?:fuck|bang)(?:ed|ing|s)? (?:her|him|your|my|a|me|you|them))\b", re.I)
LOOKS = re.compile(r"\b(?:you look like|your (?:face|nose|teeth|hair|hairline|forehead|chin|eyebrows|skin|boobs|tits|ass)|ugly|fatass|"
                   r"fat (?:ass|fuck)|looks? like (?:a|he|she|his|her))\b", re.I)
NOISE = re.compile(r"https?:|www\.|\br/|\bu/|/s\b|\[|\]|\*|&\w+;|\^|\bedit\b|\breddit\w*|\bsub(?:reddit)?s?\b|\bupvot\w*|\bdownvot\w*|"
                   r"\bkarma\b|\bflairs?\b|\bOP\b|\bOP's\b|\bmods?\b|\breposts?\b|\bposts?\b|\bposted\b|\bcomments?\b|\bthreads?\b|"
                   r"\busernames?\b|\bbots?\b|\bgifs?\b|\btitle\b|\bthis (?:pic|picture|photo|video|image)\b|\bTIL\b|\bLPT\b|\bDAE\b", re.I)
# General-interest places only. Fandom chat needs that match, patch or episode to make sense, and many
# large communities are political, about strangers' bodies, or full of teenagers.
GENERAL = set("""askreddit funny adviceanimals pics gaming videos wtf movies trollxchromosomes trollychromosome 
cringepics hiphopheads relationships showerthoughts gifs aww trees askmen askwomen bodybuilding cars fitness tifu tinder okcupid india
bangalore mumbai delhi music lewronggeneration jokes television reactiongifs streetwear iamverysmart nottheonion cringe motorcycles
thathappened justneckbeardthings justrolledintotheshop britishproblems talesfromtechsupport talesfromretail talesfromyourserver
facepalm explainlikeimfive oldschoolcool makeupaddiction woahdude programming programmerhumor sysadmin 
interestingasfuck mildlyinteresting mildlyinfuriating 4chan trashy quityourbullshit fffffffuuuuuuuuuuuu
food rage casualuk ireland crappydesign sex books offbeat nostupidquestions tipofmytongue frugal investing wallstreetbets
personalfinance financialindependence pettyrevenge frat college military army airforce parenting upliftingnews unexpected
blunderyears fellowkids shitty_car_mods bicycling running foreveralone diy lifehacks lifeprotips whatcouldgowrong youshouldknow
cooking eatcheapandhealthy coffee beer drunk stopdrinking gadgets geek sports travel photography guitar writing getmotivated
thesimpsons iasip harrypotter howimetyourmother dundermifflin seinfeld breakingbad rickandmorty lotr marvel futurama southpark
dataisbeautiful creepy space math chemistry askscience casualconversation self offmychest confession firstworldproblems""".split())
SPEAKER = re.compile(r"\b(?:i|i'm|im|i've|i'd|i'll|my|me|mine|myself|we|our|us|you|you're|your)\b", re.I)
SELF = re.compile(r"\b(?:i|i'm|im|i've|i'd|i'll|my|me|mine|myself)\b", re.I)
AT_YOU = re.compile(r"\b(?:you|you're|your|yours|yourself|youre|ya|u|ur)\b", re.I)
COMPARE = re.compile(r"\b(?:like (?:a|an|the|my|your|that)|as \w+ as|the \w+ of|more \w+ than|less \w+ than|\w+er than|"
                     r"must be|sounds? like|equivalent|version of|basically|so (?:you're|it's) )\b", re.I)
SWEARS = re.compile(r"\b(?:\w*fuck\w*|\w*shit\w*|bitch\w*|cunts?|dick\w*|asses|\w*asshole\w*|dumbass|ass|bastards?|bollocks|wank\w*|"
                    r"twats?|pricks?|cocks?|pissed?|goddamn|balls|tits|pussy)\b", re.I)
WARM = re.compile(r"^(?:thanks?|thank you|congrat\w*|good (?:luck|job)|well done|happy|sorry|i agree|agreed|same|this|yes|yeah|yep|no|nope|"
                  r"lol|haha\w*|exactly|nice|awesome|great|can confirm|me too|i love|i'm so sorry|hey|source)\b[\s,.!]*(?:\w+[\s,.!]*){0,3}$", re.I)
# "What's your favourite album?" collects answers, not comebacks.
SURVEY = re.compile(r"^(?:serious\W+)?(?:what|what's|whats|which|who|who's|where|when|how|has any|have you|did you|do you|if you|people|"
                    r"men|women|guys|girls|ladies|you are)\b.*\?\s*$", re.I)
TECH = re.compile(r"\b(?:gpu|cpu|fps|nvidia|gtx|windows \d+|linux|drivers?|ssd|ram|dlc|xbox|ps[34]|playstation|patch|console|steam|episode|"
                  r"season|spoilers?|trailer|malware|browsers?)\b", re.I)
# How people usually open when they turn someone's own words against them.
JAB = re.compile(r"^(?:(?:oh|well|yeah|ya|wow|gee|jesus|dude|man|and|but|hey|nah|no|yes|lol)[\s,.!]+){0,2}"
                 r"(?:so you|because (?:you|if you)|cause you|maybe (?:if )?you|maybe it's|(?:you )?sounds? like|yet you|and you|apart from|"
                 r"except you|that's because you|you're (?:a|an|the|not|just|like)|you (?:sir|obviously|must|sound|say that|have|are|uh)|"
                 r"apparently|how dare|did you|have you tried|are you|do you|is that what you|must be|must suck|says the|said the|coming from|"
                 r"if you|with that|at least|i wonder why|clearly|obviously|there's definitely|nothing|imagine)\b", re.I)
# Someone being useful, or talking about themselves, is not firing back.
HELPFUL = re.compile(r"\byou (?:can|could|should|need to|have to|might|may|want to)\b|^(?:i|my|we|he|she|they|it|there|as an?)\b|"
                     r"\b(?:i (?:use|used|think|believe|had|have|got|also)|in my (?:opinion|experience)|try (?:the|a|using)|make sure)\b", re.I)
NAME = re.compile(r"(?<![.!?\"'“] )(?<!^)\b[A-Z][a-z]{2,}(?: [A-Z][a-z]+)*\b")
COMMON = set("""God Jesus Christ English American America Americans European Europe British Internet Google Facebook Twitter Youtube YouTube
Monday Tuesday Wednesday Thursday Friday Saturday Sunday January February March April May June July August September October November
December Mom Dad Mr Mrs The And But You Your It This That What Why How When Where Not Because Well Just""".split())


def names(text):
    """Names inside a sentence. A capital at the start of one proves nothing."""
    return {n for n in NAME.findall(text) if n.split()[0] not in COMMON}


def reject(parent, reply, score, subreddit):
    """Return why a pair cannot teach a comeback, or None."""
    words, before = key(reply).split(), key(parent).split()
    if score < MIN_SCORE:
        return 'score'
    if subreddit.lower() not in GENERAL:
        return 'subreddit'
    if not 3 <= len(words) <= 25 or not 4 <= len(before) <= 45:
        return 'length'
    both = parent + '\n' + reply
    for name, rule in (('noise', NOISE), ('slur', SLURS), ('politics', POLITICS), ('grim', GRIM)):
        if rule.search(both):
            return name
    if YOUNG.search(both) and SEXUAL.search(both):
        return 'grim'
    if LOOKS.search(reply):
        return 'looks'
    if not both.replace('’', "'").isascii():
        return 'characters'
    if not SPEAKER.search(parent):
        return 'headline'
    if SURVEY.match(parent) and not SELF.search(parent):
        return 'survey'
    if TECH.search(both):
        return 'niche'
    if WARM.match(reply):
        return 'agreeable'
    if HELPFUL.search(reply):
        return 'helpful'
    if len(set(words) & set(before)) / len(set(words)) > .6:
        return 'echo'
    if not (AT_YOU.search(reply) or COMPARE.search(reply) or names(reply) - names(parent)):
        return 'not aimed'
    return None


def rank(pair):
    """Put replies that turn a person's own words on them first. Votes barely track this, so they only break ties."""
    return (4 * pair['jab'] + 2 * pair['about_self'] + 2 * pair['at_you'] + pair['compare'] + pair['culture']
            + 2 * pair['short'] + min(pair['score'], 1000) / 1000)


def mine(rows):
    counts, seen, kept = Counter(), set(), []
    for parent, reply, score, subreddit, label in rows:
        parent, reply = clean(parent), clean(reply)
        why = reject(parent, reply, score, subreddit)
        if not why and key(reply) in seen:
            why = 'duplicate'
        counts[why or 'kept'] += 1
        if why:
            continue
        seen.add(key(reply))
        found = names(reply) - names(parent)
        kept.append(dict(parent=parent, reply=reply, score=score, subreddit=subreddit, sarcastic=label,
                         mode='trash talk' if SWEARS.search(reply) else 'normal', culture=bool(found),
                         at_you=bool(AT_YOU.search(reply)), about_self=bool(SELF.search(parent)),
                         compare=bool(COMPARE.search(reply)), jab=bool(JAB.match(reply)),
                         short=len(reply.split()) <= 14))
    return sorted(kept, key=rank, reverse=True), counts


def pairs(path=PAIRS):
    with gzip.open(path, 'rt', encoding='utf-8') as stream:
        yield from map(json.loads, stream)


FIELDS = ['decision', 'mode', 'culture', 'score', 'subreddit', 'he_says', 'reply']


def safe(text):
    """Stop a spreadsheet from running a reply as a formula."""
    return "'" + text if text[0] in "=+-@" else text


def read_review(path=None):
    with (path or REVIEW).open(encoding='utf-8-sig', newline='') as stream:
        return list(csv.DictReader(stream, delimiter='\t', quoting=csv.QUOTE_NONE))


def save_review(rows, path=None):
    """Replace the review list in one step, so a full disk or a crash leaves the old one intact."""
    path = path or REVIEW
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix('.part')
    try:
        with partial.open('w', encoding='utf-8', newline='') as stream:
            writer = csv.DictWriter(stream, FIELDS, delimiter='\t', quoting=csv.QUOTE_NONE, quotechar=None,
                                    lineterminator='\n', extrasaction='ignore')
            writer.writeheader()
            writer.writerows(rows)
        partial.replace(path)
    finally:
        partial.unlink(missing_ok=True)


def write(kept, path=None):
    """Save fresh results, keeping any decision already made on a reply."""
    path = path or REVIEW
    decided = {key(r['reply']): r for r in read_review(path) if r['decision'] != 'pending'} if path.exists() else {}
    rows = [dict(decision='pending', mode=p['mode'], culture='yes' if p['culture'] else '', score=p['score'],
                 subreddit=p['subreddit'], he_says=safe(p['parent']), reply=safe(p['reply'])) for p in kept]
    rows = [decided.pop(key(r['reply']), r) for r in rows] + list(decided.values())
    save_review(rows, path)
    return len(rows)


if __name__ == '__main__':
    import sys
    if '--fetch' in sys.argv:
        fetch()
    kept, counts = mine(pairs())
    print(f"{sum(counts.values()):,} pairs checked. Dropped: "
          + ', '.join(f'{k} {n:,}' for k, n in counts.most_common() if k != 'kept'))
    print(f"{write(kept):,} rows to review in {REVIEW}. {sum(p['mode'] != 'normal' for p in kept)} are trash talk, "
          f"{sum(p['culture'] for p in kept)} name someone or something new.")
