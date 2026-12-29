// Time the renderer's part of a turn, for the turn's stored metrics.
import { detectUtterance } from './microphone.js';

const frameSeconds=.04;
let heard, current;

const since=start=>(performance.now()-start)/1000;

// Ask the detector how much quiet ends an utterance, so that the figure follows its setting.
export function silenceSeconds() {
  const analyze=detectUtterance();
  const speech=new Float32Array(64).fill(.1), silence=new Float32Array(64);
  for(let i=0;i<25;i++) analyze(speech);
  for(let frames=1;frames<=250;frames++) if(analyze(silence).recording) return frames*frameSeconds;
}

// Call when a recording arrives. A handheld records on its own, so its silence wait is unknown here.
export function startVoice({handheld=false}={}) {
  return {start:performance.now(),silence:handheld?undefined:silenceSeconds()};
}

export function transcribed(voice) {
  voice.microphone=since(voice.start);
  heard=voice;
}

// A recording that did not become a chat message must not be counted with a later typed one.
export function dropVoice() {
  heard=undefined;
}

export function startTurn(send) {
  const turn={voice:heard,sent:performance.now(),send,timings:{}};
  heard=undefined;
  current=undefined;
  if(turn.voice){
    turn.timings.microphone_seconds=turn.voice.microphone;
    if(turn.voice.silence!==undefined) turn.timings.silence_seconds=turn.voice.silence;
  }
  return turn;
}

// The first sentence went to the voice. That can be long before the reply is complete.
export function speechAsked(turn) {
  turn.asked=performance.now();
  current=turn;
}

export function replied(turn,id) {
  turn.id=id;
  turn.timings.reply_seconds=since(turn.sent);
  if(turn.heard) finish(turn);
}

// 'firstAudio' when this computer starts to play, 'delivered' when the handheld can fetch the first sentence.
// `ago` is how many seconds earlier it happened.
export function markTurn(stage,ago=0) {
  if(!current||current.heard||!['firstAudio','delivered'].includes(stage)) return;
  const {voice,timings,asked}=current;
  timings.speech_seconds=since(asked)-ago;
  if(stage==='firstAudio'&&voice?.silence!==undefined) timings.first_audio_seconds=voice.silence+since(voice.start)-ago;
  current.heard=true;
  if(current.id) finish(current); // Timings can only be saved with a finished reply.
}

// Send what was measured if no audio started.
export function closeTurn(turn) {
  if(turn.id&&!turn.closed) finish(turn);
}

function finish(turn) {
  turn.closed=true;
  if(current===turn) current=undefined;
  turn.send(turn.id,Object.fromEntries(Object.entries(turn.timings).map(([key,value])=>[key,Math.round(value*1000)/1000])));
}
