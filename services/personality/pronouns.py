"""The pronouns of the person Figgy talks to. Every prompt is written with "he", and FIGGY_PRONOUNS turns that into "she" or "they".

Only text written in this project goes through here. The person's own words, their files and their memories never do.
"""
from functools import lru_cache
import os
import re

MAKER = 'Kartik'  # The prompts were written about him, and the name is used when FIGGY_OWNER is empty.
WORDS = {'he': {},
         'she': {'he': 'she', 'him': 'her', 'his': 'her', 'himself': 'herself'},
         'they': {'he': 'they', 'him': 'them', 'his': 'their', 'himself': 'themselves'}}
PLURAL = {'is': 'are', 'was': 'were', 'has': 'have', 'does': 'do', 'goes': 'go'}
# "They" takes another verb form: right after it, after a short adverb, and later in a list such as "insults you, brags or argues".
VERB = re.compile(r"\b(they(?: (?:just|only|never|no longer|clearly|even|plainly|still|really|already|once))? )([a-z]+s)\b", re.I)
LATER_VERB = re.compile(r"(, |\bor )(brag|argue|complain|criticise|claim|ask)s\b")


def chosen():
    """he, she or they. Without the setting, a name that is not the maker's gets "they", because a wrong guess is worse."""
    first = re.match(r'\s*([a-z]*)', os.environ.get('FIGGY_PRONOUNS', '').lower())[1]
    if not first:
        return 'he' if ' '.join(os.environ.get('FIGGY_OWNER', '').split()) in ('', MAKER) else 'they'
    if first not in WORDS:
        raise ValueError(f"FIGGY_PRONOUNS must be one of {', '.join(WORDS)}.")
    return first


@lru_cache(maxsize=1024)
def reword(text, pronoun):
    if pronoun == 'he':
        return text

    def swap(found):
        word = WORDS[pronoun][found[0].lower()]
        return word.capitalize() if found[0][0].isupper() else word
    text = re.sub(r'\b(?:he|him|his|himself)\b', swap, text, flags=re.I)
    if pronoun == 'they':
        text = VERB.sub(lambda found: found[1] + (PLURAL.get(found[2]) or found[2][:-1]), text)
        text = LATER_VERB.sub(r'\1\2', text)
    return text


def worded(value):
    """The same text, or list of tools, with the owner's pronouns. With "he" it is the very same object."""
    pronoun = chosen()
    if pronoun == 'he':
        return value
    if isinstance(value, str):
        return reword(value, pronoun)
    if isinstance(value, list):
        return [worded(item) for item in value]
    if isinstance(value, dict):
        return {key: worded(item) for key, item in value.items()}
    return value
