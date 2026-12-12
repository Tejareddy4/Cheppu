import { useEffect, useRef } from 'react';
import { Rive, Layout, Fit, Alignment } from '@rive-app/canvas';

// Photo avatar from /avatar.riv (Rive CLI project rive-first). Its view model has mouthOpen (0-100) and
// talking (bool, a canned loop; we keep it false and drive mouthOpen ourselves). One rAF loop sets mouthOpen
// and moves the wrapper for head pose / gestures (no React re-render per frame).
// Props: status (hook status), gesture ({type, id}), speech (hook ref), happy.

const OPEN = [0, 45, 100]; // mouthLevel 0 closed, 1 small, 2 wide

const GESTURE_MS = { nod: 900, shake: 800, laugh: 2000 };
const rnd = (a, b) => a + Math.random() * (b - a);

// Route the playing <audio> through an AnalyserNode. Only when the context is already running, so a blocked
// context can never silence the reply; otherwise the mouth falls back to the random cycle.
function tap(A, audio) {
  if (A.tapped === audio) return A.analyser;
  A.tapped = audio;
  A.analyser = null;
  try {
    const Ctx = window.AudioContext || window.webkitAudioContext;
    A.ctx = A.ctx || new Ctx();
    A.ctx.resume?.();
    if (A.ctx.state === 'running') {
      const src = A.ctx.createMediaElementSource(audio);
      const an = A.ctx.createAnalyser();
      an.fftSize = 1024;
      src.connect(an);
      an.connect(A.ctx.destination);
      A.analyser = an;
      A.buf = new Float32Array(an.fftSize);
    }
  } catch { /* no Web Audio: random cycle */ }
  return A.analyser;
}

// 0 closed, 1 small, 2 wide. Real audio: RMS in dB relative to a decaying peak. Else boundary/random cycle.
function mouthLevel(A, sp, now) {
  if (now - A.mouthAt < 70) return A.level;
  const secs = (now - A.mouthAt) / 1000;
  A.mouthAt = now;
  const an = sp.audio ? tap(A, sp.audio) : sp.analyser || null;
  if (an) {
    if (A.buf?.length !== an.fftSize) A.buf = new Float32Array(an.fftSize); // an analyser passed in (sp.analyser) never went through tap()
    an.getFloatTimeDomainData(A.buf);
    let sum = 0;
    for (let i = 0; i < A.buf.length; i++) sum += A.buf[i] * A.buf[i];
    const db = 20 * Math.log10(Math.sqrt(sum / A.buf.length) + 1e-9);
    if (sp) sp.level = Math.min(1, Math.sqrt(sum / A.buf.length) * 7);
    A.peak = Math.max(db, A.peak - 8 * Math.min(secs, 0.5), -45);
    const rel = db - A.peak;
    A.level = db < -48 || (sp.audio && sp.audio.paused) ? 0 : rel > -4 ? 2 : rel > -12 ? 1 : 0;
  } else {
    const word = now - sp.boundaryAt < 160;
    const r = Math.random();
    A.level = word ? (r < 0.6 ? 2 : 1) : r < 0.25 ? 0 : r < 0.65 ? 1 : 2;
    if (sp) sp.level = now - sp.boundaryAt < 180 ? 0.55 : 0.08;
  }
  return A.level;
}


export default function Avatar({ status, gesture, speech, happy }) {
  const canvas = useRef(null);
  const wrap = useRef(null);
  const live = useRef({});
  live.current = { status, happy, speech };
  const st = useRef({ g: null, prev: '', nextNod: 0, mouthAt: 0, level: 0, peak: -45, open: 0, rot: 0, tx: 0, ty: 0 });

  useEffect(() => {
    if (gesture) st.current.g = { type: gesture.type, start: performance.now(), dur: GESTURE_MS[gesture.type] || 900 };
  }, [gesture]);

  useEffect(() => {
    const mq = window.matchMedia('(prefers-reduced-motion: reduce)');
    const A = st.current;
    let vm = null;
    const r = new Rive({
      src: '/avatar.riv',
      canvas: canvas.current,
      stateMachines: 'State Machine 1',
      autoplay: true,
      autoBind: true,
      layout: new Layout({ fit: Fit.Contain, alignment: Alignment.Center }),
      onLoad: () => {
        r.resizeDrawingSurfaceToCanvas();
        vm = r.viewModelInstance;
        const talking = vm?.boolean('talking');
        if (talking) talking.value = false;
        vm = vm?.number('mouthOpen') || null;
      },
    });
    const onResize = () => r.resizeDrawingSurfaceToCanvas();
    window.addEventListener('resize', onResize);

    let raf;
    let last = performance.now();
    const tick = (now) => {
      const dt = Math.min(0.1, (now - last) / 1000);
      last = now;
      const t = now / 1000;
      const { status: s, speech: sp } = live.current;
      const k = Math.min(1, dt * 7);

      if (s !== A.prev) { A.prev = s; A.nextNod = now + rnd(2500, 5500); }

      // head pose per status, applied to the wrapper
      let rot = 0, tx = 0, ty = 0;
      if (s === 'listening') rot = -2 + Math.sin(t * 0.5) * 0.5;
      else if (s === 'thinking') rot = 2;
      else if (s === 'speaking') { rot = Math.sin(t * 2.1) * 0.8; ty = Math.sin(t * 5.2) * 0.8; }
      else { rot = Math.sin(t * 0.6) * 0.6; tx = Math.sin(t * 0.4) * 0.6; }
      if (s === 'listening' && !A.g && now > A.nextNod) {
        A.g = { type: 'nod', start: now, dur: 700, amp: 0.5 };
        A.nextNod = now + rnd(4000, 7000);
      }

      let target = 0;
      if (A.g) {
        const p = (now - A.g.start) / A.g.dur;
        if (p >= 1) A.g = null;
        else if (A.g.type === 'nod') ty += Math.abs(Math.sin(p * Math.PI * 2)) * 5 * (A.g.amp || 1);
        else if (A.g.type === 'shake') { rot += Math.sin(p * Math.PI * 4) * (1 - p * 0.3) * 4; tx += Math.sin(p * Math.PI * 4) * 3; }
        else if (A.g.type === 'laugh') { ty -= Math.abs(Math.sin(p * Math.PI * 7)) * 3; target = Math.floor(p * 12) % 2 ? 35 : 80; }
      }
      if (s === 'speaking' && sp) target = OPEN[mouthLevel(A, sp, now)];

      // ease the mouth; the blend state in the file maps 0-100 straight to the jaw pose
      A.open += (target - A.open) * Math.min(1, dt * 18);
      if (vm) vm.value = A.open;

      if (mq.matches) { rot = 0; tx = 0; ty = 0; } // prefers-reduced-motion: lips only
      A.rot += (rot - A.rot) * k; A.tx += (tx - A.tx) * k; A.ty += (ty - A.ty) * k;
      if (wrap.current) wrap.current.style.transform = `translate(${A.tx.toFixed(2)}px, ${A.ty.toFixed(2)}px) rotate(${A.rot.toFixed(2)}deg)`;
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => {
      cancelAnimationFrame(raf);
      window.removeEventListener('resize', onResize);
      r.cleanup();
    };
  }, []);

  return (
    <div className="avatar" aria-hidden="true">
      <div ref={wrap} style={{ height: '100%', aspectRatio: '1', margin: '0 auto', transformOrigin: '50% 90%' }}>
        <canvas ref={canvas} style={{ width: '100%', height: '100%', borderRadius: 12, display: 'block' }} />
      </div>
    </div>
  );
}
