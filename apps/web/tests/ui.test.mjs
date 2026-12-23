import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { JSDOM, VirtualConsole } from 'jsdom';
import { REVISION, RECIPE_ID } from '../src/data.mjs';

const html = await readFile(new URL('../dist/preview.html', import.meta.url), 'utf8');
const runtime = { state: 'ready', message: 'Test runtime only', dependencies_available: true,
  model_id: 'Qwen/Qwen3.5-4B', model_revision: REVISION, profile: { device: 'test-cpu', dtype: 'float32', hash: 'a'.repeat(64) },
  strength_cap: 1, evidence: 'test-only', load_seconds: 1 };
const fixture = { id: 'test-job-only', sequence: 1, schema_version: 1, created_at: '2026-10-30T00:00:00Z',
  status: 'queued', request: { prompt: 'Test-only prompt', strength: .5, max_tokens: 128, recipe_id: RECIPE_ID, schema_version: 1 },
  runtime, outputs: { original: '', remix: '' }, metrics: {}, error: null, queue_position: 1 };
async function until(predicate) {
  for (let i = 0; i < 80; i++) { if (predicate()) return; await new Promise(r => setTimeout(r, 10)); }
  throw new Error('UI did not reach the expected state.');
}
function textButton(document, text) {
  return [...document.querySelectorAll('button')].find(button => button.textContent.includes(text));
}
function boot({ storageFails = false, expired = false, url = 'http://127.0.0.1:8791/', examples = [], initialRuntime = runtime, unified = false, voice = false, edgeVoices = null, localVoice = false } = {}) {
  const errors = [], streams = [], requests = [], copied = [], recognitions = [], spoken = [], players = [], revokedAudio = [];
  const console = new VirtualConsole(); console.on('jsdomError', error => errors.push(error));
  const dom = new JSDOM(html, { url, runScripts: 'dangerously', pretendToBeVisual: true,
    virtualConsole: console, beforeParse(window) {
      window.HTMLDialogElement.prototype.showModal = function () { this.setAttribute('open', ''); };
      window.TextEncoder = TextEncoder; window.TextDecoder = TextDecoder;
      if (voice) {
        if (!localVoice && window.location.protocol !== 'file:') {
          window.localStorage.setItem('figgy.voice.v3', JSON.stringify({ replyEngine: 'edge', waitForReply: false }));
        } else if (localVoice) {
          window.localStorage.setItem('figgy.voice.v2', JSON.stringify({ replyEngine: 'edge', rate: 1.8 }));
        }
        window.SpeechRecognition = class {
          static async available() { return 'available'; }
          static async install() { return true; }
          constructor() { recognitions.push(this); }
          start() { this.active = true; }
          stop() { this.active = false; this.onend?.(); }
          abort() { this.active = false; this.onend?.(); }
          emit(text) { this.onresult?.({ results: [{ isFinal: false, 0: { transcript: text } }] }); }
          deny() { this.onerror?.({ error: 'not-allowed' }); this.stop(); }
        };
        window.SpeechSynthesisUtterance = class { constructor(text) { this.text = text; } };
        window.speechSynthesis = new class extends window.EventTarget {
          getVoices() { return [
            { localService: true, voiceURI: 'local-test', name: 'Local test voice', lang: 'en-US' },
            { localService: true, voiceURI: 'local-alt', name: 'Another local voice', lang: 'en-IN' },
            { localService: false, voiceURI: 'online-test', name: 'Online test voice', lang: 'en-GB' },
          ]; }
          speak(utterance) { spoken.push(utterance); }
          cancel() {}
        }();
      }
      if (voice) {
        window.URL.createObjectURL = () => 'blob:figgy-test-audio';
        window.URL.revokeObjectURL = value => revokedAudio.push(value);
        window.Audio = class {
          async play() { players.push(this); }
          pause() { this.paused = true; }
        };
      }
      Object.defineProperty(window.navigator, 'clipboard', { value: { writeText: async text => copied.push(text) } });
      window.fetch = async (path, options) => {
        requests.push([path, options]);
        if (edgeVoices && path === '/api/v2/voice/options') return { ok: true, json: async () => ({ voices: edgeVoices }) };
        if (voice && path === '/api/v2/voice/synthesize') return { ok: true, blob: async () => new window.Blob(['test'], { type: 'audio/mpeg' }) };
        if (path === '/api/v2/voice/local') return options?.method === 'POST'
          ? { ok: true, blob: async () => new window.Blob(['test'], { type: 'audio/wav' }) }
          : { ok: true, json: async () => ({ available: localVoice, voices: {
            companion: { id: 'af_heart', name: 'Heart', locale: 'en-US', rate: 1, available: localVoice },
            existentialist: { id: 'am_michael', name: 'Michael', locale: 'en-US', rate: 1, available: localVoice },
            dark_comedian: { id: 'am_puck', name: 'Puck', locale: 'en-US', rate: 1, available: localVoice },
            first_principles: { id: 'am_fenrir', name: 'Fenrir', locale: 'en-US', rate: 1, available: localVoice },
            ted_mosby: { id: 'bm_fable', name: 'Fable', locale: 'en-GB', rate: 1, available: localVoice },
            homelander: { id: 'am_michael', name: 'Michael', locale: 'en-US', rate: 1, available: localVoice },
          } }) };
        if (unified && path.startsWith('/api/v2/')) {
          const settings = { persona: 'dark_comedian', fusion: {}, intensity: .85, strength: 0, mood: true, memory: true, max_tokens: 128 };
          const chat = { id: 'chat-fixture', sequence: 1, status: 'queued', request: { prompt: 'Test chat', kind: 'chat', conversation_id: 'conversation-fixture', provenance: JSON.stringify({ settings }) }, outputs: { reply: '' }, metrics: {}, error: null, queue_position: 1 };
          const value = path === '/api/v2/personas' ? { personas: [{ id: 'dark_comedian', name: 'The Dark Comedian' }, { id: 'existentialist', name: 'The Existentialist' }] } :
            path === '/api/v2/memories/status' ? { counts: { episode: 1 }, processed_turns: 3, memory_enabled_turns: 2 } :
            path === '/api/v2/memories' ? { memories: [{ id: 1, content: '<img src=x onerror=alert(1)>' }] } :
            path === '/api/v2/conversations' && options?.method === 'POST' ? { id: 'conversation-fixture', title: 'Test conversation', settings, turns: [] } :
            path === '/api/v2/conversations' ? { conversations: [{ id: 'conversation-fixture', title: 'Test conversation' }] } :
            path.endsWith('/settings') ? JSON.parse(options.body) :
            path.endsWith('/turns') ? chat :
            path === '/api/v2/experiments' ? { ...chat, id: 'experiment-fixture', request: { ...chat.request, kind: 'experiment' }, outputs: { baseline: '', prompt: '', activation: '', combined: '' } } :
            path.includes('/jobs/') && options?.method === 'DELETE' ? { ...chat, status: 'stopping' } :
            { id: 'conversation-fixture', title: 'Test conversation', settings, turns: [] };
          return { ok: true, json: async () => structuredClone(value) };
        }
        if (expired && path === `/api/comparisons/${fixture.id}` && !options?.method)
          return { ok: false, status: 404, json: async () => ({ error: 'Comparison expired' }) };
        const value = path === '/api/runtime' ? initialRuntime : path === '/api/examples' ? { examples } :
          path === '/api/runtime/load' ? { ...runtime, state: 'loading', message: 'Calibrating persona recipe: prompt 2/6…', loading_device: 'cpu', load_elapsed_seconds: 48, stage_elapsed_seconds: 9 } : options?.method === 'DELETE' ? { ...fixture, status: 'stopping' } : fixture;
        return { ok: true, json: async () => structuredClone(value) };
      };
      window.EventSource = class extends window.EventTarget {
        constructor(url) { super(); this.url = url; streams.push(this); }
        close() { this.closed = true; }
        emit(value) { this.dispatchEvent(new window.MessageEvent('snapshot', { data: JSON.stringify(value) })); }
      };
      if (storageFails) {
        window.Storage.prototype.setItem = () => { throw new Error('Storage unavailable'); };
        window.Storage.prototype.getItem = () => { throw new Error('Storage unavailable'); };
      }
    } });
  return { dom, document: dom.window.document, errors, streams, requests, copied, recognitions, spoken, players, revokedAudio };
}

test('the real production bundle renders without model output fixtures', async () => {
  const app = boot();
  try {
    await until(() => textButton(app.document, 'Run comparison'));
    assert.match(app.document.querySelector('#root').textContent, /Turn up the other side/);
    assert.equal(app.document.querySelectorAll('.deck').length, 2);
    assert.equal(app.document.querySelectorAll('.response-text').length, 0);
    assert.equal(textButton(app.document, 'Run comparison').disabled, true);
    assert.deepEqual(app.errors, []);
  } finally { app.dom.window.close(); }
});

test('activation personality selection is included in the comparison request', async () => {
  const app = boot();
  try {
    await until(() => app.document.querySelector('[aria-label="Activation personality"]'));
    const select = app.document.querySelector('[aria-label="Activation personality"]');
    assert.equal(select.options.length, 14);
    select.value = 'qwen-poet-v1';
    select.dispatchEvent(new app.dom.window.Event('change', { bubbles: true }));
    await until(() => app.document.querySelector('.recipe-card-title').textContent.includes('Poet'));
    await startComparison(app);
    const request = app.requests.find(([path, options]) => path === '/api/comparisons' && options?.method === 'POST');
    assert.equal(JSON.parse(request[1].body).recipe_id, 'qwen-poet-v1');
    assert.deepEqual(app.errors, []);
  } finally { app.dom.window.close(); }
});

test('companion submits an idempotent structured turn and preserves it across tabs', async () => {
  const app = boot({ unified: true });
  try {
    await until(() => textButton(app.document, 'Companion'));
    textButton(app.document, 'Companion').click();
    await until(() => app.document.querySelector('#chat-message'));
    const activation = app.document.querySelector('[aria-label="Companion activation personality"]');
    assert.equal(activation.options.length, 14);
    activation.value = 'qwen-oracle-v1'; activation.dispatchEvent(new app.dom.window.Event('change', { bubbles: true }));
    const textarea = app.document.querySelector('#chat-message');
    const setter = Object.getOwnPropertyDescriptor(app.dom.window.HTMLTextAreaElement.prototype, 'value').set;
    setter.call(textarea, 'Test chat'); textarea.dispatchEvent(new app.dom.window.Event('input', { bubbles: true }));
    await until(() => !textButton(app.document, 'Send message').disabled);
    textButton(app.document, 'Send message').click();
    await until(() => app.streams.some(s => s.url.includes('/api/v2/jobs/chat-fixture')));
    const submission = app.requests.find(([path]) => path.endsWith('/turns'));
    assert.equal(JSON.parse(submission[1].body).message, 'Test chat');
    assert.ok(submission[1].headers['Idempotency-Key']);
    assert.equal(JSON.parse(app.requests.find(([path, opts]) => path.endsWith('/settings') && opts?.method === 'PUT')[1].body).activation_recipe, 'qwen-oracle-v1');
    const stream = app.streams.find(s => s.url.includes('/api/v2/jobs/chat-fixture'));
    textButton(app.document, 'Activation studio').click();
    assert.ok(!stream.closed);
    textButton(app.document, 'Companion').click();
    textButton(app.document, 'Stop generation').click();
    await until(() => app.requests.some(([path, opts]) => path.includes('/jobs/chat-fixture') && opts?.method === 'DELETE'));
    assert.deepEqual(app.errors, []);
  } finally { app.dom.window.close(); }
});

test('memory content is rendered as text and method controls use the shared API', async () => {
  const app = boot({ unified: true });
  try {
    await until(() => textButton(app.document, 'Memory'));
    textButton(app.document, 'Memory').click();
    await until(() => app.document.querySelector('.memory-list article'));
    assert.match(app.document.querySelector('.memory-list').textContent, /<img src=x/);
    assert.equal(app.document.querySelector('.memory-list img'), null);
    textButton(app.document, 'Compare methods').click();
    await until(() => app.document.querySelector('#method-prompt'));
    const activation = app.document.querySelector('[aria-label="Companion activation personality"]');
    activation.value = 'qwen-wistful-v1'; activation.dispatchEvent(new app.dom.window.Event('change', { bubbles: true }));
    const textarea = app.document.querySelector('#method-prompt');
    Object.getOwnPropertyDescriptor(app.dom.window.HTMLTextAreaElement.prototype, 'value').set.call(textarea, 'Method fixture prompt');
    textarea.dispatchEvent(new app.dom.window.Event('input', { bubbles: true }));
    await until(() => !textButton(app.document, 'Run method comparison').disabled);
    textButton(app.document, 'Run method comparison').click();
    await until(() => app.requests.some(([path]) => path === '/api/v2/experiments'));
    const submitted = JSON.parse(app.requests.find(([path]) => path === '/api/v2/experiments')[1].body);
    assert.deepEqual(submitted.conditions, ['baseline', 'prompt', 'activation', 'combined']);
    assert.equal(submitted.prompt, 'Method fixture prompt');
    assert.equal(submitted.settings.activation_recipe, 'qwen-wistful-v1');
    assert.deepEqual(app.errors, []);
  } finally { app.dom.window.close(); }
});

test('companion saves speaking preferences and chat variation for the next turn', async () => {
  const app = boot({ unified: true });
  try {
    await until(() => textButton(app.document, 'Companion'));
    textButton(app.document, 'Companion').click();
    await until(() => app.document.querySelector('[aria-label="Speaking preferences"]'));
    textButton(app.document, 'New conversation').click();
    await until(() => !textButton(app.document, 'Save conversation settings').disabled);
    const preferences = app.document.querySelector('[aria-label="Speaking preferences"]');
    Object.getOwnPropertyDescriptor(app.dom.window.HTMLTextAreaElement.prototype, 'value').set.call(preferences, 'Listen first; keep jokes occasional.');
    preferences.dispatchEvent(new app.dom.window.Event('input', { bubbles: true }));
    const variation = app.document.querySelector('[aria-label="Chat variation"]');
    assert.equal(variation.value, '0.65'); // Older stored settings get new defaults.
    Object.getOwnPropertyDescriptor(app.dom.window.HTMLInputElement.prototype, 'value').set.call(variation, '0.8');
    variation.dispatchEvent(new app.dom.window.Event('input', { bubbles: true }));
    await until(() => app.document.querySelector('.persona-controls').textContent.includes('Chat variation · 0.80'));
    textButton(app.document, 'Save conversation settings').click();
    await until(() => app.requests.some(([path]) => path.endsWith('/settings')));
    const saved = JSON.parse(app.requests.find(([path]) => path.endsWith('/settings'))[1].body);
    assert.equal(saved.preferences, 'Listen first; keep jokes occasional.');
    assert.equal(saved.temperature, .8);
    assert.deepEqual(app.errors, []);
  } finally { app.dom.window.close(); }
});

test('a length-stopped reply is labeled and can be continued explicitly', async () => {
  const app = boot({ unified: true });
  try {
    await until(() => textButton(app.document, 'Companion'));
    textButton(app.document, 'Companion').click();
    await until(() => app.document.querySelector('#chat-message'));
    const textarea = app.document.querySelector('#chat-message');
    Object.getOwnPropertyDescriptor(app.dom.window.HTMLTextAreaElement.prototype, 'value').set.call(textarea, 'Test chat');
    textarea.dispatchEvent(new app.dom.window.Event('input', { bubbles: true }));
    await until(() => !textButton(app.document, 'Send message').disabled);
    textButton(app.document, 'Send message').click();
    await until(() => app.streams.some(s => s.url.includes('chat-fixture')));
    const stream = app.streams.find(s => s.url.includes('chat-fixture'));
    stream.emit({ id: 2, job: { id: 'chat-fixture', sequence: 2, status: 'complete',
      request: { prompt: 'Test chat', kind: 'chat', conversation_id: 'conversation-fixture', provenance: '{}' },
      outputs: { reply: 'An unfinished response' }, metrics: { reply: { tokens: 128, seconds: 1, stop_reason: 'length' } }, error: null } });
    await until(() => textButton(app.document, 'Continue reply'));
    assert.match(app.document.querySelector('.turn-list').textContent, /reached its response allowance/);
    textButton(app.document, 'Continue reply').click();
    await until(() => app.requests.filter(([path]) => path.endsWith('/turns')).length === 2);
    const submissions = app.requests.filter(([path]) => path.endsWith('/turns'));
    assert.match(JSON.parse(submissions[1][1].body).message, /Continue your previous reply/);
    assert.notEqual(submissions[0][1].headers['Idempotency-Key'], submissions[1][1].headers['Idempotency-Key']);
    assert.deepEqual(app.errors, []);
  } finally { app.dom.window.close(); }
});
test('a failed recipe save preserves the dialog and reports the storage failure', async () => {
  const app = boot({ storageFails: true });
  try {
    await until(() => textButton(app.document, 'Save this mix'));
    textButton(app.document, 'Save this mix').click();
    await until(() => app.document.querySelector('dialog[open]'));
    app.document.querySelector('dialog form').dispatchEvent(new app.dom.window.Event('submit', { bubbles: true, cancelable: true }));
    await until(() => app.document.querySelector('dialog .dialog-notice'));
    assert.match(app.document.querySelector('dialog .dialog-notice').textContent, /storage is full or unavailable/);
    assert.ok(app.document.querySelector('dialog[open]'));
    assert.doesNotMatch(app.document.querySelector('dialog .dialog-notice').textContent, /Mix saved/);
  } finally { app.dom.window.close(); }
});
test('blocked session storage does not turn successful submission into a failure', async () => {
  const app = boot({ storageFails: true });
  try {
    await until(() => app.document.querySelector('#root').textContent.includes('Model connected'));
    const starter = textButton(app.document, 'Help me plan my Monday.');
    assert.ok(starter, [...app.document.querySelectorAll('button')].map(b => b.textContent).join(' | '));
    starter.click();
    await until(() => !textButton(app.document, 'Run comparison').disabled);
    textButton(app.document, 'Run comparison').click();
    await until(() => app.streams.length === 1);
    assert.equal(app.requests.filter(([, options]) => options?.method === 'POST').length, 1);
    assert.ok(textButton(app.document, 'Stop generation'));
    app.streams[0].emit({ id: 5, type: 'complete', job: { ...fixture, sequence: 5, status: 'complete',
      outputs: { original: 'Test-only original response', remix: 'Test-only modified response' },
      metrics: { original: { tokens: 4, seconds: 1, stop_reason: 'end' }, remix: { tokens: 4, seconds: 1, stop_reason: 'end' } } } });
    await until(() => app.document.querySelector('#root').textContent.includes('Comparison complete'));
    assert.equal(app.streams[0].closed, true);
    assert.match(app.document.querySelector('.original .response-text').textContent, /Test-only original/);
    assert.deepEqual(app.errors, []);
  } finally { app.dom.window.close(); }
});

async function startComparison(app) {
  await until(() => app.document.querySelector('#root').textContent.includes('Model connected'));
  textButton(app.document, 'Help me plan my Monday.').click();
  await until(() => !textButton(app.document, 'Run comparison').disabled);
  textButton(app.document, 'Run comparison').click();
  await until(() => app.streams.length === 1);
}
const completed = { ...fixture, sequence: 5, status: 'complete',
  outputs: { original: 'Original test text', remix: 'Remix test text' },
  metrics: { original: { tokens: 3, seconds: 1, stop_reason: 'end' }, remix: { tokens: 3, seconds: 1, stop_reason: 'end' } } };

test('comparison controls preserve both decks and copy the selected response', async () => {
  const app = boot();
  try {
    await startComparison(app);
    assert.ok(app.document.querySelector('.composer').compareDocumentPosition(app.document.querySelector('.deck')) & 4);
    app.streams[0].emit({ id: 5, type: 'complete', job: completed });
    await until(() => app.document.querySelector('.remix .response-text'));
    textButton(app.document, 'Remix only').click();
    await until(() => app.document.querySelector('.original').hidden);
    assert.equal(app.document.querySelector('.remix').hidden, false);
    app.document.querySelector('[aria-label="Copy remix response"]').click();
    await until(() => app.copied.length === 1);
    assert.deepEqual(app.copied, ['Remix test text']);
    textButton(app.document, 'Side by side').click();
    await until(() => !app.document.querySelector('.original').hidden);
    assert.equal(app.document.querySelector('.original .response-text').textContent, 'Original test text');
    assert.deepEqual(app.errors, []);
  } finally { app.dom.window.close(); }
});

test('run snapshots restore the composer and recent sessions reopen recorded outputs', async () => {
  const app = boot();
  try {
    await startComparison(app);
    app.streams[0].emit({ id: 5, type: 'complete', job: completed });
    await until(() => textButton(app.document, 'Restore run settings'));
    assert.match(app.document.querySelector('.run-snapshot').textContent, /Test-only prompt/);
    textButton(app.document, 'Restore run settings').click();
    await until(() => app.document.querySelector('#prompt').value === fixture.request.prompt);
    assert.equal(textButton(app.document, 'Restore run settings'), undefined);
    app.document.querySelector('.recent-runs button').click();
    await until(() => app.document.querySelector('.deck-footer').textContent.includes('Recorded output'));
    assert.equal(app.document.querySelector('.remix .response-text').textContent, 'Remix test text');
    assert.deepEqual(app.errors, []);
  } finally { app.dom.window.close(); }
});

test('an expired stream preserves partial text and releases the run controls', async () => {
  const app = boot({ expired: true });
  try {
    await startComparison(app);
    app.streams[0].emit({ id: 2, type: 'text', job: { ...fixture, sequence: 2, status: 'running-original',
      outputs: { original: 'Partial test text', remix: '' } } });
    await until(() => app.document.querySelector('.response-text'));
    await app.streams[0].onerror();
    await until(() => textButton(app.document, 'Run comparison'));
    assert.equal(textButton(app.document, 'Run comparison').disabled, false);
    assert.equal(app.streams[0].closed, true);
    assert.equal(app.document.querySelector('.original .response-text').textContent, 'Partial test text');
    assert.match(app.document.querySelector('#root').textContent, /expired or the service restarted/);
    assert.deepEqual(app.errors, []);
  } finally { app.dom.window.close(); }
});


test('clicking dialog padding keeps the form open; clicking its backdrop closes it', async () => {
  const app = boot();
  try {
    await until(() => textButton(app.document, 'Save this mix'));
    textButton(app.document, 'Save this mix').click();
    await until(() => app.document.querySelector('dialog[open]'));
    const dialog = app.document.querySelector('dialog');
    dialog.getBoundingClientRect = () => ({ left: 100, right: 500, top: 100, bottom: 500 });
    dialog.dispatchEvent(new app.dom.window.MouseEvent('click', { bubbles: true, clientX: 110, clientY: 110 }));
    await new Promise(r => setTimeout(r, 20));
    assert.ok(app.document.querySelector('dialog[open]'));
    dialog.dispatchEvent(new app.dom.window.MouseEvent('click', { bubbles: true, clientX: 50, clientY: 50 }));
    await until(() => !app.document.querySelector('dialog'));
  } finally { app.dom.window.close(); }
});

test('invalid recorded examples cannot crash the library', async () => {
  const app = boot({ examples: [null, { id: 'broken', request: { prompt: {} } }, completed] });
  try {
    await until(() => textButton(app.document, 'Library'));
    textButton(app.document, 'Library').click();
    await until(() => app.document.querySelector('dialog[open]'));
    assert.equal(app.document.querySelectorAll('.example-button').length, 1);
    assert.deepEqual(app.errors, []);
  } finally { app.dom.window.close(); }
});

test('file preview explains how to open the functional app and does not call file APIs', async () => {
  const app = boot({ url: 'file:///test/preview.html' });
  try {
    await until(() => app.document.querySelector('.preview-banner'));
    assert.match(app.document.querySelector('.preview-banner').textContent, /preview/i);
    assert.equal(app.document.querySelector('.preview-banner a').href, 'http://127.0.0.1:8791/');
    assert.equal(app.requests.length, 0);
    assert.equal(app.streams.length, 0);
  } finally { app.dom.window.close(); }
});


test('CPU recovery selection reaches the loader and progress is visible', async () => {
  const app = boot({ initialRuntime: { ...runtime, state: 'error', profile: null, message: 'Previous GPU load failed' } });
  try {
    await until(() => textButton(app.document, 'Connect local model'));
    textButton(app.document, 'Connect local model').click();
    await until(() => app.document.querySelector('.device-choice select'));
    const select = app.document.querySelector('.device-choice select');
    select.value = 'cpu';
    select.dispatchEvent(new app.dom.window.Event('change', { bubbles: true }));
    await new Promise(r => setTimeout(r, 10));
    textButton(app.document, 'Load cached model').click();
    await until(() => app.document.querySelector('.load-progress'));
    const sent = app.requests.find(([path]) => path === '/api/runtime/load');
    assert.deepEqual(JSON.parse(sent[1].body), { device: 'cpu' });
    assert.match(app.document.querySelector('.setup-status').textContent, /prompt 2\/6/);
    assert.match(app.document.querySelector('.load-progress').textContent, /CPU · 48s elapsed/);
    const btn = textButton(app.document, 'Loading on your Mac') || textButton(app.document, 'Loading local model'); assert.equal(btn?.disabled, true);
    assert.deepEqual(app.errors, []);
  } finally { app.dom.window.close(); }
});


async function openCompanion(app) {
  await until(() => textButton(app.document, 'Companion'));
  textButton(app.document, 'Companion').click();
  await until(() => app.document.querySelector('#chat-message'));
}
async function submitVoiceFixture(app) {
  const textarea = app.document.querySelector('#chat-message');
  Object.getOwnPropertyDescriptor(app.dom.window.HTMLTextAreaElement.prototype, 'value').set.call(textarea, 'Voice test chat');
  textarea.dispatchEvent(new app.dom.window.Event('input', { bubbles: true }));
  await until(() => !textButton(app.document, 'Send message').disabled);
  textButton(app.document, 'Send message').click();
  await until(() => app.streams.some(s => s.url.includes('chat-fixture')));
  return app.streams.find(s => s.url.includes('chat-fixture'));
}
function completeVoiceFixture(stream, text, sequence = 2, settings) {
  stream.emit({ id: sequence, job: { id: 'chat-fixture', sequence, status: 'complete',
    request: { prompt: 'Voice test chat', kind: 'chat', conversation_id: 'conversation-fixture', provenance: JSON.stringify({ settings }) },
    outputs: { reply: text }, metrics: { reply: { tokens: 20, seconds: 1, stop_reason: 'stop' } },
    memory_update: { enabled: true, learned_count: 1, learned_ids: [1] }, error: null } });
}

function speechRequests(app) {
  return app.requests.filter(([path]) => path === '/api/v2/voice/synthesize').map(([, options]) => JSON.parse(options.body));
}

test('microphone dictation produces a reviewable draft without sending automatically', async () => {
  const app = boot({ unified: true, voice: true });
  try {
    await openCompanion(app);
    assert.match(app.document.querySelector('.voice-privacy').textContent, /may send audio/);
    textButton(app.document, 'Use microphone').click();
    await until(() => app.recognitions.length === 1);
    app.recognitions[0].emit('Hello Figgy');
    await until(() => app.document.querySelector('#chat-message').value === 'Hello Figgy');
    app.recognitions[0].emit('Hello Figgy how are you');
    await until(() => app.document.querySelector('#chat-message').value === 'Hello Figgy how are you');
    assert.equal(app.requests.filter(([path]) => path.endsWith('/turns')).length, 0);
    assert.equal(textButton(app.document, 'Send message').disabled, true);
    textButton(app.document, 'Stop dictation').click();
    await until(() => !textButton(app.document, 'Send message').disabled);
    textButton(app.document, 'Send message').click();
    await until(() => app.requests.some(([path]) => path.endsWith('/turns')));
    assert.equal(JSON.parse(app.requests.find(([path]) => path.endsWith('/turns'))[1].body).message, 'Hello Figgy how are you');
    assert.deepEqual(app.errors, []);
  } finally { app.dom.window.close(); }
});

test('microphone denial and workspace changes release recording cleanly', async () => {
  const app = boot({ unified: true, voice: true });
  try {
    await openCompanion(app);
    textButton(app.document, 'Use microphone').click();
    await until(() => app.recognitions.length === 1);
    app.recognitions[0].deny();
    await until(() => app.document.querySelector('.voice-controls').textContent.includes('Microphone access was denied'));
    textButton(app.document, 'Use microphone').click();
    await until(() => app.recognitions.length === 2 && app.recognitions[1].active);
    textButton(app.document, 'Activation studio').click();
    await until(() => !app.recognitions[1].active);
    assert.equal(app.requests.filter(([path]) => path.endsWith('/turns')).length, 0);
    assert.deepEqual(app.errors, []);
  } finally { app.dom.window.close(); }
});

test('read aloud queues short Ryan clips and Stop voice cancels playback', async () => {
  const app = boot({ unified: true, voice: true });
  try {
    await openCompanion(app);
    const stream = await submitVoiceFixture(app);
    const text = 'A useful reply with a grounded callback. '.repeat(15);
    completeVoiceFixture(stream, text);
    await until(() => textButton(app.document, 'Read aloud') && !textButton(app.document, 'Read aloud').disabled);
    assert.equal(app.players.length, 0);
    assert.match(app.document.querySelector('.memory-note').textContent, /Saved 1 memory/);
    textButton(app.document, 'Read aloud').click();
    for (let index = 0; index < 20; index++) {
      await until(() => app.players.length > index);
      const spoken = speechRequests(app).slice(0, index + 1).map(clip => clip.text).join(' ');
      app.players[index].onended();
      if (spoken === text.trim()) break;
    }
    const clips = speechRequests(app);
    assert.ok(clips.length > 1);
    assert.ok(clips.every(clip => clip.voice === undefined && clip.text.length <= 400));
    assert.equal(clips.map(clip => clip.text).join(' '), text.trim());
    assert.equal(app.spoken.length, 0);
    textButton(app.document, 'Read aloud').click();
    await until(() => app.players.length === clips.length + 1);
    textButton(app.document, 'Stop voice').click();
    assert.equal(app.players.at(-1).paused, true);
    assert.deepEqual(app.errors, []);
  } finally { app.dom.window.close(); }
});

test('automatic reading applies to new completed replies and local dictation is explicit', async () => {
  const app = boot({ unified: true, voice: true });
  try {
    await openCompanion(app);
    await until(() => !app.document.querySelector('.voice-actions input[type=checkbox]').disabled);
    app.document.querySelector('.voice-actions input[type=checkbox]').click();
    const stream = await submitVoiceFixture(app);
    completeVoiceFixture(stream, 'A new reply.');
    await until(() => app.players.length > 0);
    assert.deepEqual(speechRequests(app)[0], { text: 'A new reply.', rate: 1.5 });
    const mode = app.document.querySelector('[aria-label="Dictation mode"]');
    mode.value = 'local'; mode.dispatchEvent(new app.dom.window.Event('change', { bubbles: true }));
    await until(() => app.document.querySelector('.voice-privacy').textContent.includes('keeps audio on this device'));
    textButton(app.document, 'Use microphone').click();
    await until(() => app.recognitions.length === 1);
    assert.equal(app.recognitions[0].processLocally, true);
    assert.deepEqual(app.errors, []);
  } finally { app.dom.window.close(); }
});


test('voice choices expose distinct voices, previews, faster presets, and optional online voices', async () => {
  const app = boot({ unified: true, voice: true });
  try {
    await openCompanion(app);
    const select = app.document.querySelector('[aria-label="Preview voice"]');
    await until(() => select.options.length === 2);
    textButton(app.document, 'Preview voice').click();
    await until(() => app.spoken.length === 1);
    assert.equal(app.spoken[0].rate, 1.5);
    assert.equal(app.spoken[0].voice.localService, true);
    textButton(app.document, 'Quick').click();
    app.document.querySelector('[aria-label="Include online voices"]').click();
    await until(() => select.options.length === 3);
    select.value = 'online-test'; select.dispatchEvent(new app.dom.window.Event('change', { bubbles: true }));
    await until(() => app.document.querySelector('.voice-output-privacy').textContent.includes('may send preview text'));
    textButton(app.document, 'Preview voice').click();
    await until(() => app.spoken.length === 2);
    assert.equal(app.spoken[1].voice.voiceURI, 'online-test');
    assert.equal(app.spoken[1].rate, 1.8);
    assert.deepEqual(app.errors, []);
  } finally { app.dom.window.close(); }
});

test('Microsoft voice audition keeps the same sample when switching voices and supports Stop', async () => {
  const app = boot({ unified: true, voice: true, edgeVoices: [
    { id: 'en-GB-RyanNeural', name: 'Ryan', locale: 'en-GB', suggested_for: 'Existentialist' },
    { id: 'en-US-GuyNeural', name: 'Guy', locale: 'en-US', suggested_for: 'Dark Comedian' },
    { id: 'hi-IN-SwaraNeural', name: 'Swara', locale: 'hi-IN', suggested_for: null },
  ] });
  try {
    await openCompanion(app);
    const change = (control, value) => {
      control.value = value;
      control.dispatchEvent(new app.dom.window.Event('change', { bubbles: true }));
    };
    const sent = () => app.requests.filter(([path]) => path === '/api/v2/voice/synthesize');
    assert.equal(app.requests.some(([path]) => path === '/api/v2/voice/options'), false);
    change(app.document.querySelector('[aria-label="Preview source"]'), 'edge');
    const select = app.document.querySelector('[aria-label="Preview voice"]');
    await until(() => select.options.length === 3);
    const textarea = app.document.querySelector('[aria-label="Preview text"]');
    const sample = 'Compare this exact line across voices.';
    Object.getOwnPropertyDescriptor(app.dom.window.HTMLTextAreaElement.prototype, 'value').set.call(textarea, sample);
    textarea.dispatchEvent(new app.dom.window.Event('input', { bubbles: true }));
    const speed = textButton(app.document, 'Conversational');
    speed.click();
    await until(() => speed.getAttribute('aria-pressed') === 'true');
    textButton(app.document, 'Preview voice').click();
    await until(() => app.players.length === 1);
    assert.deepEqual(JSON.parse(sent()[0][1].body), { text: sample, voice: 'en-GB-RyanNeural', rate: 1.25, pitch: 0 });
    change(app.document.querySelector('[aria-label="Voice locale"]'), 'en-US');
    await until(() => select.options.length === 2 && select.value === 'en-GB-RyanNeural');
    change(select, 'en-US-GuyNeural');
    await until(() => JSON.parse(app.dom.window.localStorage.getItem('figgy.voice.v4')).edgeVoice === 'en-US-GuyNeural');
    textButton(app.document, 'Preview voice').click();
    await until(() => app.players.length === 2);
    assert.deepEqual(JSON.parse(sent()[1][1].body), { text: sample, voice: 'en-US-GuyNeural', rate: 1.25, pitch: 0 });
    assert.equal(app.players[0].paused, true);
    textButton(app.document, 'Stop voice').click();
    assert.equal(app.players[1].paused, true);
    assert.equal(sent()[1][1].signal.aborted, true);
    assert.equal(app.revokedAudio.length, 2);
    assert.equal(app.requests.some(([path]) => path.endsWith('/turns')), false);
    const stream = await submitVoiceFixture(app);
    completeVoiceFixture(stream, 'This reply still uses Ryan — even after auditions.');
    await until(() => textButton(app.document, 'Read aloud'));
    textButton(app.document, 'Read aloud').click();
    await until(() => app.players.length === 3);
    assert.deepEqual(speechRequests(app)[2], { text: 'This reply still uses Ryan; even after auditions.', rate: 1.25 });
    assert.deepEqual(app.errors, []);
  } finally { app.dom.window.close(); }
});

test('Heart previews the chosen pace and uses it for a full local Kokoro reply', async () => {
  const app = boot({ unified: true, voice: true, localVoice: true });
  try {
    await openCompanion(app);
    const mode = app.document.querySelector('[aria-label="Personality"]');
    mode.value = 'companion';
    mode.dispatchEvent(new app.dom.window.Event('change', { bubbles: true }));
    const auto = app.document.querySelector('.voice-actions input[type=checkbox]');
    await until(() => !auto.disabled);
    const voice = app.document.querySelector('[aria-label="Reply voice"]');
    assert.match(voice.selectedOptions[0].textContent, /Heart.*Kokoro-82M/);
    const pace = app.document.querySelector('[aria-label="Heart pace"]');
    assert.equal(Number(pace.value), 1);
    const localRequests = () => app.requests.filter(([path, options]) => path === '/api/v2/voice/local' && options?.method === 'POST');
    const presets = app.document.querySelector('[aria-label="Heart pace presets"]');
    textButton(presets, 'Relaxed').click();
    await until(() => Number(pace.value) === .9);
    Object.getOwnPropertyDescriptor(app.dom.window.HTMLInputElement.prototype, 'value').set.call(pace, '1.10');
    pace.dispatchEvent(new app.dom.window.Event('input', { bubbles: true }));
    await until(() => JSON.parse(app.dom.window.localStorage.getItem('figgy.voice.v4')).companionRate === 1.1);
    assert.equal(JSON.parse(app.dom.window.localStorage.getItem('figgy.voice.v4')).rate, 1.8);
    textButton(app.document, 'Hear Heart').click();
    await until(() => app.players.length === 1);
    assert.equal(JSON.parse(localRequests()[0][1].body).rate, 1.1);
    app.players[0].onended();
    auto.click();
    await until(() => app.document.querySelectorAll('.voice-actions input[type=checkbox]').length === 2);
    assert.equal(app.document.querySelectorAll('.voice-actions input[type=checkbox]')[1].checked, true);
    const stream = await submitVoiceFixture(app);
    const text = 'Here is a complete sentence with some detail. '.repeat(12).trim();
    stream.emit({ id: 2, job: { id: 'chat-fixture', status: 'running-reply',
      request: { prompt: 'Voice test chat', kind: 'chat', conversation_id: 'conversation-fixture', provenance: '{}' },
      outputs: { reply: text }, metrics: {}, error: null } });
    await until(() => app.document.querySelector('.assistant-turn p').textContent === text);
    assert.equal(localRequests().length, 1);
    completeVoiceFixture(stream, text, 3);
    await until(() => app.players.length === 2);
    assert.deepEqual(JSON.parse(localRequests()[1][1].body), { text, rate: 1.1, persona: 'companion' });
    assert.equal(speechRequests(app).length, 0);
    assert.deepEqual(app.errors, []);
  } finally { app.dom.window.close(); }
});

test('Kokoro uses the current mode for previews and the turn mode for replies and replay', async () => {
  const app = boot({ unified: true, voice: true, localVoice: true });
  try {
    await openCompanion(app);
    const mode = app.document.querySelector('[aria-label="Personality"]');
    const localRequests = () => app.requests.filter(([path, options]) => path === '/api/v2/voice/local' && options?.method === 'POST')
      .map(([, options]) => JSON.parse(options.body));
    const selectMode = value => {
      mode.value = value;
      mode.dispatchEvent(new app.dom.window.Event('change', { bubbles: true }));
    };
    await until(() => mode.querySelector('option[value="existentialist"]'));
    selectMode('existentialist');
    await until(() => !textButton(app.document, 'Hear Michael')?.disabled && app.document.querySelector('[aria-label="Michael pace"]'));
    assert.equal(Number(app.document.querySelector('[aria-label="Michael pace"]').value), 1);
    textButton(app.document.querySelector('[aria-label="Michael pace presets"]'), 'Relaxed').click();
    await until(() => Number(app.document.querySelector('[aria-label="Michael pace"]').value) === .9);
    textButton(app.document, 'Hear Michael').click();
    await until(() => app.players.length === 1);
    assert.equal(localRequests()[0].persona, 'existentialist');
    assert.equal(localRequests()[0].rate, .9);
    app.players[0].onended();
    app.document.querySelector('.voice-actions input[type=checkbox]').click();
    const stream = await submitVoiceFixture(app);
    const text = 'A small thing can still matter.';
    completeVoiceFixture(stream, text, 2, { persona: 'existentialist' });
    await until(() => app.players.length === 2);
    assert.deepEqual(localRequests()[1], { text, rate: .9, persona: 'existentialist' });
    app.players[1].onended();
    selectMode('companion');
    await until(() => app.document.querySelector('[aria-label="Heart pace"]'));
    assert.equal(Number(app.document.querySelector('[aria-label="Heart pace"]').value), 1);
    textButton(app.document, 'Read aloud').click();
    await until(() => app.players.length === 3);
    assert.deepEqual(localRequests()[2], { text, rate: .9, persona: 'existentialist' });
    assert.deepEqual(app.errors, []);
  } finally { app.dom.window.close(); }
});

test('streaming prefetches one Ryan clip, deduplicates snapshots, and cancels pending audio on Stop', async () => {
  const app = boot({ unified: true, voice: true });
  try {
    await openCompanion(app);
    await until(() => !app.document.querySelector('.voice-actions input[type=checkbox]').disabled);
    app.document.querySelector('.voice-actions input[type=checkbox]').click();
    const stream = await submitVoiceFixture(app);
    const running = text => ({ id: 'chat-fixture', status: 'running-reply',
      request: { prompt: 'Voice test chat', kind: 'chat', conversation_id: 'conversation-fixture', provenance: '{}' },
      outputs: { reply: text }, metrics: {}, error: null });
    stream.emit({ id: 2, job: running('Hello there.') });
    await until(() => app.players.length === 1);
    assert.equal(speechRequests(app)[0].text, 'Hello there.');
    stream.emit({ id: 3, job: running('Hello there.') });
    stream.emit({ id: 4, job: running('Hello there. This is the next sentence.') });
    await until(() => app.document.querySelector('.assistant-turn p').textContent.includes('next sentence'));
    await until(() => speechRequests(app).length === 2);
    assert.equal(speechRequests(app)[1].text, 'This is the next sentence.');
    assert.equal(app.players.length, 1);
    stream.emit({ id: 5, job: running('Hello there. This is the next sentence. One more sentence.') });
    await until(() => app.document.querySelector('.assistant-turn p').textContent.includes('One more sentence'));
    assert.equal(speechRequests(app).length, 2);
    app.players[0].onended();
    await until(() => app.players.length === 2);
    const requests = app.requests.filter(([path]) => path === '/api/v2/voice/synthesize');
    assert.equal(requests.length, 3);
    assert.equal(JSON.parse(requests[2][1].body).text, 'One more sentence.');
    textButton(app.document, 'Stop voice').click();
    assert.equal(requests[2][1].signal.aborted, true);
    stream.emit({ id: 6, job: running('Hello there. This is the next sentence. One more sentence. Another sentence arrives.') });
    await until(() => app.document.querySelector('.assistant-turn p').textContent.includes('Another sentence'));
    assert.equal(app.players.length, 2);
    assert.equal(speechRequests(app).length, 3);
    assert.deepEqual(app.errors, []);
  } finally { app.dom.window.close(); }
});

test('streamed Ryan speech keeps a long sentence and its punctuation inside one clip', async () => {
  const app = boot({ unified: true, voice: true });
  try {
    await openCompanion(app);
    app.document.querySelector('.voice-actions input[type=checkbox]').click();
    const stream = await submitVoiceFixture(app);
    const running = text => ({ id: 'chat-fixture', status: 'running-reply',
      request: { prompt: 'Voice test chat', kind: 'chat', conversation_id: 'conversation-fixture', provenance: '{}' },
      outputs: { reply: text }, metrics: {}, error: null });
    const partial = 'The little robot waited by the living room window, watching the rain drift across the glass while the rest of the house was still asleep —';
    const hesitation = partial + ' or at least, it seemed...';
    stream.emit({ id: 2, job: running(partial) });
    await until(() => app.document.querySelector('.assistant-turn p').textContent === partial);
    assert.equal(speechRequests(app).length, 0);
    stream.emit({ id: 3, job: running(hesitation) });
    await until(() => app.document.querySelector('.assistant-turn p').textContent === hesitation);
    assert.equal(speechRequests(app).length, 0);
    const sentence = hesitation + ' to the little robot.';
    stream.emit({ id: 4, job: running(sentence) });
    await until(() => app.players.length === 1);
    assert.deepEqual(speechRequests(app), [{ text: sentence.replace(' —', ';'), rate: 1.5 }]);
    assert.deepEqual(app.errors, []);
  } finally { app.dom.window.close(); }
});

test('microphone can interrupt a generating reply while preserving a reviewable draft', async () => {
  const app = boot({ unified: true, voice: true });
  try {
    await openCompanion(app);
    const stream = await submitVoiceFixture(app);
    stream.emit({ id: 2, job: { id: 'chat-fixture', status: 'running-reply',
      request: { prompt: 'Voice test chat', kind: 'chat', conversation_id: 'conversation-fixture', provenance: '{}' },
      outputs: { reply: 'A reply is still arriving.' }, metrics: {}, error: null } });
    await until(() => !textButton(app.document, 'Use microphone').disabled);
    textButton(app.document, 'Use microphone').click();
    await until(() => app.recognitions.length === 1 && app.requests.some(([path, options]) => path.includes('/jobs/') && options?.method === 'DELETE'));
    app.recognitions[0].emit('Wait I meant something else');
    await until(() => app.document.querySelector('#chat-message').value === 'Wait I meant something else');
    assert.equal(app.requests.filter(([path]) => path.endsWith('/turns')).length, 1);
    assert.deepEqual(app.errors, []);
  } finally { app.dom.window.close(); }
});


test('streamed speech waits for split decimals and abbreviations, then flushes the final phrase', async () => {
  const app = boot({ unified: true, voice: true });
  try {
    await openCompanion(app);
    await until(() => !app.document.querySelector('.voice-actions input[type=checkbox]').disabled);
    app.document.querySelector('.voice-actions input[type=checkbox]').click();
    const stream = await submitVoiceFixture(app);
    const running = text => ({ id: 'chat-fixture', status: 'running-reply',
      request: { prompt: 'Voice test chat', kind: 'chat', conversation_id: 'conversation-fixture', provenance: '{}' },
      outputs: { reply: text }, metrics: {}, error: null });
    stream.emit({ id: 2, job: running('Dr. Lee measured 3.') });
    await until(() => app.document.querySelector('.assistant-turn p').textContent === 'Dr. Lee measured 3.');
    assert.equal(app.players.length, 0);
    stream.emit({ id: 3, job: running('Dr. Lee measured 3.5 cups. One more thought') });
    await until(() => app.players.length === 1);
    assert.equal(speechRequests(app)[0].text, 'Dr. Lee measured 3.5 cups.');
    stream.emit({ id: 4, job: { ...running('Dr. Lee measured 3.5 cups. One more thought'), status: 'complete' } });
    app.players[0].onended();
    await until(() => app.players.length === 2);
    assert.equal(speechRequests(app)[1].text, 'One more thought');
    assert.deepEqual(app.errors, []);
  } finally { app.dom.window.close(); }
});
