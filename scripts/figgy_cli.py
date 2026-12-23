"""Standalone Figgy companion. Run with Python 3.12+ and a signed-in Codex CLI."""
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
from services.conversations.service import CompanionService
from services.inference.jobs import JobError
from services.inference.runtime import STATE_DIR
from services.inference.work import GenerationOptions, prompt_text
from services.comic import qwen
from services.personality.compose import COMPANION_PERSONA, COMPANION_PROFILE_HASH, PROFILE_VERSION, Personality, number
from services.personality.private_labels import PrivateNameStream, hide_private_name
from services.personality.profiles import PROFILES
from services.providers.codex_companion import MODEL, CodexCompanion
from services.providers.ollama import DEFAULT_MODEL as VILLAIN_MODEL, OllamaRuntime
from services.providers import kokoro_speech
from services.storage.store import Store


HELP = '''Type a message to chat. Ctrl+C stops the active reply, playback, or dictation.

Chats       /new [title]  /chats  /open <id or prefix>  /history [count]
            /continue  /used  /status  /check  /quit
Personality /personas  /persona <id or name>  /blend <id=weight ...|off>
            /intensity <0–1>  /mood <on|off>  /preferences <text|clear>
            /variation <0–1.2>  /tokens <16–4096> (Luna prompt guidance)
Memory      /memory [on|off]  /memories [search]  /forget <id>
Speech      /voices <kokoro|edge|system> [locale]  /voice <source> [id]
            /rate <0.75–2.5|default>  /pitch <-30–30> (Edge only)
            /preview [text]  /audition <source> <id> [text]
            /read [turn number]  /autospeak <off|full|stream>
Microphone  /languages  /language <locale>  /mic [seconds] (Windows)
            /draft [edited text]  /send  /discard

The Dark Comedian and the standalone Villain use local Ollama. Other selections use Codex Luna.
Settings save automatically. Use // to start a chat message with a slash.'''
CONTINUE = 'Continue your previous reply from exactly where it stopped. Do not repeat the existing text.'
VILLAIN = 'homelander'
COMEDIAN = 'dark_comedian'
VOICE_DEFAULTS = {'kokoro': 'auto', 'edge': 'en-GB-RyanNeural', 'system': 'default'}
PERSONA_NAMES = {COMPANION_PERSONA: 'Companion', **{key: profile.name for key, profile in PROFILES.items()}}


def persona_id(text):
    key = text.lower().replace('-', ' ').replace('_', ' ')
    for identifier, name in PERSONA_NAMES.items():
        if key in (identifier.replace('_', ' '), name.lower().replace('-', ' ').removeprefix('the '),
                   name.lower().replace('-', ' ')):
            return identifier
    raise ValueError('Choose a personality from /personas.')


def switch(value):
    if value not in ('on', 'off'):
        raise ValueError('Choose on or off.')
    return value == 'on'


def voice_choice(engine, identifier=None):
    return speech.Voice(engine, identifier or VOICE_DEFAULTS.get(engine, '')).validated()


def uses_villain(settings):
    if settings.fusion:
        return settings.fusion == ((VILLAIN, 1.),)
    return settings.persona == VILLAIN


def uses_comedian(settings):
    return settings.fusion == ((COMEDIAN, 1.),) if settings.fusion else settings.persona == COMEDIAN


def route_label(settings):
    if uses_comedian(settings):
        return f'{qwen.model_name()} via local Ollama (CPU)'
    return f'{VILLAIN_MODEL} via local Ollama (CPU)' if uses_villain(settings) else f'{MODEL} via Codex'


def is_local_turn(turn):
    return json.loads(turn['request']['provenance']).get('provider') == 'ollama'


def generate_local(runtime, messages, settings, show, comedian=None):
    updates = SimpleQueue()
    cancel = Event()
    options = GenerationOptions(settings.temperature, context_window=runtime.companion_context)

    def generate():
        try:
            if comedian:
                updates.put(qwen.answer(runtime, *comedian, cancel, updates.put, tools=False, options=options)[2])
                return
            updates.put(runtime.generate(messages, 0, settings.max_tokens, cancel, updates.put, options=options))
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
                    raise RuntimeError('Qwen returned an empty reply. Try a larger /tokens allowance.')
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
        self.provider = CodexCompanion()
        self.villain = None
        self.comedian = None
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

    def check_villain(self):
        if self.villain is None:
            self.villain = OllamaRuntime(model=VILLAIN_MODEL, cpu_only=True)
        try:
            return self.villain.check_model()
        except URLError as exc:
            raise RuntimeError('Local Ollama is unavailable. Run ollama serve in a separate terminal and retry the Villain.') from exc

    def check_comedian(self):
        self.comedian = self.comedian or qwen.runtime()
        try:
            return self.comedian.check_model()
        except URLError as exc:
            raise RuntimeError('Local Ollama is unavailable. Run ollama serve in a separate terminal and retry the Dark Comedian.') from exc

    def cloud_memories(self, memories):
        # A local Villain exchange can also reach recall through a memory sourced from it.
        sources = {memory['source_turn'] for memory in memories if memory.get('source_turn')}
        if not sources:
            return memories
        slots = ','.join('?' for _ in sources)
        with self.store.connect() as db:
            local_sources = {row['id'] for row in db.execute(f'SELECT id,snapshot FROM turns WHERE id IN ({slots})', tuple(sources))
                             if is_local_turn(json.loads(row['snapshot']))}
        return [memory for memory in memories if memory['source_turn'] not in local_sources]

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
        comedian = uses_comedian(settings)
        local = comedian or uses_villain(settings)
        self.urgent = urgent = qwen.crisis_reply(text, self.urgent) if comedian else None
        if urgent:
            print('Figgy: ' + urgent)
            return 0
        if comedian:
            settings = Personality.parse({**settings.document(), 'temperature': qwen.TEMPERATURE, 'max_tokens': qwen.MAX_TOKENS})
        profile = self.check_comedian() if comedian else self.check_villain() if local else None
        runtime = self.comedian if comedian else self.villain if local else self.provider
        turns = conversation['turns'] if local else [turn for turn in conversation['turns'] if not is_local_turn(turn)]
        latest = next((turn['request']['prompt'] for turn in reversed(turns) if turn['status'] == 'complete'), '')
        memories = self.store.recall(text, latest) if settings.memory else []
        if not local:
            memories = self.cloud_memories(memories)
        instruction = ('Reply directly as Figgy. Output only the companion reply. Do not call tools or inspect the computer. '
                       'Use short sentences and periods for clear audible pauses. Use commas for lighter pauses. Avoid em dashes in spoken prose.')
        if not local:
            variation = ('Be especially direct and predictable.' if settings.temperature < .35 else
                         'Allow more playful phrasing when it fits.' if settings.temperature >= .85 else 'Use natural conversational phrasing.')
            instruction += f' Keep the reply within roughly {settings.max_tokens} tokens. {variation}'
        if comedian:
            messages, context = qwen.build(runtime, text, turns, memories)
            mood = 'neutral'
        else:
            messages, mood, context = CompanionService(runtime, None, self.store).context(
                text, settings, turns, memories, companion=True, system_suffix=instruction)
        provenance = {'settings': settings.document(), 'context': context, 'mood': mood,
                      'persona_version': PROFILE_VERSION, 'persona_hash': COMPANION_PROFILE_HASH,
                      'model': profile['model'] if local else MODEL, 'provider': 'ollama' if local else 'codex',
                      'decoding': 'Ollama CPU sampling and output allowance' if local else 'Luna with no reasoning; variation and length are prompt guidance'}
        if local:
            provenance['model_revision'] = profile['digest']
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
            if local:
                raw_reply, metrics = generate_local(runtime, messages, settings, stream, (text, turns, memories) if comedian else None)
            else:
                with self.provider.connect() as connection:
                    raw_reply, metrics = connection.generate(messages, stream)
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
            case 'personas' | 'characters':
                for key, name in PERSONA_NAMES.items():
                    print(f'{key:<18} {name}')
            case 'persona' | 'character':
                if args:
                    settings = self.change(persona=persona_id(args), fusion={})
                    print(PERSONA_NAMES[settings['persona']])
                else:
                    print(json.dumps(self.settings().document(), indent=2, ensure_ascii=False))
            case 'blend':
                weights = {} if args == 'off' else {persona_id(key): float(weight) for key, weight in
                          (argument.split('=', 1) for argument in args.split())}
                if COMPANION_PERSONA in weights:
                    raise ValueError('Choose character IDs from /personas when blending.')
                print(self.change(fusion=weights)['fusion'] or 'Blend cleared.')
            case 'intensity' | 'variation' | 'tokens' | 'mood' | 'preferences':
                key, value = {'intensity': ('intensity', float), 'variation': ('temperature', float),
                              'tokens': ('max_tokens', int), 'mood': ('mood', switch),
                              'preferences': ('preferences', lambda text: '' if text == 'clear' else text)}[cmd.lower()]
                print(f'{cmd} saved: {self.change(**{key: value(args)})[key]}')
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
                route = route_label(Personality.parse(chat['settings']))
                print(f'{route} · {chat["title"]} ({self.conversation[:8]})\n{self.store.path}')
                print(f'Speech: {self.voice.engine} {self.voice.identifier} · {self.autospeak} · mic {self.language}')
            case 'check':
                if uses_comedian(self.settings()) or uses_villain(self.settings()):
                    profile = self.check_comedian() if uses_comedian(self.settings()) else self.check_villain()
                    print(f'Ollama is reachable and {profile["model"]} is installed.')
                else:
                    with self.provider.connect():
                        print(f'Codex is signed in with ChatGPT. Figgy requests {MODEL}.')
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
            if is_local_turn(completed[-1]) and not (uses_villain(self.settings()) or uses_comedian(self.settings())):
                raise ValueError('Switch back to the local personality to continue its last reply.')
            self.turn(CONTINUE)
            return
        index = int(number(int(args), 'Turn number', 1, len(turns))) if args else None
        turn = turns[index - 1] if index is not None else next((turn for turn in reversed(turns) if turn['outputs']['reply']), None)
        if not turn or not turn['outputs']['reply']:
            raise ValueError('There is no reply to read.')
        settings = Personality.parse(json.loads(turn['request']['provenance'])['settings'])
        self.speak(turn['outputs']['reply'], speech.voice_mode(settings))

    def chat(self):
        print(f'Figgy · {route_label(self.settings())} · chat {self.conversation[:8]} · /help for commands')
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
    modes.add_argument('--say', metavar='TEXT', help='Speak a preview without calling Codex')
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
