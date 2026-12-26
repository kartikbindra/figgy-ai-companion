import assert from 'node:assert/strict';
import test from 'node:test';
import { detectUtterance } from '../renderer/microphone.js';

const silence = new Float32Array(64);
const speech = new Float32Array(64).fill(.035);

test('captures the beginning of speech and waits through a short pause', () => {
  const analyze = detectUtterance();
  for (let i = 0; i < 10; i++) assert.equal(analyze(silence).recording, undefined);
  assert.equal(analyze(speech).speaking, false);
  assert.equal(analyze(speech).speaking, true);
  for (let i = 0; i < 10; i++) assert.equal(analyze(silence).recording, undefined);
  for (let i = 0; i < 5; i++) assert.equal(analyze(speech).speaking, true);
  let recording;
  for (let i = 0; i < 30 && !recording; i++) ({recording} = analyze(silence));
  assert.ok(recording.length > 23);
  assert.equal(recording[0], silence);
  assert.equal(recording.filter(frame => frame === speech).length, 7);
  assert.equal(analyze(silence).speaking, false);
});

test('ignores silence and short noises, and caps sustained audio', () => {
  const analyze = detectUtterance();
  for (let i = 0; i < 600; i++) assert.equal(analyze(silence).recording, undefined);
  for (let i = 0; i < 3; i++) assert.equal(analyze(speech).recording, undefined);
  for (let i = 0; i < 40; i++) assert.equal(analyze(silence).recording, undefined);
  let recording;
  for (let i = 0; i < 600 && !recording; i++) ({recording} = analyze(speech));
  assert.ok(recording.length <= 550);
  assert.equal(analyze(silence).speaking, false);
});

test('keeps recording through a 0.4 second pause and ends after about 0.55 seconds of quiet', () => {
  const analyze = detectUtterance();
  for (let i = 0; i < 10; i++) analyze(speech);
  for (let i = 0; i < 10; i++) assert.equal(analyze(silence).recording, undefined); // 40 ms frames
  for (let i = 0; i < 10; i++) assert.equal(analyze(speech).speaking, true);
  let frames = 0, recording;
  while (!recording && frames < 40) { ({recording} = analyze(silence)); frames++; }
  assert.equal(frames, 14);
  assert.equal(recording.filter(frame => frame === speech).length, 20);
});
