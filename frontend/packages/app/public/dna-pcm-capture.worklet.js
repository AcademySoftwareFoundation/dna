/* global AudioWorkletProcessor, registerProcessor */
// Runs on the audio thread. Mixes the microphone down to mono and posts it to
// the main thread in ~43 ms batches (2048 samples at 48 kHz) at the context's
// own sample rate. Resampling to 16 kHz happens on the main thread, where it
// can be shared and tested; this file has to stay dependency-free plain JS
// because worklet modules are loaded by URL, outside the app bundle. It is
// loaded by src/inRoom/inRoomRecorder.ts.
const BATCH_SAMPLES = 2048;

class PcmCaptureProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.batch = new Float32Array(BATCH_SAMPLES);
    this.length = 0;
  }

  process(inputs) {
    const channels = inputs[0];
    if (!channels || channels.length === 0) return true;
    const frames = channels[0].length;
    for (let i = 0; i < frames; i++) {
      let sum = 0;
      for (let c = 0; c < channels.length; c++) sum += channels[c][i];
      this.batch[this.length++] = sum / channels.length;
      if (this.length === BATCH_SAMPLES) {
        this.port.postMessage(this.batch, [this.batch.buffer]);
        this.batch = new Float32Array(BATCH_SAMPLES);
        this.length = 0;
      }
    }
    return true;
  }
}

registerProcessor('dna-pcm-capture', PcmCaptureProcessor);
