import React, { forwardRef, useCallback, useEffect, useImperativeHandle, useRef, useState } from 'react';
import { speechChunks, speechPortion } from './speech';

type RecognitionEvent = { results: ArrayLike<{ isFinal: boolean; 0: { transcript: string } }> };
type Recognition = {
  lang: string; continuous: boolean; interimResults: boolean; processLocally?: boolean;
  onresult: ((event: RecognitionEvent) => void) | null;
  onerror: ((event: { error: string }) => void) | null;
  onend: (() => void) | null; start(): void; stop(): void; abort(): void;
};
type RecognitionConstructor = {
  new(): Recognition;
  available?: (options: { langs: string[]; processLocally: boolean }) => Promise<string>;
  install?: (options: { langs: string[] }) => Promise<boolean>;
};
type SpeechWindow = Window & { SpeechRecognition?: RecognitionConstructor; webkitSpeechRecognition?: RecognitionConstructor };
type ReplyEngine = 'kokoro' | 'edge';
type Output = 'browser' | ReplyEngine;
type EdgeVoice = { id: string; name: string; locale: string; suggested_for: string | null };
type LocalVoice = { id: string; name: string; locale: string; rate: number; available: boolean };
type VoiceSettings = { autoRead: boolean; language: string; mode: 'browser' | 'local'; voiceURI: string; rate: number; companionRate: number; onlineVoices: boolean;
  output: Output; edgeVoice: string; pitch: number; replyEngine: ReplyEngine; waitForReply: boolean; modeRates: Record<string, number> };
type AudioResult = { blob: Blob } | { error: Error };
type AudioRequest = { controller: AbortController; engine: ReplyEngine; rate: number; result: Promise<AudioResult>; player?: HTMLAudioElement; url?: string };
type QueuedSpeech = { text: string; persona: string; preview?: true; audio?: AudioRequest };
const LOCAL_CLIP_CHARS = 4000;
const VOICE_SETTINGS_KEY = 'figgy.voice.v4';
const MODE_SAMPLES: Record<string, string> = {
  companion: "Hey, it's Figgy. I've got two theories about why today felt so long. One is philosophical. The other involves the kettle.",
  existentialist: 'Maybe a life is made of small things. A warm cup in your hands. Someone who remembers how you take your tea.',
  dark_comedian: 'I love a fresh start. The last one went brilliantly, right up until I got involved.',
  first_principles: 'Start with what we know. Cut the assumptions. Now, what is the simplest test that could prove us wrong?',
  ted_mosby: 'What if it actually works out? I know it sounds ridiculous, but just imagine how good that would feel.',
  homelander: 'Wonderful! Everything went according to plan. I might even thank the people who said it was impossible.',
};
const PACE_PRESETS = [[.9, 'Relaxed'], [1, 'Steady'], [1.25, 'Conversational'], [1.5, 'Brisk'], [1.8, 'Quick'], [2, 'Rapid']] as const;
export type VoiceController = { read(text: string, persona: string): void; stop(): void };
type Props = {
  conversationId: string | null; persona: string; draft: string; onDraftChange(value: string): void;
  disabled: boolean; onListeningChange(value: boolean): void; onCanSpeakChange(value: boolean): void;
  reply: { id: string; text: string; status: string; persona: string } | null;
  onInterrupt?(): void;
};

function savedSettings(): VoiceSettings {
  const defaults: VoiceSettings = { autoRead: false, language: 'en-IN', mode: 'browser', voiceURI: '', rate: 1.5, companionRate: 1, onlineVoices: false,
    output: 'browser', edgeVoice: 'en-GB-RyanNeural', pitch: 0, replyEngine: 'kokoro', waitForReply: true, modeRates: {} };
  try {
    const current = localStorage.getItem(VOICE_SETTINGS_KEY);
    const previous = localStorage.getItem('figgy.voice.v3');
    const saved = current || previous || localStorage.getItem('figgy.voice.v2');
    const value = JSON.parse(saved || localStorage.getItem('figgy.voice.v1') || '{}');
    return { autoRead: value.autoRead === true, language: ['en-IN', 'en-US', 'en-GB', 'hi-IN'].includes(value.language) ? value.language : defaults.language,
      mode: value.mode === 'local' ? 'local' : 'browser', voiceURI: typeof value.voiceURI === 'string' ? value.voiceURI : '',
      rate: typeof value.rate === 'number' && value.rate >= .75 && value.rate <= 2.5 ? (saved ? value.rate : Math.max(1.5, value.rate)) : 1.5,
      companionRate: current && typeof value.companionRate === 'number' && value.companionRate >= .75 && value.companionRate <= 2.5 ? value.companionRate : defaults.companionRate,
      modeRates: current ? Object.fromEntries(Object.keys(MODE_SAMPLES).flatMap(persona => {
        const rate = value.modeRates?.[persona];
        return typeof rate === 'number' && rate >= .75 && rate <= 2.5 ? [[persona, rate]] : [];
      })) : {},
      onlineVoices: value.onlineVoices === true,
      output: location.protocol !== 'file:' && (value.output === 'edge' || value.output === 'kokoro' || value.output === 'piper')
        ? value.output === 'piper' ? 'kokoro' : value.output : 'browser',
      edgeVoice: typeof value.edgeVoice === 'string' ? value.edgeVoice : defaults.edgeVoice,
      replyEngine: (current || previous) && value.replyEngine === 'edge' ? 'edge' : 'kokoro',
      waitForReply: value.waitForReply !== false,
      pitch: Number.isInteger(value.pitch) && Math.abs(value.pitch) <= 30 ? value.pitch : 0 };
  } catch { return defaults; }
}

function SpeedPresets({ rate, setRate, label }: { rate: number; setRate(rate: number): void; label: string }) {
  return <div className="speed-presets" aria-label={label}>{PACE_PRESETS.map(([value, name]) =>
    <button type="button" key={value} aria-pressed={rate === value} onClick={() => setRate(value)}>{name} · {value}×</button>
  )}</div>;
}

function prepareAudio(clip: QueuedSpeech, engine: ReplyEngine, rate: number, preview?: { voice: string; pitch: number }): AudioRequest {
  if (clip.audio?.rate === rate && clip.audio.engine === engine) return clip.audio;
  clip.audio?.controller.abort();
  const controller = new AbortController();
  const result = fetch(engine === 'kokoro' ? '/api/v2/voice/local' : '/api/v2/voice/synthesize', {
    method: 'POST', signal: controller.signal, headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ text: clip.text, rate, ...(engine === 'kokoro' ? { persona: clip.persona } : preview) }),
  }).then(async response => {
    if (!response.ok) throw new Error((await response.json()).error || 'The speech engine is unavailable.');
    return { blob: await response.blob() };
  }).catch((error: Error) => ({ error }));
  clip.audio = { controller, engine, rate, result };
  return clip.audio;
}

export const VoiceControls = forwardRef<VoiceController, Props>(function VoiceControls(
  { conversationId, persona, draft, onDraftChange, disabled, onListeningChange, onCanSpeakChange, reply, onInterrupt }, ref) {
  const [settings, setSettings] = useState(savedSettings);
  const [voices, setVoices] = useState<SpeechSynthesisVoice[]>([]);
  const [edgeVoices, setEdgeVoices] = useState<EdgeVoice[]>([]);
  const [localVoiceAvailable, setLocalVoiceAvailable] = useState<boolean | null>(null);
  const [localVoices, setLocalVoices] = useState<Record<string, LocalVoice>>({});
  const [catalogError, setCatalogError] = useState('');
  const [catalogAttempt, setCatalogAttempt] = useState(0);
  const [localeFilter, setLocaleFilter] = useState('');
  const [sample, setSample] = useState('');
  const [listening, setListening] = useState(false);
  const [speaking, setSpeaking] = useState(false);
  const [status, setStatus] = useState('');
  const [installing, setInstalling] = useState(false);
  const recognition = useRef<Recognition | null>(null);
  const playback = useRef(0);
  const currentUtterance = useRef<SpeechSynthesisUtterance | null>(null);
  const currentAudio = useRef<AudioRequest | null>(null);
  const queue = useRef<QueuedSpeech[]>([]);
  const stream = useRef<{ id: string | null; offset: number; blocked: boolean }>({ id: null, offset: 0, blocked: false });
  const playbackOwner = useRef<'manual' | 'auto'>('manual');
  const pump = useRef<() => void>(() => {});
  const starting = useRef(false);
  const epoch = useRef(0);
  const Constructor = (window as SpeechWindow).SpeechRecognition || (window as SpeechWindow).webkitSpeechRecognition;
  const synthesis = window.speechSynthesis;
  const availableVoices = voices.filter(voice => settings.onlineVoices || voice.localService);
  const selectedVoice = availableVoices.find(voice => voice.voiceURI === settings.voiceURI)
    || availableVoices.find(voice => voice.lang === settings.language) || availableVoices.find(voice => voice.lang.startsWith('en')) || availableVoices[0];
  const edge = settings.output === 'edge';
  const localPreview = settings.output === 'kokoro';
  const localReplies = settings.replyEngine === 'kokoro';
  const modeVoice = localVoices[persona];
  const modeVoiceName = modeVoice?.name ?? (persona === 'companion' ? 'Heart' : 'Mode voice');
  const modeVoiceAvailable = modeVoice?.available ?? (persona === 'companion' && localVoiceAvailable === true);
  const localRate = (mode: string) => mode === 'companion' ? settings.companionRate : settings.modeRates[mode] ?? localVoices[mode]?.rate ?? 1;
  const modeRate = localRate(persona);
  const previewRate = localPreview ? modeRate : settings.rate;
  const serverPage = location.protocol !== 'file:';
  const shownEdgeVoices = edgeVoices.filter(voice => !localeFilter || voice.locale === localeFilter);
  const selectedEdgeVoice = edgeVoices.find(voice => voice.id === settings.edgeVoice) || edgeVoices[0];
  const canPreview = localPreview ? modeVoiceAvailable : edge ? Boolean(selectedEdgeVoice) : Boolean(synthesis && selectedVoice);
  const canSpeakReplies = serverPage && (settings.replyEngine === 'edge' || localVoiceAvailable === true || Object.values(localVoices).some(voice => voice.available));
  const config = { output: settings.output, replyEngine: settings.replyEngine, voice: selectedVoice, edgeVoice: selectedEdgeVoice,
    canPreview, localRate, rate: settings.rate, pitch: settings.pitch };
  const speechConfig = useRef(config);
  speechConfig.current = config;

  useEffect(() => { try { localStorage.setItem(VOICE_SETTINGS_KEY, JSON.stringify(settings)); } catch { /* Text chat works without storage. */ } }, [settings]);
  useEffect(() => {
    if (!synthesis) return;
    const update = () => setVoices(synthesis.getVoices());
    update(); synthesis.addEventListener('voiceschanged', update);
    return () => synthesis.removeEventListener('voiceschanged', update);
  }, [synthesis]);
  useEffect(() => { onCanSpeakChange(canSpeakReplies); }, [canSpeakReplies, onCanSpeakChange]);
  useEffect(() => {
    if (!serverPage) return;
    const controller = new AbortController();
    void fetch('/api/v2/voice/local', { signal: controller.signal }).then(async response => {
      const result = response.ok ? await response.json() : null;
      if (!controller.signal.aborted) {
        setLocalVoiceAvailable(result?.available === true);
        setLocalVoices(result?.voices ?? {});
      }
    }).catch(() => { if (!controller.signal.aborted) setLocalVoiceAvailable(false); });
    return () => controller.abort();
  }, [serverPage]);
  useEffect(() => {
    if (!edge || edgeVoices.length) return;
    const controller = new AbortController();
    setCatalogError('');
    void fetch('/api/v2/voice/options', { signal: controller.signal }).then(async response => {
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || 'The Microsoft voice list is unavailable.');
      if (!result.voices?.length) throw new Error('Microsoft returned no voices.');
      if (!controller.signal.aborted) setEdgeVoices(result.voices);
    }).catch(error => {
      if (!controller.signal.aborted) setCatalogError(error.message || 'The Microsoft voice list is unavailable.');
    });
    return () => controller.abort();
  }, [edge, edgeVoices.length, catalogAttempt]);

  const releaseAudio = useCallback(() => {
    const active = currentAudio.current;
    currentAudio.current = null;
    if (!active) return;
    active.controller.abort();
    if (active.player) {
      active.player.onended = null; active.player.onerror = null;
      active.player.pause();
    }
    if (active.url) URL.revokeObjectURL(active.url);
  }, []);

  const stopAudio = useCallback(() => {
    playback.current++;
    for (const clip of queue.current) clip.audio?.controller.abort();
    queue.current = []; currentUtterance.current = null;
    releaseAudio(); synthesis?.cancel(); setSpeaking(false);
  }, [releaseAudio, synthesis]);
  const stop = useCallback(() => {
    epoch.current++; starting.current = false;
    const active = recognition.current;
    recognition.current = null;
    if (active) { active.onend = null; active.onresult = null; active.onerror = null; active.abort(); }
    setListening(false); onListeningChange(false);
    stream.current.blocked = true;
    stopAudio();
  }, [stopAudio, onListeningChange]);

  pump.current = () => {
    const config = speechConfig.current;
    const rateFor = (clip: QueuedSpeech, engine: Output) => engine === 'kokoro' ? config.localRate(clip.persona) : config.rate;
    const clip = queue.current[0];
    if (currentUtterance.current || !clip) return;
    if (currentAudio.current) {
      // Keep just one reply clip in flight ahead of playback.
      if (!clip.preview) prepareAudio(clip, config.replyEngine, rateFor(clip, config.replyEngine));
      return;
    }
    queue.current.shift();
    const { text, preview } = clip;
    const token = playback.current;
    const finished = () => {
      if (playback.current !== token) return;
      currentUtterance.current = null; releaseAudio();
      if (queue.current.length) pump.current();
      else { setSpeaking(false); setStatus(''); }
    };
    const failed = (message: string) => {
      if (playback.current !== token) return;
      stream.current.blocked = true; stopAudio(); setStatus(message);
    };
    setSpeaking(true);
    const engine = preview ? config.output : config.replyEngine;
    if (engine !== 'browser') {
      const options = preview && engine === 'edge' && config.edgeVoice ? { voice: config.edgeVoice.id, pitch: config.pitch } : undefined;
      const active = prepareAudio(clip, engine, rateFor(clip, engine), options);
      currentAudio.current = active;
      setStatus(engine === 'kokoro' ? 'Generating local speech…' : 'Generating Microsoft Edge audio…');
      const next = queue.current[0];
      if (next && !next.preview) prepareAudio(next, config.replyEngine, rateFor(next, config.replyEngine));
      void active.result.then(async result => {
        if (currentAudio.current !== active) return;
        if ('error' in result) throw result.error;
        active.url = URL.createObjectURL(result.blob);
        const player = new Audio(active.url);
        active.player = player;
        player.onended = finished;
        player.onerror = () => failed('The browser could not play the synthesized audio.');
        await player.play();
        if (currentAudio.current === active) setStatus('Speaking. You can interrupt with the microphone or Stop voice.');
      }).catch(error => {
        if (currentAudio.current !== active) return;
        failed(error.name === 'NotAllowedError'
          ? 'The browser blocked audio playback. Use Preview voice or Read aloud to start it.'
          : error.message || 'The speech engine is unavailable.');
      });
    } else if (synthesis && config.voice) {
      const utterance = new SpeechSynthesisUtterance(text);
      utterance.voice = config.voice; utterance.lang = config.voice.lang; utterance.rate = config.rate;
      currentUtterance.current = utterance;
      setStatus('Speaking. You can interrupt with the microphone or Stop voice.');
      utterance.onend = finished;
      utterance.onerror = event => failed(`Speech playback stopped: ${event.error}.`);
      synthesis.speak(utterance);
    }
  };

  const enqueue = useCallback((text: string, mode: string, fullReply = false) => {
    const limit = fullReply && speechConfig.current.replyEngine === 'kokoro' ? LOCAL_CLIP_CHARS : undefined;
    queue.current.push(...speechChunks(text, limit).map(chunk => ({ text: chunk, persona: mode })));
    pump.current();
  }, []);

  const read = useCallback((text: string, mode: string, preview = false) => {
    stop();
    if (preview ? !speechConfig.current.canPreview : !canSpeakReplies) {
      setStatus(preview ? 'No preview voice is available from the selected source.' : 'The selected reply voice is unavailable.');
      return;
    }
    playbackOwner.current = 'manual';
    if (preview) {
      queue.current.push(...speechChunks(text).map<QueuedSpeech>(chunk => ({ text: chunk, persona: mode, preview: true })));
      pump.current();
    } else enqueue(text, mode, true);
  }, [canSpeakReplies, stop, enqueue]);
  useImperativeHandle(ref, () => ({ read, stop }), [read, stop]);

  useEffect(() => {
    stop();
    stream.current = { id: reply?.id || null, offset: reply?.status === 'complete' ? reply.text.length : 0, blocked: reply?.status === 'complete' };
    return stop;
    // A conversation change must release microphone/audio even while workspaces stay mounted.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [conversationId, stop]);
  useEffect(() => {
    if (!reply) return;
    if (stream.current.id !== reply.id) {
      if (playbackOwner.current === 'auto') stopAudio();
      stream.current = { id: reply.id, offset: 0, blocked: false };
    }
    if (reply.status === 'failed' || reply.status === 'stopped' || reply.status === 'stopping') {
      stream.current.blocked = true;
      if (playbackOwner.current === 'auto') stopAudio();
      return;
    }
    if (!settings.autoRead) {
      if (playbackOwner.current === 'auto') stopAudio();
      if (reply.status === 'complete') stream.current.blocked = true;
      return;
    }
    if (stream.current.blocked || !canSpeakReplies || listening) return;
    if (settings.waitForReply && reply.status !== 'complete') return;
    let portion;
    while ((portion = speechPortion(reply.text || '', stream.current.offset, reply.status === 'complete'))) {
      stream.current.offset = portion.end; playbackOwner.current = 'auto'; enqueue(portion.text, reply.persona, settings.waitForReply);
    }
    if (reply.status === 'complete') stream.current.blocked = true;
  }, [reply, settings.autoRead, settings.waitForReply, canSpeakReplies, listening, enqueue, stopAudio]);

  async function dictate() {
    if (!Constructor || disabled || starting.current) return;
    if (recognition.current) { recognition.current.stop(); return; }
    stop(); onInterrupt?.(); starting.current = true;
    const token = epoch.current;
    try {
      if (settings.mode === 'local') {
        if (!Constructor.available) { setStatus('On-device dictation is unavailable in this browser. Choose Browser service or use typing.'); return; }
        const available = await Constructor.available({ langs: [settings.language], processLocally: true });
        if (token !== epoch.current) return;
        if (available !== 'available') { setStatus('The on-device language pack is not installed. Install it below or choose Browser service.'); return; }
      }
      const session = new Constructor();
      session.lang = settings.language; session.continuous = true; session.interimResults = true;
      if (settings.mode === 'local') session.processLocally = true;
      const initial = draft.trim();
      session.onresult = event => {
        if (recognition.current !== session) return;
        const transcript = Array.from(event.results).map(result => result[0].transcript).join(' ').trim();
        onDraftChange([initial, transcript].filter(Boolean).join(' '));
      };
      session.onerror = event => {
        if (recognition.current !== session) return;
        const explanation: Record<string, string> = {
          'not-allowed': 'Microphone access was denied. Allow it in the browser site settings, then try again.',
          'audio-capture': 'No working microphone was found. Check your input device.',
          network: 'The browser speech service could not connect. Try on-device mode or type instead.',
          'no-speech': 'No speech was detected. Try the microphone again.',
          'language-not-supported': 'This dictation language is unavailable. Choose another language or mode.',
        };
        setStatus(explanation[event.error] || `Dictation stopped: ${event.error}.`);
      };
      session.onend = () => {
        if (recognition.current !== session) return;
        recognition.current = null; setListening(false); onListeningChange(false);
        setStatus(previous => previous.startsWith('Listening.') ? 'Dictation finished. Review your message, then send it.' : previous);
      };
      recognition.current = session;
      session.start(); setListening(true); onListeningChange(true); setStatus('Listening. Stop dictation to review and send your message.');
    } catch (error) {
      recognition.current = null; setListening(false); onListeningChange(false);
      setStatus(error instanceof Error ? error.message : 'Could not start dictation.');
    } finally { starting.current = false; }
  }

  async function installLanguage() {
    if (!Constructor?.install) { setStatus('This browser cannot install on-device speech packs.'); return; }
    setInstalling(true);
    try {
      const installed = await Constructor.install({ langs: [settings.language] });
      setStatus(installed ? 'Language pack installed. You can now dictate on device.' : 'The language pack could not be installed.');
    } catch { setStatus('The language pack could not be installed.'); }
    finally { setInstalling(false); }
  }

  const voiceLocale = edge ? selectedEdgeVoice?.locale : selectedVoice?.lang;
  const defaultSample = voiceLocale?.startsWith('hi')
    ? 'नमस्ते, मैं फ़िगी हूँ। आज हम किस बारे में बात करें?'
    : "Hey, I'm Figgy. I've got two theories, and one of them involves the toaster.";
  const setModeRate = (rate: number) => setSettings(previous => persona === 'companion'
    ? { ...previous, companionRate: rate }
    : { ...previous, modeRates: { ...previous.modeRates, [persona]: rate } });
  const setPreviewRate = (rate: number) => localPreview ? setModeRate(rate) : setSettings(previous => ({ ...previous, rate }));

  return <section className="voice-controls" aria-label="Voice controls">
    <div className="voice-actions">
      <button type="button" className="button secondary" disabled={!Constructor || disabled || installing} aria-pressed={listening} onClick={dictate}>{listening ? 'Stop dictation' : 'Use microphone'}</button>
      <button type="button" className="button secondary" disabled={!speaking && !listening && !(settings.autoRead && reply?.status.startsWith('running') && !stream.current.blocked)} onClick={() => { stop(); setStatus('Voice stopped.'); }}>Stop voice</button>
      <label className="check-field"><input type="checkbox" checked={settings.autoRead} disabled={!canSpeakReplies} onChange={event => setSettings(previous => ({ ...previous, autoRead: event.target.checked }))}/> Speak replies automatically</label>
      {settings.autoRead && <label className="check-field"><input type="checkbox" checked={settings.waitForReply} onChange={event => setSettings(previous => ({ ...previous, waitForReply: event.target.checked }))}/> Wait for full reply</label>}
    </div>
    <div className="voice-provider">
      <label>Reply voice<select aria-label="Reply voice" value={settings.replyEngine} disabled={!serverPage} onChange={event => {
        const replyEngine = event.target.value as ReplyEngine;
        stream.current.blocked = true;
        stopAudio(); setStatus('');
        setSettings(previous => ({ ...previous, replyEngine }));
      }}><option value="kokoro">{modeVoiceName} · {modeVoice?.locale || 'English'} (local Kokoro-82M)</option><option value="edge">Ryan · UK English (Microsoft online)</option></select></label>
      {localReplies && <>
        <label>{modeVoiceName} pace · {modeRate.toFixed(2)}×<input aria-label={`${modeVoiceName} pace`} aria-valuetext={`${modeRate.toFixed(2)} times normal speed`} type="range" min=".75" max="2.5" step=".05" value={modeRate} onChange={event => setModeRate(+event.target.value)}/></label>
        <button type="button" className="button secondary" disabled={!modeVoiceAvailable} onClick={() => read(MODE_SAMPLES[persona] || MODE_SAMPLES.companion, persona)}>Hear {modeVoiceName}</button>
      </>}
    </div>
    {localReplies && <SpeedPresets rate={modeRate} setRate={setModeRate} label={`${modeVoiceName} pace presets`}/>}
    <p>{settings.replyEngine === 'edge'
      ? 'Microsoft receives the text of spoken replies.'
      : localVoiceAvailable !== null && !modeVoiceAvailable
        ? 'This mode voice is unavailable. Install Kokoro-82M using the voice setup guide.'
        : 'Kokoro-82M generates spoken replies on this computer.'}</p>
    <div className="voice-provider">
      <label>Preview source<select aria-label="Preview source" value={settings.output} onChange={event => {
        const output = event.target.value as Output;
        setSettings(previous => ({ ...previous, output }));
      }}><option value="browser">Browser voices</option><option value="kokoro" disabled={!modeVoiceAvailable}>Local Kokoro-82M voice</option><option value="edge" disabled={!serverPage}>Microsoft Edge neural voices (online)</option></select></label>
      {edge && !!edgeVoices.length && <label>Voice locale<select aria-label="Voice locale" value={localeFilter} onChange={event => setLocaleFilter(event.target.value)}>
        <option value="">All locales</option>
        {[...new Set(edgeVoices.map(voice => voice.locale))].map(locale => <option key={locale}>{locale}</option>)}
      </select></label>}
    </div>
    <div className="voice-choices">
      <label>Preview voice<select aria-label="Preview voice" value={(localPreview ? persona : edge ? selectedEdgeVoice?.id : selectedVoice?.voiceURI) || ''} disabled={!canPreview || localPreview} onChange={event => {
        const value = event.target.value;
        setSettings(previous => edge ? { ...previous, edgeVoice: value } : { ...previous, voiceURI: value });
      }}>
        {localPreview ? <option value={persona}>{modeVoiceName} · {modeVoice?.locale || 'English'} · {modeVoice?.id || 'Kokoro-82M'}</option> : edge ? <>
          {!edgeVoices.length && <option value="">{catalogError ? 'Voice list unavailable' : 'Loading voices…'}</option>}
          {selectedEdgeVoice && localeFilter && selectedEdgeVoice.locale !== localeFilter && <optgroup label="Current voice">
            <option value={selectedEdgeVoice.id}>{selectedEdgeVoice.name} · {selectedEdgeVoice.locale}</option>
          </optgroup>}
          <optgroup label="Original Figgy picks">{shownEdgeVoices.filter(voice => voice.suggested_for).map(voice => <option key={voice.id} value={voice.id}>{voice.name} · {voice.locale} · {voice.suggested_for}</option>)}</optgroup>
          <optgroup label="Microsoft Edge catalog">{shownEdgeVoices.filter(voice => !voice.suggested_for).map(voice => <option key={voice.id} value={voice.id}>{voice.name} · {voice.locale}</option>)}</optgroup>
        </> : <>
          {!availableVoices.length && <option value="">No voice available</option>}
          <optgroup label="On-device voices">{availableVoices.filter(voice => voice.localService).map(voice => <option key={voice.voiceURI} value={voice.voiceURI}>{voice.name} · {voice.lang}</option>)}</optgroup>
          {settings.onlineVoices && <optgroup label="Browser online voices">{availableVoices.filter(voice => !voice.localService).map(voice => <option key={voice.voiceURI} value={voice.voiceURI}>{voice.name} · {voice.lang} · online</option>)}</optgroup>}
        </>}
      </select></label>
      {!(localReplies && localPreview) && <label>Speaking speed · {previewRate.toFixed(2)}×<input aria-label="Speaking speed" type="range" min=".75" max="2.5" step=".05" value={previewRate} onChange={event => setPreviewRate(+event.target.value)}/></label>}
      {edge && <label>Preview pitch · {settings.pitch > 0 ? '+' : ''}{settings.pitch} Hz<input aria-label="Preview pitch" type="range" min="-30" max="30" step="5" value={settings.pitch} onChange={event => setSettings(previous => ({ ...previous, pitch: +event.target.value }))}/></label>}
    </div>
    {!(localReplies && localPreview) && <SpeedPresets rate={previewRate} setRate={setPreviewRate} label="Speaking speed presets"/>}
    {localPreview ? <p className="voice-output-privacy">{canPreview ? 'Kokoro-82M synthesizes these previews on this computer.' : 'The local Kokoro-82M voice is unavailable.'}</p> : edge ? <p className="voice-output-privacy">Microsoft synthesizes these previews online. {edgeVoices.length > 0 && `${shownEdgeVoices.length} voices shown out of ${edgeVoices.length}.`}</p> : <>
      <label className="check-field"><input type="checkbox" aria-label="Include online voices" checked={settings.onlineVoices} onChange={event => setSettings(previous => ({ ...previous, onlineVoices: event.target.checked }))}/> Include browser online voices</label>
      <p className="voice-output-privacy">{availableVoices.length} voices available here. {selectedVoice && !selectedVoice.localService ? 'This online voice may send preview text to the browser provider.' : 'On-device voices keep preview text on this device.'}</p>
    </>}
    {edge && catalogError && <p role="alert">{catalogError} <button type="button" className="button secondary" onClick={() => setCatalogAttempt(previous => previous + 1)}>Retry voice list</button></p>}
    <div className="voice-preview">
      <label>Preview text<textarea aria-label="Preview text" rows={2} maxLength={400} placeholder={defaultSample} value={sample} onChange={event => setSample(event.target.value)}/></label>
      <button type="button" className="button secondary" disabled={!canPreview} onClick={() => read(sample.trim() || (localPreview ? MODE_SAMPLES[persona] || MODE_SAMPLES.companion : defaultSample), persona, true)}>Preview voice</button>
    </div>
    {!Constructor && <p>Microphone dictation is not supported here. Try a current Chrome or Edge browser; typing still works.</p>}
    <p className="voice-privacy">{settings.mode === 'browser' ? 'Dictation uses your browser speech service, which may send audio to its provider. Review the transcript before sending. Figgy does not save microphone audio.' : 'On-device dictation keeps audio on this device and requires a browser language pack.'}</p>
    {status && <p role="status">{status}</p>}
    <details><summary>Voice settings</summary><div className="voice-settings">
      <label>Dictation mode<select aria-label="Dictation mode" disabled={listening || installing} value={settings.mode} onChange={event => setSettings(previous => ({ ...previous, mode: event.target.value as 'browser' | 'local' }))}><option value="browser">Browser service</option><option value="local">On device</option></select></label>
      <label>Dictation language<select aria-label="Dictation language" disabled={listening || installing} value={settings.language} onChange={event => setSettings(previous => ({ ...previous, language: event.target.value }))}><option value="en-IN">English (India)</option><option value="en-US">English (US)</option><option value="en-GB">English (UK)</option><option value="hi-IN">Hindi</option></select></label>
      {settings.mode === 'local' && <button type="button" className="button secondary" disabled={installing || listening || !Constructor?.install} onClick={installLanguage}>{installing ? 'Installing language pack…' : 'Install on-device language pack'}</button>}
    </div></details>
  </section>;
});
