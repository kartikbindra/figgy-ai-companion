import assert from 'node:assert/strict';
import { test } from 'node:test';
import { desktopWindow, submitText, waitFor } from './desktop-window.mjs';

const reply = 'You slept through it again. The alarm has given up on you. Who can blame it?';

// The server's framing, with a letter for each sample.
function piece(text) {
  const view = new DataView(new ArrayBuffer(8 + text.length * 2));
  view.setUint32(0, text.length * 2, true);
  [...text].forEach((letter, index) => view.setInt16(8 + index * 2, letter.charCodeAt(0), true));
  return view.buffer;
}

async function speaking(t, chat) {
  const {window, script} = await desktopWindow(t);
  const asked = [], played = [], sources = [];
  window.AudioContext = class {
    state = 'running';
    currentTime = 0;
    createGain() { return {connect() {}, gain: {setTargetAtTime() {}}}; }
    createAnalyser() { return {connect() {}, getFloatTimeDomainData() {}, getByteTimeDomainData() {}}; }
    createBuffer() {
      const buffer = {getChannelData: () => ({set(sound) { buffer.text = String.fromCharCode(...[...sound].map(value => value * 32768)); }})};
      return buffer;
    }
    createBufferSource() {
      return {connect() {}, disconnect() {}, start() { played.push(this.buffer.text); sources.push(this); }, stop() { this.stopped = true; }};
    }
  };
  const voices = [];
  const preferences = {speaker: true, rate: 1, volume: 80, theme: 'system', motion: true,
    voice: 'bm_puck_fable'};
  window.fetch = async (url, options) => {
    const body = options?.body ? JSON.parse(options.body) : undefined;
    switch (url) {
      case '/api/bootstrap': return Response.json({voices: {voices: {}, blends: {
        bm_puck_fable: {name: 'Puck + Fable', available: true},
        am_puck_michael: {name: 'Puck + Michael', available: true}}}, turns: [], preferences});
      case '/api/preferences': return Response.json(Object.assign(preferences, body));
      case '/api/chat': case '/api/chat/fixture': return Response.json({id: 'fixture', persona: 'companion', status: 'complete',
        request: {prompt: 'Hello'}, outputs: {reply}, error: null, ...chat?.()});
      case '/api/speech': asked.push(body.text); voices.push(body.persona); return new Response(piece(body.text));
      default: return new Response(null, {status: 404});
    }
  };
  window.eval(script);
  await waitFor(() => !window.document.querySelector('#send').disabled);
  submitText(window, 'Hello');
  return {window, asked, played, sources, voices};
}

test('the Voice setting changes the voice that speaks', async t => {
  const {window, played, sources, voices} = await speaking(t);
  await waitFor(() => played.length === 2 && voices.length === 2);
  assert.deepEqual(voices, ['bm_puck_fable', 'bm_puck_fable']);
  const choices = [...window.document.querySelectorAll('[name="voice"]')];
  assert.deepEqual(choices.map(choice => [choice.parentElement.textContent.trim(), choice.checked]), [['Puck + Fable', true], ['Puck + Michael', false]]);
  choices[1].click();
  await waitFor(() => window.document.querySelector('#caption').textContent === 'Voice set to Puck + Michael.');
  sources[0].onended();
  await waitFor(() => voices.length === 3);
  assert.equal(voices[2], 'am_puck_michael');
});

test('the next sentence is synthesised while the first plays, and each plays once', async t => {
  const {asked, played, sources} = await speaking(t);
  await waitFor(() => played.length === 2 && asked.length === 2);
  await new Promise(resolve => setTimeout(resolve, 100));
  assert.equal(asked.length, 2); // Only one sentence ahead.
  sources[0].onended();
  await waitFor(() => played.length === 3 && asked.length === 3);
  sources[1].onended();
  sources[2].onended();
  assert.equal(played.join(' '), reply);
  assert.deepEqual(asked, played);
});

test('he moves with his voice, and is still when it ends', async t => {
  const {window, played} = await speaking(t);
  await waitFor(() => played.length === 2 && window.cube?.levels.some(level => level > 0));
  assert.equal(window.cube.states.at(-1).phase, 'speaking');
  window.document.querySelector('#stop').click();
  await waitFor(() => window.cube.states.at(-1).phase === 'idle');
  assert.equal(window.cube.levels.at(-1), 0);
});

test('stopping ends speech at once', async t => {
  const {window, played, asked, sources} = await speaking(t);
  await waitFor(() => played.length === 2);
  window.document.querySelector('#stop').click();
  await new Promise(resolve => setTimeout(resolve, 100));
  assert.ok(sources.every(source => source.stopped));
  assert.deepEqual([played.length, asked.length], [2, 2]);
});

test('the first sentence plays while the rest is still being written', async t => {
  const parts = ['You slept through it again.', ' The alarm has given up on you.'];
  let written = 1, status = 'running';
  const {asked, played, sources, window} = await speaking(t, () => ({status, outputs: {reply: parts.slice(0, written).join('')}}));
  await waitFor(() => played.length === 1);
  sources[0].onended(); // The voice catches up with the writer and waits.
  await new Promise(resolve => setTimeout(resolve, 250));
  assert.deepEqual(asked, ['You slept through it again.']);
  written = 2;
  await waitFor(() => played.length === 2);
  status = 'complete';
  await waitFor(() => !window.document.querySelector('#send').disabled);
  sources[1].onended();
  await waitFor(() => window.document.querySelector('#stop').disabled);
  assert.equal(played.join(' '), parts.join(''));
});

test('stopping while the rest is written ends speech, and nothing more is asked for', async t => {
  let written = 'You slept through it again.', status = 'running';
  const {asked, played, window} = await speaking(t, () => ({status, outputs: {reply: written}}));
  await waitFor(() => played.length === 1);
  window.document.querySelector('#stop').click();
  written += ' The alarm has given up on you.';
  await new Promise(resolve => setTimeout(resolve, 250));
  status = 'stopped';
  await waitFor(() => window.document.querySelector('#stop').disabled);
  assert.deepEqual([asked.length, played.length], [1, 1]);
});

test('a tool request is not spoken as a reply', async t => {
  const {asked, window} = await speaking(t, () => ({outputs: {reply: 'Handing that to the timer tool.'},
    tool: {name: 'timer', arguments: {action: 'status'}}}));
  await waitFor(() => !window.document.querySelector('#send').disabled);
  await new Promise(resolve => setTimeout(resolve, 200));
  assert.ok(!asked.includes('Handing that to the timer tool.'));
});
