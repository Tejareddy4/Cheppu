class CheppuLiveMic extends AudioWorkletProcessor {
  process(inputs) {
    const channel = inputs[0]?.[0];
    if (!channel) return true;
    const out = new Int16Array(channel.length);
    for (let i = 0; i < channel.length; i++) out[i] = Math.max(-32768, Math.min(32767, channel[i] * (channel[i] < 0 ? 32768 : 32767)));
    this.port.postMessage(out.buffer, [out.buffer]);
    return true;
  }
}
registerProcessor('cheppu-live-mic', CheppuLiveMic);
