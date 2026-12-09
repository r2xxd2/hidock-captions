class MonoPcm extends AudioWorkletProcessor {
  constructor() {
    super();
    this.samples = new DataView(new ArrayBuffer(3200));
    this.offset = 0;
  }

  process(inputs) {
    for (const sample of inputs[0]?.[0] ?? []) {
      const value = Math.max(-1, Math.min(1, sample));
      this.samples.setInt16(this.offset, value * (value < 0 ? 32768 : 32767), true);
      this.offset += 2;
      if (this.offset === this.samples.byteLength) {
        this.port.postMessage(this.samples.buffer, [this.samples.buffer]);
        this.samples = new DataView(new ArrayBuffer(3200));
        this.offset = 0;
      }
    }
    return true;
  }
}

registerProcessor("mono-pcm", MonoPcm);
