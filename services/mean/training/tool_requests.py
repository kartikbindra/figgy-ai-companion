"""Written tool requests that keep tool calling intact while the voice changes. All fictional.

None of these repeat the requests in apps/figgy-desktop/tests, which stay reserved for checking.
"""
import random

from ..tools import intent

TIMES = ['3 minutes', 'six minutes', '8 minutes', '15 minutes', 'a quarter of an hour', '35 minutes', '45 minutes', 'two hours', '70 seconds', 'an hour']
TASKS = ['pay the electricity bill', 'water the plants', 'email the landlord', 'take the bins out', 'renew my passport', 'charge the camera',
         'collect the parcel', 'reply to the bank', 'book the dentist', 'defrost the chicken']
WHENS = ['in 3 hours', 'at 6 pm', 'tomorrow at 9 am', 'tonight at 8', 'in 25 minutes', 'on Friday at noon']
MUSIC = ['Fleetwood Mac', 'some slow jazz', 'Daft Punk', 'the Interstellar soundtrack', 'old Bollywood songs', 'Nina Simone', 'something angry', 'lo-fi beats']
QUESTIONS = [('the weather in Lisbon this weekend', 'weather in Lisbon this weekend'), ('train times from Pune to Mumbai', 'train times Pune to Mumbai'),
             ('who won the cricket last night', 'cricket results last night'), ('the price of a used Vespa', 'used Vespa price'),
             ('how the elections in Norway went', 'Norway election results'), ('reviews of that new ramen place in Bandra', 'new ramen place Bandra reviews')]
CLAIMS = ['goldfish forget everything after three seconds', 'Napoleon was short', 'you can see the Great Wall from orbit', 'cracking knuckles causes arthritis',
          'octopuses have three hearts', 'glass is a slow liquid']
NOTES = ['finished two chapters today', 'the villain should be the narrator', 'ran four kilometres', 'fixed the login bug', 'an app that shames people for snoozing']
PEOPLE = ['Dad', 'Priya', 'the plumber', 'Aunt Meera', 'Sam from work', 'the pharmacy']


def rows():
    """Return (request, tool name, arguments)."""
    out = []

    def add(forms, name, values, arguments):
        for i, value in enumerate(values):
            for form in random.Random(f'{name}{i}').sample(forms, min(4, len(forms))):
                spoken, given = value if isinstance(value, tuple) else (value, value)
                out.append((form.format(spoken), name, arguments(given)))

    add(['the soup needs {}, keep an eye on it', 'start counting down {}', 'let me lie down for {}, then wake me', 'eggs are on, {}',
         'shout when {} are up', 'I am giving myself {} for this email, time it'], 'timer', TIMES, lambda v: {'action': 'start', 'duration': v})
    for action, forms in {'pause': ['freeze the clock for a second', 'hold that countdown'], 'resume': ['let the clock run again', 'unpause the countdown'],
                          'cancel': ['bin the countdown', 'I do not need that timer any more'],
                          'status': ['how much longer on the clock', 'is the timer nearly done']}.items():
        out += [(form, 'timer', {'action': action}) for form in forms]
    out += [('I need to get my head down and revise', 'pomodoro', {}), ('start a study block', 'pomodoro', {}),
            ('lock me into work for 40 minutes', 'pomodoro', {'duration': '40 minutes'}), ('one focus round of an hour please', 'pomodoro', {'duration': 'an hour'})]
    for i, task in enumerate(TASKS):
        for j in range(3):
            when = WHENS[(i + 2 * j) % len(WHENS)]
            form = ['nudge me {w} to {t}', 'I will forget to {t}, get on my case {w}', 'make sure I {t} {w}'][j]
            out.append((form.format(t=task, w=when), 'reminder', {'action': 'add', 'task': task, 'when': when}))
    out += [('what have I asked you to remind me about', 'reminder', {'action': 'list'}), ('show me my pending reminders', 'reminder', {'action': 'list'}),
            ('reminder 2 is done, remove it', 'reminder', {'action': 'cancel', 'id': '2'}), ('reminder 4 can go', 'reminder', {'action': 'cancel', 'id': '4'})]
    add(['find out {}', 'can you look up {}', 'go online and get me {}', 'I need to know {}, search it'], 'web_search', QUESTIONS, lambda v: {'query': v})
    add(['my cousin swears {}, is that right?', 'check whether {}', 'is it true that {}'], 'fact_check', CLAIMS, lambda v: {'claim': v})
    add(['stick on {}', 'I could use {} right now, put it on', 'let me hear {}', 'play me {}'], 'play_music', MUSIC, lambda v: {'query': v})
    for action, forms in {'pause': ['shush the speakers', 'silence the music for now'], 'play': ['turn the music on again', 'unmute the tunes'],
                          'next': ['not this song, move on', 'skip whatever this is'], 'previous': ['that last song again', 'go back one track']}.items():
        out += [(form, 'music_control', {'action': action}) for form in forms]
    out += [(form, 'look_at_screen', {}) for form in ('have a look at what I have open', 'what does this error on my display say',
                                                      'read the page in front of me', 'can you see this chart, explain it')]
    add(['log this: {}', 'put this in the journal, {}', 'write down that {}'], 'save_note', NOTES[:1] + NOTES[2:4], lambda v: {'text': v, 'destination': 'journal'})
    add(['idea for the vault: {}', 'keep this idea in the mindset vault, {}'], 'save_note', [NOTES[1], NOTES[4]], lambda v: {'text': v, 'destination': 'mindset vault'})
    add(['get {} on the phone', 'ring {} for me', 'I need to talk to {}, dial now'], 'phone_call', PEOPLE, lambda v: {'who': v})
    # The app never calls a tool on a message it reads as plain talk, so such a row would teach a contradiction.
    return [row for row in out if intent(row[0]) != 'talk']
