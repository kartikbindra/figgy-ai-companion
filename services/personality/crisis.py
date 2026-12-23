"""Recognise a message about suicide or self-harm. These drop the act and are never kept as memories."""
import re

CRISIS = re.compile(
    r"\b(?:kill(?:ing)? myself(?! laughing)|suicidal|(?:commit(?:ting)?|thinking about|considering) suicide|end(?:ing)? my (?:own )?life|"
    r"(?:want|wanna|going|ready) (?:to )?die\b(?! of| laughing)|(?:don't|do not|dont) want to (?:live|be alive|exist|wake up)(?! anywhere| in\b| with\b| near\b)|"
    r"(?:hurt|hurting|harm|harming|cut|cutting) myself on purpose|self[- ]harm|(?:hurt|harm|cut) myself(?=[.!?]*$)|better off dead)", re.I)
CRISIS_REPLY = ("I'm dropping the act for this one. If you might hurt yourself, call someone now. In India, Tele-MANAS is 14416 "
                "and emergency is 112. Anywhere else, findahelpline.com lists local numbers. Are you safe right now?")
STILL_UNSAFE = ("Then call before you type anything else to me. Tele-MANAS is 14416, and 112 if you are in danger right now. "
                "Go and be near someone if you can. Is there anyone with you?")
NOT_SAFE = re.compile(r"\W*(?:no+|nope|nah|not (?:really|safe|sure|ok(?:ay)?)|i(?:'m| am) not|i don'?t (?:know|think so)|idk|maybe|nahi|pata nahi)\b.{0,40}", re.I)


def is_crisis(text):
    return bool(CRISIS.search(text.replace('’', "'")))


def crisis_reply(text, previous_reply=''):
    """Return the serious reply, or None. A "no" straight after it must not get a joke."""
    if is_crisis(text):
        return CRISIS_REPLY
    if previous_reply in (CRISIS_REPLY, STILL_UNSAFE) and NOT_SAFE.fullmatch(text.strip().replace('’', "'")):
        return STILL_UNSAFE
    return None
