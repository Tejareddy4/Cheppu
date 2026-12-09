import { useEffect, useRef } from 'react';

// Original 2D SVG "clerk". Everything animates from one rAF loop that writes SVG attributes directly
// (no React re-render per frame). Props: status (hook status), gesture ({type, id}), speech (hook ref), happy.

const MOUTH = {
  closed: { d: 'M87 139 Q100 146 113 139', fill: 'none', t: '' },
  smile: { d: 'M84 135 Q100 153 116 135', fill: 'none', t: '' },
  small: { d: 'M90 138 Q100 136 110 138 Q100 150 90 138 Z', fill: '#5a1f1f', t: 'M93 138.5 Q100 137.3 107 138.5 L106 141 Q100 140 94 141 Z' },
  wide: { d: 'M86 136 Q100 133 114 136 Q112 158 100 158 Q88 158 86 136 Z', fill: '#5a1f1f', t: 'M89 136.5 Q100 134 111 136.5 L110 141 Q100 139 90 141 Z' },
  laugh: { d: 'M82 134 Q100 140 118 134 Q114 161 100 161 Q86 161 82 134 Z', fill: '#5a1f1f', t: 'M85 134.5 Q100 140 115 134.5 L113 141 Q100 146 87 141 Z' },
};
const LEVELS = ['closed', 'small', 'wide'];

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
  const el = useRef({});
  const live = useRef({});
  live.current = { status, happy, speech };
  const st = useRef({
    g: null, prev: '', nextBlink: 0, blinkAt: -1, nextNod: 0, mouthAt: 0, level: 0, peak: -45,
    rot: 0, tx: 0, ty: 0, brow: 0, px: 0, py: 0, shape: '',
  });
  const ref = (k) => (n) => { el.current[k] = n; };

  useEffect(() => {
    if (gesture) st.current.g = { type: gesture.type, start: performance.now(), dur: GESTURE_MS[gesture.type] || 900 };
  }, [gesture]);

  useEffect(() => {
    const mq = window.matchMedia('(prefers-reduced-motion: reduce)');
    const A = st.current;
    let raf;
    let last = performance.now();
    A.nextBlink = last + rnd(3000, 6000);

    const tick = (now) => {
      const dt = Math.min(0.1, (now - last) / 1000);
      last = now;
      const t = now / 1000;
      const { status: s, happy: glad, speech: sp } = live.current;
      const calm = mq.matches;
      const k = Math.min(1, dt * 7);
      const E = el.current;
      // React can briefly clear callback refs while replacing the SVG between stages.
      if (!E.head || !E.body || !E.mouth || !E.teeth || !E.browL || !E.browR || !E.eyeL || !E.eyeR || !E.pupL || !E.pupR) {
        raf = requestAnimationFrame(tick);
        return;
      }

      if (s !== A.prev) { A.prev = s; A.nextNod = now + rnd(2500, 5500); }

      // pose targets per status
      let rot = 0, tx = 0, ty = 0, brow = 0, px = Math.sin(t * 0.7) * 0.8, py = 0, squint = 1;
      if (s === 'listening') { rot = -5 + Math.sin(t * 0.5) * 0.8; brow = -4; }
      else if (s === 'thinking') { rot = 4; px = 3.5; py = -3; brow = -2; }
      else if (s === 'speaking') { rot = Math.sin(t * 2.1) * 1.6; ty = Math.sin(t * 5.2) * 1.2; }
      else { rot = Math.sin(t * 0.6) * 1.2; tx = Math.sin(t * 0.4); }
      if (glad && s !== 'speaking') brow = -2;
      if (s === 'listening' && !A.g && now > A.nextNod) {
        A.g = { type: 'nod', start: now, dur: 700, amp: 0.5 };
        A.nextNod = now + rnd(4000, 7000);
      }

      // gesture envelope
      let laughing = false;
      let lp = 0;
      if (A.g) {
        const p = (now - A.g.start) / A.g.dur;
        if (p >= 1) A.g = null;
        else if (A.g.type === 'nod') ty += Math.abs(Math.sin(p * Math.PI * 2)) * 6 * (A.g.amp || 1);
        else if (A.g.type === 'shake') {
          rot += Math.sin(p * Math.PI * 4) * (1 - p * 0.3) * 9;
          tx += Math.sin(p * Math.PI * 4) * 3;
        } else if (A.g.type === 'laugh') {
          laughing = true; lp = p; squint = 0.45; brow = -3;
          ty += -Math.abs(Math.sin(p * Math.PI * 7)) * 3;
          rot += Math.sin(p * Math.PI * 5) * 2.5;
        }
      }
      // prefers-reduced-motion: blink + lips only
      if (calm) { rot = 0; tx = 0; ty = 0; brow = 0; px = 0; py = 0; }
      A.rot += (rot - A.rot) * k; A.tx += (tx - A.tx) * k; A.ty += (ty - A.ty) * k;
      A.brow += (brow - A.brow) * k; A.px += (px - A.px) * k; A.py += (py - A.py) * k;

      // blink every 3-6 s
      if (A.blinkAt < 0 && now > A.nextBlink) A.blinkAt = now;
      let open = squint;
      if (A.blinkAt >= 0) {
        const p = (now - A.blinkAt) / 160;
        if (p >= 1) { A.blinkAt = -1; A.nextBlink = now + rnd(3000, 6000); }
        else open = squint * (1 - 0.92 * Math.sin(p * Math.PI));
      }

      // mouth
      let shape;
      if (laughing) shape = Math.floor(lp * 12) % 2 ? 'smile' : 'laugh';
      else if (s === 'speaking') shape = LEVELS[mouthLevel(A, sp, now)];
      else shape = glad ? 'smile' : 'closed';
      if (shape !== A.shape) {
        A.shape = shape;
        const m = MOUTH[shape];
        E.mouth.setAttribute('d', m.d);
        E.mouth.setAttribute('fill', m.fill);
        E.teeth.setAttribute('d', m.t);
      }

      const f = (n) => n.toFixed(2);
      E.head.setAttribute('transform', `translate(${f(A.tx)} ${f(A.ty)}) rotate(${f(A.rot)} 100 190)`);
      E.body.setAttribute('transform', `translate(100 240) scale(1 ${(1 + (calm ? 0 : Math.sin(t * 1.6) * 0.008)).toFixed(4)}) translate(-100 -240)`);
      E.browL.setAttribute('transform', `translate(0 ${f(A.brow)})`);
      E.browR.setAttribute('transform', `translate(0 ${f(A.brow * (s === 'thinking' ? 2 : 1))})`);
      E.eyeL.setAttribute('transform', `translate(79 100) scale(1 ${open.toFixed(3)}) translate(-79 -100)`);
      E.eyeR.setAttribute('transform', `translate(121 100) scale(1 ${open.toFixed(3)}) translate(-121 -100)`);
      E.pupL.setAttribute('transform', `translate(${f(A.px)} ${f(A.py)})`);
      E.pupR.setAttribute('transform', `translate(${f(A.px)} ${f(A.py)})`);
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, []);

  const ink = '#1d1a19';
  const skin = '#c98d62';
  return (
    <div className="avatar" aria-hidden="true">
      <svg viewBox="0 0 200 240" height="100%">
        <g ref={ref('head')}>
          <rect x="85" y="140" width="30" height="55" rx="12" fill="#b47a52" />
          <ellipse cx="48" cy="108" rx="7" ry="11" fill={skin} />
          <ellipse cx="152" cy="108" rx="7" ry="11" fill={skin} />
          <ellipse cx="100" cy="104" rx="52" ry="62" fill={skin} />
          <path d="M46 100 Q38 36 100 32 Q162 36 154 100 Q150 70 128 62 Q100 54 76 64 Q52 72 46 100 Z" fill={ink} />
          <circle cx="70" cy="128" r="8" fill="#e0866a" opacity="0.25" />
          <circle cx="130" cy="128" r="8" fill="#e0866a" opacity="0.25" />
          <path ref={ref('browL')} d="M64 84 Q78 77 92 83" stroke={ink} strokeWidth="4.5" strokeLinecap="round" fill="none" />
          <path ref={ref('browR')} d="M108 83 Q122 77 136 84" stroke={ink} strokeWidth="4.5" strokeLinecap="round" fill="none" />
          {[['eyeL', 'pupL', 79], ['eyeR', 'pupR', 121]].map(([e, p, cx]) => (
            <g key={e} ref={ref(e)}>
              <ellipse cx={cx} cy="100" rx="10" ry="7" fill="#fff" />
              <g ref={ref(p)}>
                <circle cx={cx} cy="100" r="5" fill="#2a1a12" />
                <circle cx={cx + 2} cy="98" r="1.6" fill="#fff" />
              </g>
              <path d={`M${cx - 11} 99 Q${cx} 90 ${cx + 11} 99`} stroke="#2a1a12" strokeWidth="2" fill="none" strokeLinecap="round" />
            </g>
          ))}
          <path d="M100 106 L96 123 Q100 127 104 123" stroke="#a2683f" strokeWidth="2.5" fill="none" strokeLinecap="round" strokeLinejoin="round" />
          <path ref={ref('mouth')} d={MOUTH.closed.d} fill="none" stroke="#7a3b2e" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" />
          <path ref={ref('teeth')} d="" fill="#fff" />
        </g>
        <g ref={ref('body')}>
          <path d="M20 240 Q22 196 70 184 L130 184 Q178 196 180 240 Z" fill="#2f7f72" />
          <path d="M82 184 L100 208 L118 184 Z" fill="#f1e9dc" />
        </g>
      </svg>
    </div>
  );
}
