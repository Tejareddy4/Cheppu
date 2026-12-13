import { useEffect, useRef, useState } from 'react';
import { toast } from './components/Toasts.jsx';
import { useRecorder } from './hooks/useRecorder.js';
import { bcp, LANGS } from './languages.js';
import Icon from './components/Icon.jsx';
import { translate } from './siteLanguage.js';

/* Voice for ordinary forms: hear any text, speak into any field. The server does both when its speech keys work;
   otherwise the browser's own speech takes over, as in the kiosk. */

const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
let server = null, serverUntil = 0, browserListenUntil = 0;
const serverSpeech = (task = 'listen') => {
  if (Date.now() >= serverUntil) {
    serverUntil = Date.now() + 30000;
    server = fetch('/api/health', { signal: AbortSignal.timeout(3000) }).then((r) => r.ok ? r.json() : null)
      .catch(() => null);
  }
  return server.then((h) => !!(h?.[`speech_${task}`] ?? h?.speech ?? h?.sarvam));
};

// ---- speaking -----------------------------------------------------------------

// A silent clip played inside the tap: phones then allow the real audio that arrives a moment later.
const SILENCE = 'data:audio/wav;base64,UklGRiQAAABXQVZFZm10IBAAAAABAAEAgD4AAAB9AAACABAAZGF0YQAAAAA=';
const player = new Audio();
let turn = 0; // a newer speak() or hush() ends the older one
let release = null;
let pending = null;

export function hush() {
  turn += 1;
  player.pause();
  pending?.abort();
  window.speechSynthesis?.cancel();
  release?.();
}

const parts = (text) => { // sentences joined into pieces the server accepts
  const out = [''];
  for (const s of text.match(/[^.!?।\n]+[.!?।\n]*/g) || [text]) {
    let rest = s;
    while (rest.length) {
      const room = 600 - out.at(-1).length;
      if (!room) { out.push(''); continue; }
      const cut = rest.length > room ? (rest.lastIndexOf(' ', room) > 0 ? rest.lastIndexOf(' ', room) : room) : rest.length;
      out[out.length - 1] += rest.slice(0, cut);
      rest = rest.slice(cut);
      if (rest) out.push('');
    }
  }
  return out.map((s) => s.trim()).filter(Boolean);
};

const until = (start) => new Promise((done) => { release = done; start(done); });

const browserSay = (text, lang, rate) => until((done) => {
  const t = (en, te) => translate(lang, en, te);
  const ss = window.speechSynthesis;
  if (!ss) { toast.push(t('Audio is unavailable in this browser. You can read the reply on screen.', 'ఈ బ్రౌజర్‌లో ఆడియో అందుబాటులో లేదు. సమాధానాన్ని తెరపై చదవవచ్చు.')); return done(); }
  const u = new SpeechSynthesisUtterance(text);
  u.lang = bcp(lang);
  u.rate = rate;
  const v = ss.getVoices().find((x) => x.lang.toLowerCase().startsWith(u.lang.slice(0, 2)));
  if (v) u.voice = v;
  const guard = setTimeout(done, 3000 + text.length * 150); // some browsers never report the end
  u.onend = u.onerror = () => { clearTimeout(guard); done(); };
  ss.speak(u);
  return undefined;
});

/** Say a text aloud; resolves when it ends or something else starts speaking. Call it from a tap. */
/** Play the audio lock open inside a tap: speech that arrives later (an assistant's answer, minutes of
 *  reading) is then never blocked by the browser's autoplay rules. Call it from every tap that will
 *  lead to spoken audio. */
export function primeAudio() {
  player.src = SILENCE;
  player.play().catch(() => {});
}

export async function speak(text, lang, rate = 1) {
  hush();
  const mine = turn;
  const controller = new AbortController();
  pending = controller;
  primeAudio();
  const useServer = await serverSpeech('speak');
  const chunks = parts(text);
  const getAudio = async (part) => {
    if (!useServer || mine !== turn || !part) return null;
    const timer = setTimeout(() => controller.abort(), 28000);
    try {
      const r = await fetch('/api/voice/speak', { method: 'POST', signal: controller.signal, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text: part, lang }) });
      return r.ok ? await r.json() : null;
    } catch { return null; } finally { clearTimeout(timer); }
  };
  let next = getAudio(chunks[0]);
  for (let i = 0; i < chunks.length; i++) {
    const part = chunks[i], voice = await next;
    if (mine !== turn) return;
    next = getAudio(chunks[i + 1]); // prepare one piece while the current piece is playing
    if (!voice?.audio) await browserSay(part, lang, rate);
    else {
      let failed = false;
      await until((done) => {
        player.onended = done;
        player.onerror = () => { failed = true; done(); };
        player.src = `data:${voice.audio_mime || 'audio/wav'};base64,${voice.audio}`;
        player.playbackRate = rate;
        player.play().catch(() => { failed = true; done(); });
      });
      if (failed && mine === turn) await browserSay(part, lang, rate);
    }
    if (mine !== turn) return;
  }
}

export function SpeakButton({ text, lang, label, rate = 1, disabled = false }) {
  const [on, setOn] = useState(false);
  const live = useRef(true);
  const mine = useRef(false); // leaving silences only what this button started, not the next question being read
  useEffect(() => { live.current = true; return () => { live.current = false; if (mine.current) hush(); }; }, []);
  const tap = async () => {
    if (on) { hush(); return; }
    setOn(true); mine.current = true;
    await speak(text, lang, rate);
    mine.current = false;
    if (live.current) setOn(false);
  };
  return <button type="button" className={`vo${on ? ' is-on' : ''}`} aria-pressed={on} disabled={disabled} onClick={tap}><Icon name="speaker" size={20} /><span>{label}</span></button>;
}

// ---- listening ----------------------------------------------------------------

const digits = (text) => { const d = text.replace(/\D/g, ''); return d || text; };

/** { state, listen, stop }: listen() resolves to the words heard, or '' when nothing was understood. */
export function useMic(lang, onError) {
  const t = (en, te) => translate(lang, en, te);
  const rec = useRecorder();
  const sr = useRef(null);
  const alive = useRef(true), upload = useRef(null);
  const attempt = useRef(0), starting = useRef(false);
  const [state, setState] = useState('idle'); // idle | listening | thinking
  useEffect(() => {
    alive.current = true; starting.current = false; setState('idle');
    return () => { alive.current = false; attempt.current++; upload.current?.abort(); rec.cancel(); sr.current?.abort(); };
  }, [lang]);

  const browserListen = () => new Promise((resolve, reject) => {
    if (!SR) { reject(new Error(t('This browser cannot listen. Type the answer instead.', 'ఈ బ్రౌజర్‌లో మాట్లాడటం సాధ్యం కాదు. సమాధానం టైప్ చేయండి.'))); return; }
    const r = new SR();
    sr.current = r;
    r.lang = bcp(lang);
    let text = '', err = null;
    r.onresult = (e) => { text = e.results[0][0].transcript; };
    r.onerror = (e) => {
      if (/not-allowed/.test(e.error)) err = Object.assign(new Error(), { name: 'NotAllowedError' });
      else if (!['no-speech', 'aborted'].includes(e.error)) err = new Error(t('Voice recognition is unavailable. Tap the microphone to try browser speech, or type your answer.', 'మాటలను గుర్తించడం అందుబాటులో లేదు. బ్రౌజర్‌లో ప్రయత్నించడానికి మైక్ నొక్కండి లేదా సమాధానం టైప్ చేయండి.'));
    };
    r.onend = () => { if (sr.current === r) sr.current = null; err ? reject(err) : resolve(text.trim()); };
    r.start();
  });

  const listen = async ({ question = '', number = false } = {}) => {
    const mine = ++attempt.current;
    starting.current = true;
    hush();
    setState('listening');
    try {
      let text = '';
      const useServer = Date.now() >= browserListenUntil && await serverSpeech();
      if (!alive.current || mine !== attempt.current) return null;
      starting.current = false;
      if (useServer) {
        const out = await rec.record({ onEnd: () => setState('thinking') });
        if (out.blob && alive.current && mine === attempt.current) {
          const fd = new FormData();
          fd.append('file', out.blob, 'speech.wav');
          fd.append('lang', lang);
          fd.append('question', question.slice(0, 300));
          fd.append('mobile', number);
          const controller = new AbortController();
          upload.current = controller;
          const timer = setTimeout(() => controller.abort(), 28000);
          let r;
          try { r = await fetch('/api/voice/listen', { method: 'POST', body: fd, signal: controller.signal }); }
          catch (e) { browserListenUntil = Date.now() + 60000; throw e; }
          finally { clearTimeout(timer); }
          if (!r.ok) { browserListenUntil = Date.now() + 60000; throw new Error(t('Voice recognition is unavailable. Tap the microphone to try browser speech, or type your answer.', 'మాటలను గుర్తించడం అందుబాటులో లేదు. బ్రౌజర్‌లో ప్రయత్నించడానికి మైక్ నొక్కండి లేదా సమాధానం టైప్ చేయండి.')); }
          text = (await r.json()).text.trim();
        }
      } else text = await browserListen();
      return alive.current && mine === attempt.current ? (number ? digits(text) : text) : null;
    } catch (e) {
      if (!alive.current || mine !== attempt.current) return null;
      const message = e.name === 'AbortError' ? t('Speech took too long. Try the microphone again, or type your answer.', 'మాటలను గుర్తించడానికి ఎక్కువ సమయం పట్టింది. మళ్లీ మైక్ నొక్కండి లేదా సమాధానం టైప్ చేయండి.') : e.name === 'NotAllowedError' ? t('The microphone is blocked. Allow it in the browser, or type the answer.', 'మైక్ అనుమతి లేదు. బ్రౌజర్‌లో అనుమతించండి లేదా సమాధానం టైప్ చేయండి.')
        : e.name === 'NotFoundError' ? t('No microphone was found. Type the answer instead.', 'మైక్ కనబడలేదు. సమాధానం టైప్ చేయండి.') : e.message;
      if (onError) onError(message);
      else toast.push(message);
      return null; // a fault, not silence: callers that loop must stop
    } finally { if (alive.current && mine === attempt.current) { starting.current = false; setState('idle'); } }
  };
  const stop = () => {
    if (starting.current) { attempt.current++; starting.current = false; setState('idle'); }
    rec.stop(); sr.current?.stop();
  };
  const cancel = () => {
    attempt.current++; starting.current = false; upload.current?.abort();
    rec.cancel(); sr.current?.abort(); sr.current = null;
    if (alive.current) setState('idle');
  };
  return { state, listen, stop, cancel };
}

export function MicButton({ lang, question, number, onText, label, disabled = false, onStateChange, onError }) {
  const t = (en, te) => translate(lang, en, te);
  const mic = useMic(lang, onError);
  useEffect(() => { onStateChange?.(mic.state); }, [mic.state, onStateChange]);
  const on = mic.state !== 'idle';
  const tap = async () => {
    if (on) { mic.stop(); return; }
    const text = await mic.listen({ question, number });
    if (text) onText(text);
  };
  return (
    <button type="button" className={`mic mic-${mic.state}`} onClick={tap} disabled={disabled || mic.state === 'thinking'} aria-pressed={on} aria-label={mic.state === 'listening' ? t('Listening. Tap to finish.', 'వింటున్నాం. ముగించడానికి నొక్కండి.') : mic.state === 'thinking' ? t('Turning speech into text…', 'మీ మాటలను రాస్తున్నాం…') : label} title={label}>
      <Icon name="mic" size={22} />
    </button>
  );
}

/** A labelled input that can be read aloud and answered by speaking. */
export function VoiceField({ label, hint, value, onChange, lang, t, number, area, ...rest }) {
  const Tag = area ? 'textarea' : 'input';
  return (
    <div className="field">
      <div className="field-head">
        <label htmlFor={rest.id}>{label}{hint && hint !== label && <small>{hint}</small>}</label>
        <SpeakButton text={label} lang={lang} label={t('Hear', 'వినండి')} />
      </div>
      <div className="field-box">
        <Tag {...rest} value={value} inputMode={number ? 'tel' : undefined} onChange={(e) => onChange(e.target.value)} />
        <MicButton lang={lang} question={label} number={number} label={`${t('Speak the answer', 'సమాధానం చెప్పండి')}: ${label}`}
          onText={(x) => onChange(area && value ? `${value} ${x}` : x)} />
      </div>
    </div>
  );
}

// ---- dictation for the admin: one microphone for whichever field was last used --------------

const TYPED = 'input:not([type]),input[type=text],input[type=search],input[type=tel],input[type=number],textarea';

export function Dictate() {
  const [lang, setLang] = useState(() => { try { return localStorage.getItem('dictate_lang') || 'te-IN'; } catch { return 'te-IN'; } });
  const [target, setTarget] = useState(null);
  const mic = useMic(lang);
  useEffect(() => {
    const on = (e) => { if (e.target.matches?.(TYPED) && e.target.closest('.adm-main')) setTarget(e.target); };
    document.addEventListener('focusin', on);
    return () => document.removeEventListener('focusin', on);
  }, []);
  const ready = target?.isConnected;
  const name = ready ? target.getAttribute('aria-label') || target.placeholder || target.closest('label')?.innerText.trim() || 'this field' : '';
  const tap = async () => {
    if (mic.state !== 'idle') { mic.stop(); return; }
    const el = target;
    const num = el.type === 'number';
    const text = await mic.listen({ question: name, number: num || el.inputMode === 'tel' });
    if (!text || !el.isConnected) return;
    const at = num ? 0 : el.selectionStart ?? el.value.length, before = el.value.slice(0, at), after = num ? '' : el.value.slice(el.selectionEnd ?? at);
    const next = `${before}${before && !/\s$/.test(before) ? ' ' : ''}${text}${after}`;
    // React listens to the native setter and the input event, so the form's own state follows.
    Object.getOwnPropertyDescriptor(Object.getPrototypeOf(el), 'value').set.call(el, next);
    el.dispatchEvent(new Event('input', { bubbles: true }));
    el.focus();
  };
  if (!ready) return null; // appears with the first field used
  return (
    <div className="adm-dictate" role="group" aria-label="Dictation">
      <select value={lang} aria-label="Dictation language" onChange={(e) => { setLang(e.target.value); try { localStorage.setItem('dictate_lang', e.target.value); } catch { /* private mode */ } }}>
        {LANGS.map((l) => <option key={l.code} value={l.code}>{l.name}</option>)}
      </select>
      <button type="button" className={`mic mic-${mic.state}`} onMouseDown={(e) => e.preventDefault()} onClick={tap} disabled={mic.state === 'thinking'} aria-pressed={mic.state !== 'idle'}>
        <Icon name="mic" size={20} />
        <span>{mic.state === 'listening' ? 'Listening… tap to finish' : mic.state === 'thinking' ? 'Writing…' : `Speak into: ${name.slice(0, 28)}`}</span>
      </button>
    </div>
  );
}
