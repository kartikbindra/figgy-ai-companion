import assert from 'node:assert/strict';
import test from 'node:test';
import { closeTurn, dropVoice, markTurn, replied, silenceSeconds, speechAsked, startTurn, startVoice, transcribed }
  from '../renderer/timing.js';

function clock(context) {
  const time={now:0};
  context.mock.method(performance,'now',()=>time.now*1000);
  return time;
}

test('reads the silence wait from the utterance detector', () => {
  const wait=silenceSeconds();
  assert.ok(wait>=.3&&wait<=1.2,String(wait));
});

test('times a spoken turn from the end of speech to the first audio, once', context => {
  const time=clock(context), sent=[];
  const voice=startVoice();
  time.now=2;
  transcribed(voice);
  const turn=startTurn((id,timings)=>sent.push([id,timings]));
  dropVoice();
  time.now=5;
  speechAsked(turn);
  markTurn('speechEnd');
  time.now=6;
  markTurn('firstAudio');
  assert.deepEqual(sent,[]); // The first sentence plays before the reply is complete, and only then can it be saved.
  time.now=7;
  replied(turn,'abc');
  markTurn('firstAudio');
  closeTurn(turn);
  const silence=Math.round(silenceSeconds()*1000)/1000;
  assert.deepEqual(sent,[['abc',{microphone_seconds:2,silence_seconds:silence,reply_seconds:5,speech_seconds:1,
    first_audio_seconds:Math.round((silenceSeconds()+6)*1000)/1000}]]);
});

test('a typed message does not inherit an unused recording, and a silent turn still reports', context => {
  const time=clock(context), sent=[];
  transcribed(startVoice());
  dropVoice();
  const turn=startTurn((id,timings)=>sent.push(timings));
  time.now=1;
  replied(turn,'abc');
  closeTurn(turn);
  markTurn('firstAudio');
  assert.deepEqual(sent,[{reply_seconds:1}]);
});

test('a handheld turn times delivery and leaves out what it cannot know', context => {
  const time=clock(context), sent=[];
  const voice=startVoice({handheld:true});
  time.now=1;
  transcribed(voice);
  const turn=startTurn((id,timings)=>sent.push(timings));
  replied(turn,'abc');
  speechAsked(turn);
  time.now=4;
  markTurn('delivered');
  closeTurn(turn);
  assert.deepEqual(sent,[{microphone_seconds:1,reply_seconds:0,speech_seconds:3}]);
});
