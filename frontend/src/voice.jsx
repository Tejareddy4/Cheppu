import { useEffect, useRef, useState } from 'react';
import { toast } from './components/Toasts.jsx';
import { useRecorder } from './hooks/useRecorder.js';
import { bcp, LANGS } from './languages.js';
import Icon from './components/Icon.jsx';

/* Voice for ordinary forms: hear any text, speak into any field. The server does both when its speech keys work;
   otherwise the browser's own speech takes over, as in the kiosk. */

const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
let server = null; // promise of "the server can listen and speak"
const serverSpeech = () => (server ||= fetch('/api/health').then((r) => r.json()).then((h) => !!h.sarvam).catch(() => false));

// ---- speaking -----------------------------------------------------------------

// A silent clip played inside the tap: phones then allow the real audio that arrives a moment later.
const SILENCE = 'data:audio/wav;base64,UklGRiQAAABXQVZFZm10IBAAAAABAAEAgD4AAAB9AAACABAAZGF0YQAAAAA=';
const player = new Audio();
let turn = 0; // a newer speak() or hush() ends the older one
let release = null;

export function hush() {
  turn += 1;
  player.pause();
  window.speechSynthesis?.cancel();
  release?.();
}

const parts = (text) => { // sentences joined into pieces the server accepts
  const out = [''];
  for (const s of text.match(/[^.!?।\n]+[.!?।\n]*/g) || [text]) {
    if ((out.at(-1) + s).length > 600) out.push('');
    out[out.length - 1] += s;
  }
  return out.map((s) => s.trim()).filter(Boolean);
};

const until = (start) => new Promise((done) => { release = done; start(done); });

const browserSay = (text, lang) => until((done) => {
  const ss = window.speechSynthesis;
  if (!ss) return done();
  const u = new SpeechSynthesisUtterance(text);
  u.lang = bcp(lang);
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

export async function speak(text, lang) {
  hush();
  const mine = turn;
  primeAudio();
  const useServer = await serverSpeech();
  for (const part of parts(text)) {
    let audio = null;
    if (useServer && mine === turn) {
      audio = await fetch('/api/voice/speak', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text: part, lang }) })
        .then((r) => (r.ok ? r.json() : null)).then((r) => r?.audio).catch(() => null);
    }
    if (mine !== turn) return;
    if (!audio) await browserSay(part, lang);
    else await until((done) => {
      player.onended = player.onerror = done;
      player.src = `data:audio/wav;base64,${audio}`;
      player.play().catch(done);
    });
    if (mine !== turn) return;
  }
}

export function SpeakButton({ text, lang, label }) {
  const [on, setOn] = useState(false);
  const live = useRef(true);
  const mine = useRef(false); // leaving silences only what this button started, not the next question being read
  useEffect(() => { live.current = true; return () => { live.current = false; if (mine.current) hush(); }; }, []);
  const tap = async () => {
    if (on) { hush(); return; }
    setOn(true); mine.current = true;
    await speak(text, lang);
    mine.current = false;
    if (live.current) setOn(false);
  };
  return <button type="button" className={`vo${on ? ' is-on' : ''}`} aria-pressed={on} onClick={tap}><Icon name="speaker" size={20} /><span>{label}</span></button>;
}

// ---- listening ----------------------------------------------------------------

const digits = (text) => { const d = text.replace(/\D/g, ''); return d || text; };

/** { state, listen, stop }: listen() resolves to the words heard, or '' when nothing was understood. */
export function useMic(lang) {
  const rec = useRecorder();
  const sr = useRef(null);
  const [state, setState] = useState('idle'); // idle | listening | thinking
  useEffect(() => () => { rec.cancel(); sr.current?.abort(); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const browserListen = () => new Promise((resolve, reject) => {
    if (!SR) { reject(new Error('This browser cannot listen. Type the answer instead.')); return; }
    const r = new SR();
    sr.current = r;
    r.lang = bcp(lang);
    let text = '', err = null;
    r.onresult = (e) => { text = e.results[0][0].transcript; };
    r.onerror = (e) => { if (/not-allowed/.test(e.error)) err = Object.assign(new Error(), { name: 'NotAllowedError' }); };
    r.onend = () => { sr.current = null; err ? reject(err) : resolve(text.trim()); };
    r.start();
  });

  const listen = async ({ question = '', number = false } = {}) => {
    hush();
    setState('listening');
    try {
      let text = '';
      if (await serverSpeech()) {
        const out = await rec.record({ onEnd: () => setState('thinking') });
        if (out.blob) {
          const fd = new FormData();
          fd.append('file', out.blob, 'speech.wav');
          fd.append('lang', lang);
          fd.append('question', question.slice(0, 300));
          fd.append('mobile', number);
          const r = await fetch('/api/voice/listen', { method: 'POST', body: fd });
          if (!r.ok) throw new Error('Could not hear that. Please try again.');
          text = (await r.json()).text.trim();
        }
      } else text = await browserListen();
      return number ? digits(text) : text;
    } catch (e) {
      toast.push(e.name === 'NotAllowedError' ? 'The microphone is blocked. Allow it in the browser, or type the answer.'
        : e.name === 'NotFoundError' ? 'No microphone was found. Type the answer instead.' : e.message);
      return null; // a fault, not silence: callers that loop must stop
    } finally { setState('idle'); }
  };
  const stop = () => { rec.stop(); sr.current?.stop(); };
  return { state, listen, stop };
}

export function MicButton({ lang, question, number, onText, label }) {
  const mic = useMic(lang);
  const on = mic.state !== 'idle';
  const tap = async () => {
    if (on) { mic.stop(); return; }
    const text = await mic.listen({ question, number });
    if (text) onText(text);
  };
  return (
    <button type="button" className={`mic mic-${mic.state}`} onClick={tap} disabled={mic.state === 'thinking'} aria-pressed={on} aria-label={label} title={label}>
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
