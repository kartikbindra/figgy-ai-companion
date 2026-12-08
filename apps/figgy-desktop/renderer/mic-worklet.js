class FiggyMicrophone extends AudioWorkletProcessor {
  constructor() {
    super();
    this.samples = new Float32Array(Math.round(sampleRate * .04));
    this.offset = 0;
  }

  process(inputs) {
    const channel = inputs[0]?.[0];
    if (!channel) return true;
    let start = 0;
    while (start < channel.length) {
      const count = Math.min(channel.length - start, this.samples.length - this.offset);
      this.samples.set(channel.subarray(start, start + count), this.offset);
      this.offset += count;
      start += count;
      if (this.offset === this.samples.length) {
        this.port.postMessage(this.samples, [this.samples.buffer]);
        this.samples = new Float32Array(Math.round(sampleRate * .04));
        this.offset = 0;
      }
    }
    return true;
  }
}

registerProcessor('figgy-microphone', FiggyMicrophone);
