const frameDuration = .04;
const speechEnd = Math.ceil(.96 / frameDuration);
const preRoll = Math.ceil(.28 / frameDuration);
const maxRecording = Math.floor(22 / frameDuration);
const minVoiced = Math.ceil(.24 / frameDuration);

export function detectUtterance() {
  let frames = [];
  let noise = .0009;
  let loud = 0;
  let quiet = 0;
  let voicedFrames = 0;
  let speaking = false;

  return samples => {
    let energy = 0;
    for (const sample of samples) energy += sample * sample;
    const rms = Math.sqrt(energy / samples.length);
    const voiced = rms > Math.max(.0022, noise * 3.2);
    if (!speaking && !voiced) noise = noise * .9 + rms * .1;
    loud = voiced ? loud + 1 : 0;
    quiet = voiced ? 0 : quiet + 1;
    frames.push(samples);

    if (!speaking && loud >= 2) {
      speaking = true;
      voicedFrames = loud;
    } else if (speaking && voiced) {
      voicedFrames++;
    }
    if (!speaking && frames.length > preRoll) frames.shift();
    if (speaking && (quiet >= speechEnd || frames.length >= maxRecording)) {
      const recording = voicedFrames >= minVoiced ? frames : undefined;
      frames = [];
      loud = quiet = voicedFrames = 0;
      speaking = false;
      return {rms, recording};
    }
    return {rms, speaking};
  };
}

export async function encodeMicrophoneAudio(frames, inputRate) {
  const length = frames.reduce((count, frame) => count + frame.length, 0);
  const targetRate = 16000;
  const offline = new OfflineAudioContext(1, Math.ceil(length * targetRate / inputRate), targetRate);
  const buffer = offline.createBuffer(1, length, inputRate);
  const samples = buffer.getChannelData(0);
  let offset = 0;
  for (const frame of frames) {
    samples.set(frame, offset);
    offset += frame.length;
  }
  const source = offline.createBufferSource();
  source.buffer = buffer;
  source.connect(offline.destination);
  source.start();
  const audio = (await offline.startRendering()).getChannelData(0);
  let peak = 0;
  for (const sample of audio) peak = Math.max(peak, Math.abs(sample));
  const gain = Math.min(8, Math.max(1, .65 / peak));
  const pcm = new DataView(new ArrayBuffer(audio.length * 2));
  for (let i = 0; i < audio.length; i++) {
    pcm.setInt16(i * 2, Math.round(Math.max(-1, Math.min(1, audio[i] * gain)) * 32767), true);
  }
  const bytes = new Uint8Array(pcm.buffer);
  let binary = '';
  for (let i = 0; i < bytes.length; i += 8192) binary += String.fromCharCode(...bytes.subarray(i, i + 8192));
  return btoa(binary);
}
