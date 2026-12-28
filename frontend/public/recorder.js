// Runs in the browser's sound thread. Sends the microphone as 16-bit sound, 0.1 seconds at a time.
class Recorder extends AudioWorkletProcessor {
  constructor() {
    super()
    this.packet = new Int16Array(1600)
    this.filled = 0
  }
  process([input]) {
    for (const sample of input[0] ?? []) {
      this.packet[this.filled++] = Math.max(-1, Math.min(1, sample)) * 32767
      if (this.filled === this.packet.length) {
        this.port.postMessage(this.packet.slice())
        this.filled = 0
      }
    }
    return true
  }
}
registerProcessor('recorder', Recorder)
