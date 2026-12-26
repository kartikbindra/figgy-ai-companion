import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { build } from 'esbuild';
import { JSDOM } from 'jsdom';

const path = name => fileURLToPath(new URL(name, import.meta.url));
const reply = 'You slept through it again. The alarm has given up on you. Who can blame it?';

async function waitFor(predicate) {
  for (let tries = 0; tries < 120; tries++) {
    if (predicate()) return;
    await new Promise(resolve => setTimeout(resolve, 25));
  }
  assert.fail('The desktop did not finish the simulated step');
}

async function speaking(t) {
  const bundle = await build({entryPoints: [path('../renderer/app.js')], bundle: true, write: false, format: 'iife',
    plugins: [{name: 'native-window', setup(plugin) {
      plugin.onResolve({filter: /^\/vendor\/markdown-it\.mjs$/}, () => ({path: path('../node_modules/markdown-it/dist/browser/markdown-it.esm.min.mjs')}));
      plugin.onResolve({filter: /^\.\/mascot\.js$/}, () => ({path: 'mascot', namespace: 'test'}));
      plugin.onLoad({filter: /./, namespace: 'test'}, () => ({contents: 'export const createMascot = () => ({update(){},setPlaybackMeter(){}})'}));
    }}],
  });
  const {window} = new JSDOM(readFileSync(path('../renderer/index.html'), 'utf8'), {
    url: 'http://127.0.0.1:8798', runScripts: 'outside-only',
  });
  t.after(() => { window.dispatchEvent(new window.Event('pagehide')); window.close(); });
  window.AbortSignal = AbortSignal;
  const asked = [], played = [], sources = [];
  window.AudioContext = class {
    state = 'running';
    createGain() { return {connect() {}, gain: {}}; }
    createAnalyser() { return {connect() {}}; }
    async decodeAudioData(bytes) { return new TextDecoder().decode(bytes); }
    createBufferSource() {
      return {connect() {}, disconnect() {}, start() { played.push(this.buffer); sources.push(this); }, stop() { this.onended(); }};
    }
  };
  window.fetch = async (url, options) => {
    const body = options?.body ? JSON.parse(options.body) : undefined;
    switch (url) {
      case '/api/bootstrap': return Response.json({voices: {voices: {}}, turns: [],
        preferences: {speaker: true, rate: 1, volume: 80, theme: 'system', captions: true, motion: true}});
      case '/api/chat': return Response.json({id: 'fixture', persona: 'companion', status: 'complete',
        request: {prompt: 'Hello'}, outputs: {reply}, error: null});
      case '/api/speech': asked.push(body.text); return new Response(body.text);
      default: return new Response(null, {status: 404});
    }
  };
  window.eval(bundle.outputFiles[0].text);
  await waitFor(() => !window.document.querySelector('#send').disabled);
  window.document.querySelector('#message').value = 'Hello';
  window.document.querySelector('#composer').dispatchEvent(new window.Event('submit', {cancelable: true}));
  return {window, asked, played, sources};
}

test('the next sentence is synthesised while the first plays, and each plays once', async t => {
  const {asked, played, sources} = await speaking(t);
  await waitFor(() => played.length === 1 && asked.length === 2);
  sources[0].onended();
  await waitFor(() => played.length === 2 && asked.length === 3);
  sources[1].onended();
  await waitFor(() => played.length === 3);
  sources[2].onended();
  assert.equal(played.join(' '), reply);
  assert.deepEqual(asked, played);
});

test('stopping ends speech at once', async t => {
  const {window, played, asked} = await speaking(t);
  await waitFor(() => played.length === 1);
  window.document.querySelector('#stop').click();
  await new Promise(resolve => setTimeout(resolve, 100));
  assert.equal(played.length, 1);
  assert.ok(asked.length <= 2);
});
