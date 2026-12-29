// Plays the voice as it arrives in small pieces, without a break between them.
export const RATE=24000; // The voice's own rate. An audio context at another rate would convert each piece alone, which clicks.
const SOON=.03; // Seconds the browser needs to start a sound on time.

// Reads the pieces of a reply: 4 bytes for the size, 4 for the seconds to wait before starting, then 16-bit sound.
export async function* readPieces(stream) {
  const reader=stream.getReader();
  let bytes=new Uint8Array(0);
  try {
    for(;;) {
      const view=new DataView(bytes.buffer,bytes.byteOffset,bytes.byteLength);
      if(bytes.length>=8&&bytes.length>=8+view.getUint32(0,true)) {
        const size=view.getUint32(0,true), sound=new Float32Array(size/2);
        for(let i=0;i<sound.length;i++) sound[i]=view.getInt16(8+i*2,true)/32768;
        yield {wait:view.getFloat32(4,true),sound};
        bytes=bytes.subarray(8+size);
        continue;
      }
      const {done,value}=await reader.read();
      if(done) {
        if(bytes.length) throw new Error('The voice stopped before the end of the sentence.');
        return;
      }
      const joined=new Uint8Array(bytes.length+value.length);
      joined.set(bytes);
      joined.set(value,bytes.length);
      bytes=joined;
    }
  } finally {
    void reader.cancel().catch(()=>{});
  }
}

// One reply. Pieces play one after another. A sentence that has not started yet moves when a later piece brings a better
// estimate of how long to wait, and a sentence that ran dry waits again instead of stopping several times.
export function createQueue(context,output,onStart=()=>{}) {
  const sources=new Map(); // Each sound still to end, with what to call then
  let free=0, sentence=[], after=0, startTimer, started=false, closed=false;

  function place(piece,at) {
    const source=context.createBufferSource();
    source.buffer=piece.buffer;
    source.connect(output);
    source.onended=()=>{
      source.disconnect();
      const ended=sources.get(source);
      sources.delete(source);
      ended.forEach(done=>done());
    };
    source.start(at/RATE);
    sources.set(source,[]);
    Object.assign(piece,{source,at});
    free=at+piece.length;
  }

  function lift(source) {
    source.onended=null;
    source.stop();
    source.disconnect();
    sources.delete(source);
  }

  // Tells the app when the first sound is heard. A hidden window's timers can be late, so it also says by how much.
  function announce(at) {
    clearTimeout(startTimer);
    startTimer=setTimeout(()=>{started=true;onStart(Math.max(0,context.currentTime-at/RATE));},Math.max(0,at/RATE-context.currentTime)*1000);
  }

  return {
    nextSentence() {
      sentence=[];
      after=free;
    },
    add({sound,wait}) {
      if(closed||!sound.length) return;
      const buffer=context.createBuffer(1,sound.length,RATE);
      buffer.getChannelData(0).set(sound);
      const piece={buffer,length:sound.length}, sample=seconds=>Math.ceil((context.currentTime+seconds)*RATE);
      const soonest=sample(SOON), wanted=sample(Math.max(wait,SOON));
      sentence.push(piece);
      if(sentence.length>1&&sentence[0].at<=soonest) return place(piece,free>=soonest?free:wanted);
      // Nothing of this sentence has been heard, so all of it can still move.
      for(const {source} of sentence) if(source) lift(source);
      free=Math.max(after,wanted);
      for(const each of sentence) place(each,free);
      if(!started) announce(sentence[0].at);
    },
    // Resolves when everything added so far has been heard.
    finished() {
      const last=[...sources.values()].at(-1);
      return last?new Promise(done=>last.push(done)):Promise.resolve();
    },
    stop() {
      closed=true;
      clearTimeout(startTimer);
      const waiting=[...sources.values()].flat();
      [...sources.keys()].forEach(lift);
      waiting.forEach(done=>done());
    },
  };
}
