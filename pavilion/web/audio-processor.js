class PavilionAudioCapture extends AudioWorkletProcessor {
  constructor(options) {
    super();
    this.interrupt = Boolean(options.processorOptions?.interrupt);
    this.limit = 45 * sampleRate;
    this.recorded = 0;
    this.loud = 0;
    if (!this.interrupt) {
      // Reserve the WAV header. A single ownership transfer avoids thousands
      // of main-thread callbacks and a second full-length recording buffer.
      this.buffer = new ArrayBuffer(44 + this.limit * 2);
      this.samples = new DataView(this.buffer, 44);
      this.port.onmessage = () => {
        this.port.postMessage({ buffer: this.buffer, frames: this.recorded }, [this.buffer]);
        this.samples = null;
      };
    }
  }

  process(inputs) {
    const samples = inputs[0]?.[0];
    if (!samples) return true;
    if (this.interrupt) {
      // Tap the microphone only for energy. Never forward samples in this mode.
      let energy = 0;
      for (const value of samples) energy += value * value;
      if (energy > samples.length * 0.025 ** 2) this.loud += samples.length;
      else this.loud = Math.max(0, this.loud - 2 * samples.length);
      if (this.loud >= sampleRate * 0.16) {
        this.port.postMessage("interrupt");
        return false;
      }
      return true;
    }
    if (!this.samples) return false;
    for (const sample of samples) {
      if (this.recorded >= this.limit) break;
      this.samples.setInt16(2 * this.recorded++, Math.round(Math.min(1, Math.max(-1, sample)) * 32767), true);
    }
    return true;
  }
}

registerProcessor("pavilion-audio", PavilionAudioCapture);
