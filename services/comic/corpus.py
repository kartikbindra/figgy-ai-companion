"""Build the comedian's training data. Runs on Kaggle, so no dataset touches the laptop.

    python -m services.comic.corpus OUTPUT_DIR [--reddit pairs.jsonl.gz] [--limit N]

Usernames never leave this step. Only cleaned text pairs and counts are saved.
"""
import hashlib
import json
import os
from collections import Counter
from pathlib import Path
import random
import re

from . import comebacks
from .comebacks import AT_YOU, COMPARE, GRIM, LOOKS, NOISE, POLITICS, SEXUAL, SLURS, SURVEY, WARM
from .data import clean, key

CS2 = 'facedev0/cs2-chat-toxicity-5m'
# Kartik chose mild swearing only. These drop a reply. The mild words below mark it as trash talk.
STRONG = re.compile(r"\w*fuc?k\w*|\bfk\w*\b|\bwtf\b|\bstfu\b|\bgtfo\b|\bcunts?\b|\bbitch\w*|\bbiatch\w*|\bmotherf\w*|\bmfs?\b|\btwats?\b|\bpricks?\b|"
                    r"\bwank\w*|\bwhor\w*|\bhoes?\b|\bslut\w*|\bdick\w*|\bcocks?\w*|\bpuss(?:y|ies)\b|\bbollocks\b|\bblya\w*|\bcyka\b|\bsuka\b|\bkurwa\b", re.I)
MILD = re.compile(r"\b(?:damn\w*|dammit|goddamn\w*|hell|crap\w*|ass|asses|\w*asshole\w*|dumbass\w*|jackass\w*|\w*shit\w*|piss\w*|bastards?|bloody)\b", re.I)
INSULT = re.compile(r"\b(?:trash|garbage|idiots?|idiotic|morons?|noobs?|clowns?|losers?|stupid|dumb|pathetic|useless|shut up)\b", re.I)
THREAT = re.compile(r"\b(?:kill|murder|stab|shoot|burn|hang|strangle|drown|slit)\w* (?:you|u|ur|your|yourself|urself|him|her|them|family)\b|"
                    r"\b(?:hope|wish) (?:you|u|your|ur)\b.{0,30}\b(?:die|dead|death|crash)|\bgo die\b|\bdie (?:in|of|slow)|\bdox\w*|\bfind (?:you|u|where)\b|"
                    r"\b(?:your|ur) (?:address|ip)\b|\bneck (?:your|ur)\w*|\brope\b", re.I)
SLURS_GAME = re.compile(r"\b(?:n+[i1e]+g+\w*|nga|niga\w*|neg(?:er|ro)\w*|f+[a4@]+g+\w*|p[ie]d[aoie]r\w*|p[ie]d[oa]\w*|r[e3]t[a4]r\w*|mongol\w*|"
                        r"downs?(?: syndrome)?|gyps\w*|gypo\w*|monke\w*|apes?|subhuman\w*|mentally|homo\w*|gay\w*|lesb\w*|tranny\w*|cancer\w*|"
                        r"r[a4]p\w*|kys|kms|jew\w*|allah|quran|mosque|church|hitl\w*|nazi\w*|gas chamber|terror\w*|bomb\w*(?= (?:vest|your|ur)))\b", re.I)
NATIONS = re.compile(r"\b(?:turk\w*|russia\w*|ruski\w*|ukrain\w*|pol(?:e|es|ish|and|ak\w*)|arab\w*|indians?|india|pakist\w*|chinese|china|german\w*|french\w*|"
                     r"brazil\w*|romania\w*|serb\w*|bulgar\w*|kazakh\w*|afric\w*|mexic\w*|israel\w*|palestin\w*|iran\w*|iraq\w*|syria\w*|"
                     r"danish|swed\w*|finn\w*|balkan\w*|europoor\w*|third world|immigrant\w*)\b", re.I)
CONTACT = re.compile(r"@|\bdiscord\b|\bsteam\w*\.|\binsta(?:gram)?\b|\bsnap(?:chat)?\b|\btelegram\b|\bwhats ?app\b|\bpaypal\b|\.(?:com|gg|net|ru|tv)\b|(?:\d[ .-]?){7}", re.I)
# Match chat that means nothing outside the round it was typed in.
GAME = re.compile(r"\b(?:eco|smoke[sd]?|flash\w*|molly|awp\w*|ak|m4\w*|deagle|site|mid|ramp|catwalk|banana|short|rush\w*|rotat\w*|plant\w*|defus\w*|bomb|"
                  r"ct|knife|skins?|rank\w*|elo|premier|faceit|surrender|ff|gg\w*|glhf|hf|ns|nt|wp|vac|ban\w*|report\w*|cheat\w*|hack\w*|wall(?:s|ing|hack\w*)|"
                  r"aim ?bot\w*|toggl\w*|smurf\w*|kick\w*|vote\w*|afk|dm|ez\w*|round|team ?mates?|ping)\b", re.I)


ENGLISH = set('the a an i you it is was to of and in that for on my your me not do have this but with are be no so at what he she they we if just like how all can who im dont its thats youre'.split())


def english(text):
    words = key(text.replace("'", '')).split()
    return sum(w in ENGLISH for w in words) >= max(1, len(words) // 8)


FACES = re.compile(r"(?:(?<=\s)|^|(?<=[.!?,]))(?:[:;=]['-]?[()DPpOo/\\|\]\[3]+|x[dD]+|\^_*\^|<3|-_+-|[oO][._][oO]|T_T|lo+l|lmf?ao+|rofl)(?=\s|$|[.!?,])[.!?,]*")


def tidy(reply):
    """Drop emoticons, which Figgy never uses. Return None when the reply is too messy to imitate."""
    reply = clean(FACES.sub(' ', reply))
    letters = sum(c.isalpha() for c in reply)
    if '#' in reply or not letters or re.search(r"(.)\1{3,}|[!?]{3,}|[~_=<>{}|\\]", reply) or sum(c.isupper() for c in reply) > .5 * letters > 4:
        return None
    return reply if len(key(reply).split()) >= 3 else None


def dirty(text):
    """Return why text may not be used anywhere, including in the message being answered."""
    for name, rule in (('slur', SLURS), ('slur', SLURS_GAME), ('sexual', SEXUAL), ('grim', GRIM), ('threat', THREAT),
                       ('contact', CONTACT), ('noise', NOISE)):
        if rule.search(text):
            return name
    if not text.replace('’', "'").isascii():
        return 'characters'
    return None


def mode(reply, label=None):
    return 'trash talk' if MILD.search(reply) or label == 'insult' or (INSULT.search(reply) and AT_YOU.search(reply)) else 'normal'


def screen(parent, reply, least=3, most=30):
    """Return why a pair is unusable, or None. Broad on purpose: training stage two keeps only the best."""
    if not 3 <= len(key(parent).split()) <= 60 or not least <= len(key(reply).split()) <= most:
        return 'length'
    why = dirty(parent) or dirty(reply)
    if why:
        return why
    if not english(parent + ' ' + reply):
        return 'language'
    if STRONG.search(reply):
        return 'strong swearing'
    if POLITICS.search(parent + '\n' + reply) or NATIONS.search(reply):
        return 'politics or nationality'
    if WARM.match(reply):
        return 'agreeable'
    said, before = set(key(reply).split()), set(key(parent).split())
    if len(said & before) / len(said) > .6:
        return 'echo'
    return None


def candidate(parent, reply):
    """A Reddit reply that looks like a comeback. The community is ignored, because the model judges inside knowledge."""
    return (comebacks.reject(parent, reply, comebacks.MIN_SCORE, 'askreddit') is None and not SURVEY.match(parent)
            and not GAME.search(parent + '\n' + reply))


def reddit(rows):
    """Turn upvoted pairs into broad training rows, and mark those that also pass the strict comeback filter."""
    counts, uses, out = Counter(), Counter(), []
    for parent, reply, score, subreddit, sarcastic in rows:
        parent, reply = clean(parent), clean(reply)
        why = screen(parent, reply)
        # Plain conversation teaches plain conversation. Keep sarcasm and anything aimed at the other person.
        if not why and not (sarcastic or AT_YOU.search(reply) or comebacks.JAB.match(reply)):
            why = 'ordinary chat'
        if not why and uses[key(reply)] >= 2:
            why = 'repeated reply'
        counts[why or 'kept'] += 1
        if why:
            continue
        uses[key(reply)] += 1
        out.append(dict(source='reddit', history=[], he=parent, reply=reply, mode=mode(reply), best=candidate(parent, reply),
                        culture=bool(comebacks.names(reply) - comebacks.names(parent))))
    return out, counts


def exchanges(turns, window=25):
    """Yield (earlier turns, his line, reply, label) where one player answers another directly."""
    for i in range(1, len(turns)):
        said, back = turns[i - 1], turns[i]
        if said['speaker'] == back['speaker'] or back['sec'] - said['sec'] > window:
            continue
        # Walk back while the same two people keep alternating. That is a real running argument.
        start = i - 1
        while (start and i - start < 5 and turns[start - 1]['speaker'] == turns[start + 1]['speaker']
               and turns[start]['sec'] - turns[start - 1]['sec'] <= window):
            start -= 1
        if (i - start) % 2 == 0:
            start += 1  # his line must open the conversation
        yield turns[start:i - 1], said, back


def game(matches):
    counts, uses, out = Counter(), Counter(), []
    allowed = {'none', 'banter', 'insult'}
    for turns in matches:
        for history, said, back in exchanges(turns):
            parent, reply = clean(said['text'] or ''), clean(back['text'] or '')
            if back['label'] not in ('banter', 'insult'):
                why = 'not a jab'
            elif said['label'] not in allowed or any(t['label'] not in allowed for t in history):
                why = 'labelled hate, sexual or threat'
            elif said['lang'] != 'en' or back['lang'] != 'en':
                why = 'language'
            else:
                why = screen(parent, reply)
            if not why and not (AT_YOU.search(reply) or COMPARE.search(reply)):
                why = 'not aimed'
            if not why and uses[key(reply)] >= 2:
                why = 'repeated reply'
            counts[why or 'kept'] += 1
            if why:
                continue
            uses[key(reply)] += 1
            earlier = [clean(t['text'] or '') for t in history]
            if any(not t or dirty(t) or STRONG.search(t) or len(t) > 250 for t in earlier):
                earlier = []
            plain = not GAME.search(parent + '\n' + reply)
            out.append(dict(source='cs2', history=earlier, he=parent, reply=reply, mode=mode(reply, back['label']),
                            best=plain and len(key(parent).split()) >= 4 and len(key(reply).split()) >= 4 and not LOOKS.search(reply),
                            culture=bool(comebacks.names(reply) - comebacks.names(parent))))
    return out, counts


def matches(token, scratch, limit=None):
    """Read the gated dataset with the token from Kaggle's Secrets. The token is never printed or saved."""
    from huggingface_hub import HfApi, hf_hub_download
    import pyarrow.parquet as pq
    info = HfApi(token=token).dataset_info(CS2)
    files = [s.rfilename for s in info.siblings if s.rfilename.endswith('.parquet')]
    print('CS2 revision', info.sha, files, flush=True)
    done = 0
    for name in files:
        path = hf_hub_download(CS2, name, repo_type='dataset', revision=info.sha, token=token, local_dir=scratch)
        for batch in pq.ParquetFile(path).iter_batches(batch_size=2000, columns=['turns']):
            for turns in batch.column(0).to_pylist():
                yield turns
                done += 1
                if limit and done >= limit:
                    return


# Family jokes in match chat are nearly all sexual, and these spellings dodge the slur rules.
FAMILY = re.compile(r"\b(?:mom\w*|mum\w*|mama|ma|moth\w*|sis|sister\w*|dad\w*|father\w*|wife|gf|girlfriend|family|parents?)\b", re.I)
DODGES = re.compile(r"\b(?:gae+|geh+|gey|rea?t[ae]*r?d\w*|regard\w*|chud\w*|brown|kebab\w*|carpets?|curry\w*|goat ?f\w*|simp\w*|incel\w*|virgin\w*|suck\w* (?:my|me|it)|"
                    r"lick\w*|daddy|bend over|on your knees|fat|depress\w*|braindead|brain ?dead|special needs|disab\w*|handicap\w*|down syndrom\w*)\b", re.I)
SPELLINGS = [(re.compile(rf"\b(?:{a})\b", re.I), b) for a, b in {
    'ur': 'your', 'u': 'you', 'r': 'are', 'ure|youre|u r': "you're", 'im': "I'm", 'dont': "don't", 'cant': "can't", 'didnt': "didn't", 'doesnt': "doesn't",
    'isnt': "isn't", 'wont': "won't", 'thats': "that's", 'bcz|cuz|coz|bc': 'because', 'tho': 'though', 'pls|plz': 'please', 'ppl': 'people', 'rn': 'right now',
    'wanna': 'want to', 'gonna': 'going to', 'idk': "I don't know", 'ngl': 'honestly', 'irl': 'in real life', 'i': 'I', 'ive': "I've", 'ill': "I'll"}.items()]


def spell(text):
    """Write match chat the way Figgy types. "ur bad" means "you're bad", so guess from the next word."""
    text = re.sub(r"\bu?r (?=(?:so|too|just|not|a|an|the|bad|dumb|stupid|trash|garbage|such|still|only|really|actually|losing|getting|\w+ing)\b)", "you're ", text.replace('u r ', 'ur '), flags=re.I)
    for rule, word in SPELLINGS:
        text = rule.sub(word, text)
    return text[:1].upper() + text[1:]


# The trial run came back wishing him luck. Figgy has no kind words, even sincere-sounding ones.
KIND = re.compile(r"\b(?:you(?:'ve| have)? got this|good luck|(?:great|good|nice|awesome) (?:job|work|idea|advice|point|choice)|congrat\w*|(?:i'm|so|very) sorry|"
                  r"good for you|(?:hope|glad) (?:you|it|that|this|your)|feel better|thank(?:s| you)|well done|you're (?:right|welcome|awesome|the best|amazing)|"
                  r"i (?:agree|love (?:it|this|that|you))|happy for you|that's (?:great|awesome|amazing|cool|nice|beautiful)|have fun|enjoy)\b", re.I)


def refresh(row):
    """Reapply the current rules to a saved row, so a rule change does not need the data notebook again."""
    row = dict(row)
    if row['source'] == 'cs2':
        words = [row['he'], row['reply'], *row['history']]
        if not row['best'] or any(FAMILY.search(t) or DODGES.search(t) for t in words):
            return None
        row['he'], row['history'] = clean(row['he'].replace('<player>', '')), [clean(t.replace('<player>', '')) for t in row['history']]
        row['reply'] = spell(clean(re.sub(r"^<player>[ ,]*", '', row['reply'])))
        if not row['he'] or not all(row['history']):
            return None
    row['reply'] = tidy(row['reply'])
    if not row['reply'] or not english(row['he'] + ' ' + row['reply']) or screen(row['he'], row['reply']):
        return None
    if KIND.search(row['reply']):
        return None
    if row['source'] == 'reddit':
        row['best'], row['mode'] = candidate(row['he'], row['reply']), mode(row['reply'])
    return row


def held_out(row):
    """Split on the message he sent, so no message is in both parts."""
    return int(hashlib.sha256(key(row['he']).encode()).hexdigest(), 16) % 100 == 0


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--reddit', type=Path, help='Use a saved pairs file instead of downloading')
    parser.add_argument('--scratch', type=Path, default=Path('/tmp/figgy-raw'))
    parser.add_argument('--limit', type=int, help='Most rows or matches to read, for a quick check')
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    source = args.reddit
    if not source:
        source = args.scratch / 'pairs.jsonl.gz'
        comebacks.fetch(path=source)
    from itertools import islice
    rows, reddit_counts = reddit(islice(comebacks.pairs(source), args.limit))
    report = {'reddit': dict(reddit_counts.most_common())}
    token = os.environ.get('HF_TOKEN')
    if token:
        found, counts = game(matches(token, args.scratch, args.limit))
        rows += found
        report['cs2'] = dict(counts.most_common())
    else:
        report['cs2'] = 'skipped: no HF_TOKEN'
    random.Random(7).shuffle(rows)
    parts = {'train': [r for r in rows if not held_out(r)], 'held_out': [r for r in rows if held_out(r)]}
    for name, part in parts.items():
        with (args.output / f'{name}.jsonl').open('w', encoding='utf-8') as stream:
            stream.writelines(json.dumps(r, ensure_ascii=False) + '\n' for r in part)
        report[name] = {'rows': len(part), **{f'{s} {b}': sum(r['source'] == s and r['best'] is (b == 'best') for r in part)
                                              for s in ('reddit', 'cs2') for b in ('best', 'broad')},
                        'trash talk': sum(r['mode'] != 'normal' for r in part), 'with history': sum(bool(r['history']) for r in part),
                        'names something new': sum(r['culture'] for r in part)}
    pick = random.Random(3)
    samples = [r for s in ('reddit', 'cs2') for b in (True, False)
               for r in (lambda pool: pick.sample(pool, min(60, len(pool))))([r for r in rows if r['source'] == s and r['best'] is b])]
    (args.output / 'report.json').write_text(json.dumps(report, indent=1), encoding='utf-8')
    (args.output / 'samples.json').write_text(json.dumps(samples, ensure_ascii=False, indent=0), encoding='utf-8')
    print(json.dumps(report, indent=1), flush=True)


if __name__ == '__main__':
    main()
