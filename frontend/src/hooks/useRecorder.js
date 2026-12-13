import { useRef, useCallback } from 'react';

// Local endpointing (ported from the Tourism widget): noise floor from the first ~350 ms,
// voiced = rms > max(0.012, floor * 2.2), "talking" after 180 ms voiced, stop on 900 ms of silence.
const NOISE_MS = 350;
const MIN_RMS = 0.012;
const NOISE_MULT = 2.2;
const TALK_MS = 180;
const END_SILENCE_MS = 900;
const MAX_MS = 20000;
const NO_SPEECH_MS = 8000;
const TARGET_RATE = 16000;

// One AudioContext for capture and the earcon (browsers cap how many can exist).
let shared = null;
function audioCtx() {
  if (!shared || shared.state === 'closed') {
    const Ctx = window.AudioContext || window.webkitAudioContext;
    shared = new Ctx();
  }
  shared.resume?.().catch(() => {});
  return shared;
}

// "Got it": two quiet sine tones (660 then 990 Hz, 60 ms apart, ~0.2 s).
export function playEarcon() {
  try {
    const ctx = audioCtx();
    const t = ctx.currentTime;
    const g = ctx.createGain();
    g.gain.setValueAtTime(0.0001, t);
    g.gain.exponentialRampToValueAtTime(0.045, t + 0.012);
    g.gain.exponentialRampToValueAtTime(0.0001, t + 0.2);
    g.connect(ctx.destination);
    [660, 990].forEach((f, i) => {
      const o = ctx.createOscillator();
      o.type = 'sine';
      o.frequency.value = f;
      o.connect(g);
      o.start(t + i * 0.06);
      o.stop(t + 0.22);
    });
  } catch { /* no sound is fine */ }
}

// Float32 chunks -> 16 kHz mono 16-bit WAV (window-average downsample = cheap low-pass).
function encodeWav(chunks, rate) {
  const len = chunks.reduce((n, c) => n + c.length, 0);
  const data = new Float32Array(len);
  let o = 0;
  chunks.forEach((c) => { data.set(c, o); o += c.length; });
  const ratio = rate / TARGET_RATE;
  const n = Math.floor(len / ratio);
  const buf = new ArrayBuffer(44 + n * 2);
  const dv = new DataView(buf);
  const str = (off, s) => { for (let k = 0; k < s.length; k++) dv.setUint8(off + k, s.charCodeAt(k)); };
  str(0, 'RIFF'); dv.setUint32(4, 36 + n * 2, true); str(8, 'WAVE'); str(12, 'fmt ');
  dv.setUint32(16, 16, true); dv.setUint16(20, 1, true); dv.setUint16(22, 1, true);
  dv.setUint32(24, TARGET_RATE, true); dv.setUint32(28, TARGET_RATE * 2, true);
  dv.setUint16(32, 2, true); dv.setUint16(34, 16, true); str(36, 'data'); dv.setUint32(40, n * 2, true);
  for (let i = 0; i < n; i++) {
    const a = Math.floor(i * ratio);
    const b = Math.min(len, Math.floor((i + 1) * ratio));
    let sum = 0;
    for (let j = a; j < b; j++) sum += data[j];
    const v = Math.max(-1, Math.min(1, b > a ? sum / (b - a) : data[a] || 0));
    dv.setInt16(44 + i * 2, v < 0 ? v * 0x8000 : v * 0x7fff, true);
  }
  return new Blob([buf], { type: 'audio/wav' });
}

// record({ onEnd }) resolves { blob } (audio/wav) | { silence: true } | { cancelled: true }; rejects on mic errors.
// onEnd fires once, the moment end-of-speech is detected locally (before the caller uploads).
// Audio lives only in memory for the duration of the call; nothing is persisted.
export function useRecorder() {
  const stopRef = useRef(null);
  const request = useRef(0);
  const level = useRef(0);

  const record = useCallback(async ({ onEnd } = {}) => {
    stopRef.current?.('cancel');
    const mine = ++request.current;
    if (!navigator.mediaDevices?.getUserMedia || !(window.AudioContext || window.webkitAudioContext)) {
      const e = new Error('Recording unsupported');
      e.name = 'NotFoundError';
      throw e;
    }
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 },
      });
    } catch (error) {
      if (mine !== request.current) return { cancelled: true };
      throw error;
    }
    if (mine !== request.current) {
      stream.getTracks().forEach((track) => track.stop());
      return { cancelled: true };
    }
    return new Promise((resolve) => {
      const ctx = audioCtx();
      const source = ctx.createMediaStreamSource(stream);
      const proc = ctx.createScriptProcessor(4096, 1, 1);
      const chunks = [];
      let total = 0, voiced = 0, silence = 0, noise = 0;
      let talking = false;
      let finished = false;

      const finish = (why) => {
        if (finished) return;
        finished = true;
        stopRef.current = null;
        try { source.disconnect(); proc.disconnect(); } catch { /* already gone */ }
        proc.onaudioprocess = null;
        stream.getTracks().forEach((t) => t.stop());
        if (why === 'cancel') return resolve({ cancelled: true });
        // manual stop sends whatever was captured; auto stops need real speech
        if (why === 'manual' ? total < 300 : !talking) return resolve({ silence: true });
        try { onEnd?.(); } catch { /* feedback only */ }
        resolve({ blob: encodeWav(chunks, ctx.sampleRate) });
      };
      stopRef.current = finish;

      proc.onaudioprocess = (e) => {
        if (finished) return;
        const d = e.inputBuffer.getChannelData(0);
        let s = 0;
        for (let i = 0; i < d.length; i++) s += d[i] * d[i];
        const rms = Math.sqrt(s / d.length);
        level.current = rms;
        const ms = (d.length / ctx.sampleRate) * 1000;
        chunks.push(new Float32Array(d));
        total += ms;
        if (total <= NOISE_MS) { noise = Math.max(noise, rms); return; }
        if (rms > Math.max(MIN_RMS, noise * NOISE_MULT)) {
          voiced += ms;
          silence = 0;
          if (voiced > TALK_MS) talking = true;
        } else if (talking) silence += ms;
        if (talking && silence > END_SILENCE_MS) finish('endpoint');
        else if (total > MAX_MS) finish('max');
        else if (!talking && total > NO_SPEECH_MS) finish('nospeech');
      };
      source.connect(proc);
      proc.connect(ctx.destination); // ScriptProcessor only runs when connected; it outputs silence
    });
  }, []);

  const stop = useCallback(() => { request.current++; stopRef.current?.('manual'); }, []);
  const cancel = useCallback(() => { request.current++; stopRef.current?.('cancel'); }, []);
  return { record, stop, cancel, level };
}
