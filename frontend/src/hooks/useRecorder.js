import { useRef, useCallback } from 'react';

const RMS_VOICE = 0.02; // above this = speech
const END_SILENCE_MS = 1500; // silence after speech -> stop
const NO_SPEECH_MS = 8000; // no speech at all -> give up
const MAX_MS = 30000;

// record() resolves { blob } | { silence: true } | { cancelled: true }; rejects on mic errors.
// Audio lives only in memory for the duration of the call; nothing is persisted.
export function useRecorder() {
  const stopRef = useRef(null);

  const record = useCallback(async () => {
    if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) {
      const e = new Error('Recording unsupported');
      e.name = 'NotFoundError';
      throw e;
    }
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    return new Promise((resolve) => {
      const ctx = new (window.AudioContext || window.webkitAudioContext)();
      ctx.resume().catch(() => {});
      const an = ctx.createAnalyser();
      an.fftSize = 1024;
      ctx.createMediaStreamSource(stream).connect(an);
      const buf = new Float32Array(an.fftSize);

      const mimeType = MediaRecorder.isTypeSupported('audio/webm') ? 'audio/webm' : '';
      const rec = new MediaRecorder(stream, mimeType ? { mimeType } : undefined);
      const chunks = [];
      let heard = false;
      let lastVoice = 0;
      let reason = null;
      const t0 = Date.now();

      rec.ondataavailable = (e) => e.data.size && chunks.push(e.data);
      rec.onstop = () => {
        clearInterval(timer);
        stopRef.current = null;
        stream.getTracks().forEach((t) => t.stop());
        ctx.close().catch(() => {});
        if (reason === 'cancel') return resolve({ cancelled: true });
        if (!heard) return resolve({ silence: true });
        resolve({ blob: new Blob(chunks, { type: rec.mimeType || 'audio/webm' }) });
      };

      const stop = (why) => {
        if (reason) return;
        reason = why;
        if (rec.state !== 'inactive') rec.stop();
      };
      stopRef.current = stop;

      const timer = setInterval(() => {
        an.getFloatTimeDomainData(buf);
        let sum = 0;
        for (let i = 0; i < buf.length; i++) sum += buf[i] * buf[i];
        const now = Date.now();
        if (Math.sqrt(sum / buf.length) > RMS_VOICE) {
          heard = true;
          lastVoice = now;
        }
        if (heard && now - lastVoice > END_SILENCE_MS) stop('endpoint');
        else if (!heard && now - t0 > NO_SPEECH_MS) stop('nospeech');
        else if (now - t0 > MAX_MS) stop('max');
      }, 100);

      rec.start();
    });
  }, []);

  const stop = useCallback(() => stopRef.current?.('manual'), []);
  const cancel = useCallback(() => stopRef.current?.('cancel'), []);
  return { record, stop, cancel };
}
