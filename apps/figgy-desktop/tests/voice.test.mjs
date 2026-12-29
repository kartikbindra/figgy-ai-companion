import assert from 'node:assert/strict';
import { test } from 'node:test';
import { RATE, createQueue, readPieces } from '../renderer/voice.js';

const second = RATE;

function framed(wait, samples) {
  const view = new DataView(new ArrayBuffer(8 + samples.length * 2));
  view.setUint32(0, samples.length * 2, true);
  view.setFloat32(4, wait, true);
  samples.forEach((sample, index) => view.setInt16(8 + index * 2, sample, true));
  return new Uint8Array(view.buffer);
}

function arriving(bytes, size) {
  return new ReadableStream({start(stream) {
    for (let at = 0; at < bytes.length; at += size) stream.enqueue(bytes.slice(at, at + size));
    stream.close();
  }});
}

async function collect(stream) {
  const pieces = [];
  for await (const {wait, sound} of readPieces(stream)) pieces.push([wait, [...sound].map(value => value * 32768)]);
  return pieces;
}

test('pieces are read however the network cuts them', async () => {
  const bytes = new Uint8Array([...framed(.5, [1, -2, 32767]), ...framed(0, [-32768])]);
  for (const size of [1, 3, 8, 11, 100]) assert.deepEqual(await collect(arriving(bytes, size)), [[.5, [1, -2, 32767]], [0, [-32768]]]);
});

test('a voice that breaks off is an error, not a short sentence', async () => {
  await assert.rejects(collect(arriving(framed(0, [1, 2, 3]).slice(0, 11), 4)), /stopped before the end/);
});

function stage() {
  const placed = [], started = [];
  const context = {
    currentTime: 0,
    createBuffer: (_channels, length) => ({length, getChannelData: () => new Float32Array(length)}),
    createBufferSource: () => ({
      connect() {}, disconnect() {},
      start(at) { this.at = Math.round(at * 1000) / 1000; placed.push(this); },
      stop() { placed.splice(placed.indexOf(this), 1); },
    }),
  };
  const queue = createQueue(context, {}, ago => started.push(ago));
  return {context, queue, placed, started, times: () => placed.map(source => source.at),
    add: (seconds, wait = 0) => queue.add({wait, sound: new Float32Array(seconds * second)})};
}

test('he waits as long as the first piece says, and the rest follows without a gap', () => {
  const {context, queue, add, times} = stage();
  queue.nextSentence();
  add(.4, .6);
  assert.deepEqual(times(), [.6]);
  context.currentTime = .7;
  add(1.2);
  add(1.2);
  assert.deepEqual(times(), [.6, 1, 2.2]);
  queue.stop();
});

test('a later piece moves a start that has not come yet', () => {
  const {context, queue, add, times} = stage();
  queue.nextSentence();
  add(.4, 2);
  context.currentTime = .5;
  add(1.2, .1);
  assert.deepEqual(times(), [.6, 1]);
  queue.stop();
});

test('after running dry he waits once, for the time the piece asks', () => {
  const {context, queue, add, times} = stage();
  queue.nextSentence();
  add(.4, .1);
  context.currentTime = 1;
  add(1.2, .5);
  add(1.2, 0);
  assert.deepEqual(times(), [.1, 1.5, 2.7]);
  queue.stop();
});

test('the next sentence starts where the last one ends, and never moves it', () => {
  const {context, queue, add, times} = stage();
  queue.nextSentence();
  add(2, .1);
  context.currentTime = .5;
  queue.nextSentence();
  add(.4, 0);
  add(1.2, 0);
  assert.deepEqual(times(), [.1, 2.1, 2.5]);
  queue.stop();
});

test('the app hears about the first sound once, and stopping ends the wait', async () => {
  const {queue, add, placed, started} = stage();
  queue.nextSentence();
  add(.4, .05);
  add(.4, .04);
  await new Promise(resolve => setTimeout(resolve, 120));
  assert.equal(started.length, 1);
  let done = false;
  const finished = queue.finished().then(() => { done = true; });
  await Promise.resolve();
  assert.equal(done, false);
  queue.stop();
  await finished;
  assert.equal(placed.length, 0);
  add(.4);
  assert.equal(placed.length, 0);
});

test('a reply is finished when its last piece has been heard', async () => {
  const {queue, add, placed} = stage();
  queue.nextSentence();
  add(.4);
  add(.4);
  const finished = queue.finished();
  placed[0].onended();
  placed[1].onended();
  await finished;
  await queue.finished();
});
