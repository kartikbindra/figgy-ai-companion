"""Figgy in the terminal, on local Ollama. Needs Python 3.12+."""
import argparse
from dataclasses import asdict
import json
import os
from pathlib import Path
from queue import Empty, SimpleQueue
import sys
from threading import Event, Thread
from urllib.error import URLError
import uuid

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts import figgy_voice as speech
from services.inference.jobs import JobError
from services.inference.runtime import STATE_DIR
from services.inference.work import GenerationOptions, prompt_text
from services.mean import chat as mean
from services.personality.compose import PROFILE_HASH, PROFILE_VERSION, Personality, number
from services.personality.private_labels import PrivateNameStream, hide_private_name
from services.providers import kokoro_speech
from services.storage.store import Store


HELP = '''Type a message to chat. Ctrl+C stops the active reply, playback, or dictation.

Chats       /new [title]  /chats  /open <id or prefix>  /history [count]
            /continue  /used  /status  /check  /quit
Memory      /memory [on|off]  /memories [search]  /forget <id>
Speech      /voices <kokoro|edge|system> [locale]  /voice <source> [id]
            /rate <0.75–2.5|default>  /pitch <-30–30> (Edge only)
            /preview [text]  /audition <source> <id> [text]
            /read [turn number]  /autospeak <off|full|stream>
Microphone  /languages  /language <locale>  /mic [seconds] (Windows)
            /draft [edited text]  /send  /discard

Figgy runs on local Ollama.
Settings save automatically. Use // to start a chat message with a slash.'''
CONTINUE = 'Continue your previous reply from exactly where it stopped. Do not repeat the existing text.'
VOICE_DEFAULTS = {'kokoro': 'auto', 'edge': 'en-GB-RyanNeural', 'system': 'default'}


def switch(value):
    if value not in ('on', 'off'):
        raise ValueError('Choose on or off.')
    return value == 'on'


def voice_choice(engine, identifier=None):
    return speech.Voice(engine, identifier or VOICE_DEFAULTS.get(engine, '')).validated()


def generate_local(runtime, text, turns, memories, show):
    updates = SimpleQueue()
    cancel = Event()
    options = GenerationOptions(mean.TEMPERATURE, context_window=runtime.companion_context)

    def generate():
        try:
            updates.put(mean.answer(runtime, text, turns, memories, cancel, updates.put, tools=False, options=options)[2])
        except Exception as exc:
            updates.put(exc)

    Thread(target=generate, daemon=True).start()
    output = []
    try:
        while True:
            try:
                update = updates.get(timeout=.15)
            except Empty:
                continue
            if isinstance(update, str):
                output.append(update)
                show(update)
            elif isinstance(update, Exception):
                raise update
            else:
                reply = ''.join(output).strip()
                if not reply:
                    raise RuntimeError('Figgy returned an empty reply. Try again.')
                return reply, asdict(update)
    finally:
        cancel.set()


def quoted_word(args):
    if args.startswith('"'):
        value, quote, rest = args[1:].partition('"')
        if not quote:
            raise ValueError('Close the quoted voice name with a double quote.')
        return value, rest.strip()
    first, _, rest = args.partition(' ')
    return first, rest.strip()


class FiggyCLI:
    def __init__(self, database, conversation=None, *, silent=False):
        self.store = Store(database)
        self.comedian = mean.runtime()
        self.draft = ''
        self.urgent = None
        with self.store.connect() as db:
            db.execute('CREATE TABLE IF NOT EXISTS cli_preferences (key TEXT PRIMARY KEY, value TEXT NOT NULL)')
            self.prefs = {row['key']: json.loads(row['value']) for row in db.execute('SELECT * FROM cli_preferences')}
        engine = 'system' if os.name == 'nt' and not kokoro_speech.available() else 'kokoro'
        saved_voice = self.prefs.get('voice')
        if saved_voice and saved_voice.get('engine') == 'piper':
            saved_voice = {**saved_voice, 'engine': 'kokoro'}
        self.voice = speech.Voice(**saved_voice) if saved_voice else voice_choice(engine)
        self.autospeak = 'off' if silent else self.prefs.get('autospeak', 'full')
        self.language = self.prefs.get('language', 'en-US')
        if conversation:
            self.open_chat(conversation)
        else:
            chats = self.store.conversations()
            current = next((chat for chat in chats if chat['id'] == self.prefs.get('active')), None)
            self.select(current or (chats[0] if chats else self.store.create('Terminal conversation')))

    def remember_setting(self, key, value):
        with self.store.connect() as db:
            db.execute('INSERT INTO cli_preferences VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                       (key, json.dumps(value)))

    def select(self, conversation):
        self.conversation = conversation['id']
        self.remember_setting('active', self.conversation)
        self.draft = ''

    def open_chat(self, prefix):
        choices = [chat for chat in self.store.conversations() if prefix and chat['id'].startswith(prefix.lower())]
        if len(choices) != 1:
            raise ValueError('Use /chats and enter a unique conversation ID or prefix.')
        self.select(choices[0])

    def settings(self):
        return Personality.parse(self.store.conversation(self.conversation)['settings'])

    def change(self, **updates):
        return self.store.settings(self.conversation, {**self.settings().document(), **updates})

    def check_model(self):
        try:
            return self.comedian.check_model()
        except URLError as exc:
            raise RuntimeError('Local Ollama is unavailable. Run ollama serve in a separate terminal and try again.') from exc

    def set_voice(self, voice):
        self.remember_setting('voice', asdict(voice))
        self.voice = voice
        print(f'Voice: {voice.engine} {voice.identifier}' + (' (online through Microsoft)' if voice.engine == 'edge' else ''))

    def show_voices(self, args):
        engine, _, locale = args.partition(' ')
        for voice in speech.catalog(engine or 'kokoro'):
            if not locale or voice['locale'].lower().startswith(locale.strip().lower()):
                detail = ' · '.join(filter(None, (voice.get('name'), voice.get('locale'), voice.get('suggested_for'))))
                print(f"{voice['id']}{' · ' + detail if detail else ''}{' (needs installation)' if voice.get('available') is False else ''}")

    def speak(self, text, mode, *, voice=None):
        queue = speech.SpeechQueue(voice or self.voice, mode)
        try:
            queue.clips.put(text)
            queue.finish()
        finally:
            queue.cancel()

    def turn(self, text):
        text = prompt_text(text)
        conversation = self.store.conversation(self.conversation)
        settings = Personality.parse(conversation['settings'])
        self.urgent = urgent = mean.crisis_reply(text, self.urgent)
        if urgent:
            print('Figgy: ' + urgent)
            return 0
        settings = Personality.parse({**settings.document(), 'temperature': mean.TEMPERATURE, 'max_tokens': mean.MAX_TOKENS})
        profile = self.check_model()
        turns = conversation['turns']
        latest = next((turn['request']['prompt'] for turn in reversed(turns) if turn['status'] == 'complete'), '')
        memories = self.store.recall(text, latest) if settings.memory else []
        _, context = mean.build(self.comedian, text, turns, memories)
        provenance = {'settings': settings.document(), 'context': context, 'persona_version': PROFILE_VERSION,
                      'persona_hash': PROFILE_HASH, 'model': profile['model'], 'model_revision': profile['digest'],
                      'provider': 'ollama', 'decoding': 'Ollama CPU sampling and output allowance'}
        mode = speech.voice_mode(settings)
        speaker = speech.SpeechQueue(self.voice, mode) if self.autospeak == 'stream' else None
        reply = ''
        metrics = {}
        error = None
        status = 'complete'
        reply_filter = PrivateNameStream()

        def show(delta):
            nonlocal reply
            reply += delta
            print(''.join(c for c in delta if c.isprintable() or c in '\n\t'), end='', flush=True)
            if speaker:
                speaker.feed(delta)

        def stream(delta):
            show(reply_filter.feed(delta))

        print('Figgy: ', end='', flush=True)
        try:
            raw_reply, metrics = generate_local(self.comedian, text, turns, memories, stream)
            show(reply_filter.finish())
            reply = hide_private_name(raw_reply)
        except KeyboardInterrupt:
            status, error = 'stopped', 'Stopped.'
        except (OSError, RuntimeError, ValueError) as exc:
            status, error = 'failed', hide_private_name(str(exc))
        finally:
            if status != 'complete' and speaker:
                speaker.cancel()
            print()
        snapshot = {'id': uuid.uuid4().hex, 'request': {'kind': 'chat', 'conversation_id': self.conversation,
                    'prompt': text, 'provenance': json.dumps(provenance)}, 'status': status, 'error': error,
                    'outputs': {'reply': reply}, 'metrics': {'reply': metrics}}
        try:
            update = self.store.record_chat(snapshot)
        except BaseException:
            if speaker:
                speaker.cancel()
            raise
        if error:
            print(error, file=sys.stderr)
            return 130 if status == 'stopped' else 1
        recalled = len(context['memory_ids'])
        learned = (update or {}).get('learned_count', 0)
        if recalled or learned:
            print(f'Memory · recalled {recalled}, saved {learned}')
        try:
            if speaker:
                speaker.feed('', final=True)
                speaker.finish()
            elif self.autospeak == 'full':
                self.speak(reply, mode)
        except KeyboardInterrupt:
            print('\nPlayback stopped.')
        except (OSError, RuntimeError, ValueError, JobError) as exc:
            print(f'Speech: {exc}', file=sys.stderr)
        finally:
            if speaker:
                speaker.cancel()
        return 0

    def command(self, line):
        cmd, _, args = line[1:].partition(' ')
        args = args.strip()
        match cmd.lower():
            case 'help' | '?':
                print(HELP)
            case 'new':
                self.select(self.store.create(args or 'Terminal conversation'))
                print(f'New chat: {self.conversation[:8]}')
            case 'chats':
                for chat in self.store.conversations():
                    marker = '*' if chat['id'] == self.conversation else ' '
                    print(f"{marker} {chat['id'][:8]}  {chat['title']}")
            case 'open':
                self.open_chat(args)
                print(f'Opened {self.conversation[:8]}. Use /history to see recent turns.')
            case 'history' | 'read' | 'used' | 'continue':
                self.history_command(cmd.lower(), args)
            case 'memory':
                if args:
                    print('Memory on.' if self.change(memory=switch(args))['memory'] else 'Memory off for this chat.')
                else:
                    print(json.dumps({'enabled': self.settings().memory, **self.store.memory_status()}, indent=2))
            case 'memories':
                matches = self.store.recall(args) if args else self.store.memories()
                for memory in matches:
                    source = ' · '.join(filter(None, (memory.get('source_title'), memory.get('source_at'))))
                    print(f"{memory['id']} [{memory['kind']}] {memory['content']}{' · ' + source if source else ''}")
                if not matches:
                    print('No memories found.')
            case 'forget':
                self.store.delete_memory(int(args))
                print('Memory deleted.')
            case 'voices':
                self.show_voices(args)
            case 'voice':
                engine, _, identifier = args.partition(' ')
                self.set_voice(voice_choice(engine, identifier.strip() or None))
            case 'rate':
                rate = None if args == 'default' else number(float(args), 'Rate', .75, 2.5)
                self.set_voice(speech.Voice(self.voice.engine, self.voice.identifier, rate, self.voice.pitch))
            case 'pitch':
                if self.voice.engine != 'edge':
                    raise ValueError('Pitch adjustment is available with Edge voices.')
                pitch = int(number(int(args), 'Pitch', -30, 30))
                self.set_voice(speech.Voice('edge', self.voice.identifier, self.voice.rate, pitch))
            case 'preview' | 'audition':
                voice = self.voice
                if cmd.lower() == 'audition':
                    engine, _, rest = args.partition(' ')
                    identifier, args = quoted_word(rest.strip())
                    voice = voice_choice(engine, identifier or None)
                self.speak(args or speech.VOICE_SAMPLE, speech.voice_mode(self.settings()), voice=voice)
            case 'autospeak':
                if args not in ('off', 'full', 'stream'):
                    raise ValueError('Choose off, full, or stream.')
                self.remember_setting('autospeak', args)
                self.autospeak = args
                print(f'Automatic speech: {args}')
            case 'languages':
                print('\n'.join(speech.languages()) or 'No Windows recognition languages are installed.')
            case 'language':
                supported = {locale.lower(): locale for locale in speech.languages()}
                if args.lower() not in supported:
                    raise ValueError('Choose an installed locale from /languages.')
                self.language = supported[args.lower()]
                self.remember_setting('language', self.language)
                print(f'Dictation: {self.language}')
            case 'mic':
                seconds = int(number(int(args or '10'), 'Initial wait', 1, 60))
                print(f'Listening ({self.language}). Ctrl+C cancels.', flush=True)
                transcript = speech.dictate(self.language, seconds)
                if transcript:
                    self.draft = (self.draft + ' ' + transcript).strip()
                    print(f'Draft: {self.draft}\nUse /send, /draft <edited text>, or /discard.')
                else:
                    print('No speech recognized.')
            case 'draft':
                if args:
                    self.draft = prompt_text(args)
                print(self.draft or 'No draft.')
            case 'send':
                if not self.turn(self.draft):
                    self.draft = ''
            case 'discard':
                self.draft = ''
                print('Draft cleared.')
            case 'status':
                chat = self.store.conversation(self.conversation)
                print(f'{self.comedian.model} · {chat["title"]} ({self.conversation[:8]})\n{self.store.path}')
                print(f'Speech: {self.voice.engine} {self.voice.identifier} · {self.autospeak} · mic {self.language}')
            case 'check':
                print(f'Ollama is reachable and {self.check_model()["model"]} is installed.')
            case _:
                raise ValueError('Unknown command. Use /help for the command list.')

    def history_command(self, command, args):
        turns = self.store.conversation(self.conversation)['turns']
        if command == 'history':
            count = int(number(int(args or '10'), 'Turn count', 1, 100))
            for index, turn in list(enumerate(turns, 1))[-count:]:
                print(f"{index} · You: {turn['request']['prompt']}\n    Figgy [{turn['status']}]: {turn['outputs']['reply']}")
            if not turns:
                print('No turns in this chat.')
            return
        if command == 'used':
            if not turns:
                raise ValueError('No turns in this chat.')
            print(json.dumps({**json.loads(turns[-1]['request']['provenance']),
                              'response_metrics': turns[-1]['metrics']['reply']}, indent=2, ensure_ascii=False))
            return
        completed = [turn for turn in turns if turn['status'] == 'complete']
        if command == 'continue':
            if not completed:
                raise ValueError('There is no completed reply to continue.')
            self.turn(CONTINUE)
            return
        index = int(number(int(args), 'Turn number', 1, len(turns))) if args else None
        turn = turns[index - 1] if index is not None else next((turn for turn in reversed(turns) if turn['outputs']['reply']), None)
        if not turn or not turn['outputs']['reply']:
            raise ValueError('There is no reply to read.')
        settings = Personality.parse(json.loads(turn['request']['provenance'])['settings'])
        self.speak(turn['outputs']['reply'], speech.voice_mode(settings))

    def chat(self):
        print(f'Figgy · {self.comedian.model} · chat {self.conversation[:8]} · /help for commands')
        while True:
            try:
                line = input('\nYou: ').strip()
            except EOFError:
                return
            except KeyboardInterrupt:
                print('\nUse /quit to exit.')
                continue
            if line.lower() in ('/quit', '/exit'):
                return
            try:
                if line.startswith('/') and not line.startswith('//'):
                    self.command(line)
                elif line:
                    self.turn(line.removeprefix('/') if line.startswith('//') else line)
            except KeyboardInterrupt:
                print('\nStopped.')
            except (ValueError, RuntimeError, OSError, JobError) as exc:
                print(f'Figgy: {exc}', file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', type=Path, default=STATE_DIR / 'figgy-cli.sqlite3', help='Private CLI chat and settings database')
    parser.add_argument('--conversation', help='Open a conversation by ID or prefix')
    parser.add_argument('--silent', action='store_true', help='Turn off automatic speech for this run')
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--ask', metavar='TEXT', help='Send one message and exit')
    modes.add_argument('--say', metavar='TEXT', help='Speak a preview without generating a reply')
    args = parser.parse_args()
    if sys.stdout.encoding and hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    try:
        app = FiggyCLI(args.database.expanduser(), args.conversation, silent=args.silent)
        if args.say is not None:
            app.speak(prompt_text(args.say), speech.voice_mode(app.settings()))
        elif args.ask is not None:
            return app.turn(args.ask)
        else:
            app.chat()
    except KeyboardInterrupt:
        return 130
    except (ValueError, RuntimeError, OSError, JobError) as exc:
        print(f'Figgy: {exc}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
