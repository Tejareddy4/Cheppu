import { useEffect, useRef, useState } from 'react';
import { api, json } from '../Admin.jsx';
import { LANGS } from '../languages.js';
import { MicButton, hush, primeAudio, speak } from '../voice.jsx';
import Icon from './Icon.jsx';

/* The office assistant: a round button on every admin page that opens a small chat window.
   It asks POST /api/admin/chat, which answers with RAG over the office's own Postgres records
   (submissions, WhatsApp chats, calls) plus the knowledge base and exact counts. Questions can
   be spoken (the mic uses the same Sarvam speech-to-text as the rest of the app, with the
   browser's own as the fallback) or typed; the history stays in localStorage, and the window
   keeps working with plain records when the AI is down.

   The button is draggable: pointer-capture drag with a small tap/drag threshold (a tap opens
   the chat, a drag moves the button), the position is clamped to the viewport, kept across
   page loads (localStorage), re-clamped on window resize, and the chat window opens beside
   wherever the button was parked. */

const KEY = 'adm-chat';
const POS_KEY = 'adm-chat-pos';
const VOICE_KEY = 'adm-chat-voice'; // '0' mutes the assistant: answers stay silent
const LANG_KEY = 'dictate_lang'; // shared with the dictation bar: one language choice
const FAB = 54; // the button's size, used to clamp and to place the window
const SUGGESTIONS = [
  'How many requests came this week?',
  'Show the pending submissions',
  'What did people ask on WhatsApp?',
  'Any calls handed to the office?',
];

const clamp = (p) => ({
  x: Math.min(Math.max(p.x, 8), window.innerWidth - FAB - 8),
  y: Math.min(Math.max(p.y, 8), window.innerHeight - FAB - 8),
});

/** The small speaker on each reply: tap to hear it again, tap again to stop. */
function Hear({ text, lang }) {
  const [on, setOn] = useState(false);
  const live = useRef(true);
  const mine = useRef(false);
  useEffect(() => { live.current = true; return () => { live.current = false; if (mine.current) hush(); }; }, []);
  const tap = async () => {
    if (on) { hush(); return; }
    setOn(true); mine.current = true;
    await speak(text, lang);
    mine.current = false;
    if (live.current) setOn(false);
  };
  return (
    <button type="button" className={`adm-chat-hear${on ? ' on' : ''}`} onClick={tap}
      aria-label={on ? 'Stop reading' : 'Read this answer aloud'} title={on ? 'Stop reading' : 'Read aloud'}>
      <Icon name={on ? 'xmark' : 'speaker'} size={15} />
    </button>
  );
}

const loadPos = () => {
  try {
    const p = JSON.parse(localStorage.getItem(POS_KEY));
    if (p && Number.isFinite(p.x) && Number.isFinite(p.y)) return clamp(p);
  } catch { /* private mode */ }
  return null; // null: the default spot, bottom right above the dictation bar
};

/** Where the window sits for a parked button: above it (below it when that does not fit),
 *  aligned to the button's side of the screen, never off the viewport. */
const panelStyle = (pos) => {
  const vw = window.innerWidth, vh = window.innerHeight;
  const w = Math.min(420, vw - 24);
  const h = Math.min(540, vh - 200);
  const onRight = pos.x + FAB / 2 > vw / 2;
  const left = Math.min(Math.max(8, onRight ? pos.x + FAB - w : pos.x), Math.max(8, vw - w - 8));
  let top = pos.y - 10 - h;
  if (top < 8) top = Math.min(pos.y + FAB + 10, Math.max(8, vh - h - 8));
  return { left, top, right: 'auto', bottom: 'auto', maxHeight: Math.max(180, vh - top - 12) };
};

export default function AdminChat() {
  const [open, setOpen] = useState(false);
  const [msgs, setMsgs] = useState(() => { try { return JSON.parse(localStorage.getItem(KEY)) || []; } catch { return []; } });
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  const [lang, setLang] = useState(() => { try { return localStorage.getItem(LANG_KEY) || 'te-IN'; } catch { return 'te-IN'; } });
  const [voice, setVoice] = useState(() => { try { return localStorage.getItem(VOICE_KEY) !== '0'; } catch { return true; } });
  const [pos, setPos] = useState(loadPos);
  const [dragging, setDragging] = useState(false);
  const endRef = useRef(null);
  const drag = useRef(null);
  const suppress = useRef(false); // a drag ends with a click event; that click must not open the chat

  useEffect(() => { try { localStorage.setItem(KEY, JSON.stringify(msgs.slice(-40))); } catch { /* private mode */ } }, [msgs]);
  useEffect(() => { if (open) endRef.current?.scrollIntoView({ block: 'end' }); }, [msgs, open, busy]);
  useEffect(() => { if (!open) hush(); }, [open]); // closing the window also stops the reading
  useEffect(() => { // a smaller window must not leave the button off screen
    const on = () => setPos((p) => (p ? clamp(p) : p));
    window.addEventListener('resize', on);
    return () => window.removeEventListener('resize', on);
  }, []);

  const send = async (q) => {
    const question = (q ?? text).trim();
    if (!question || busy) return;
    primeAudio(); // unlock the audio inside this tap, so the answer's voice is never blocked
    setText('');
    setMsgs((m) => [...m, { role: 'me', text: question }]);
    setBusy(true);
    try {
      const r = await api('/chat', json('POST', { question }));
      setMsgs((m) => [...m, { role: 'bot', text: r.answer, records: r.records }]);
      if (voice) speak(String(r.answer).slice(0, 1500), lang).catch(() => {}); // the answer is read aloud, in the selected language
    } catch (e) {
      setMsgs((m) => [...m, { role: 'bot', text: e.message, error: true }]);
    } finally {
      setBusy(false);
    }
  };

  const pickLang = (code) => {
    setLang(code);
    try { localStorage.setItem(LANG_KEY, code); } catch { /* private mode */ }
  };

  const pickVoice = (on) => { // off also stops whatever is being read right now
    setVoice(on);
    if (!on) hush();
    try { localStorage.setItem(VOICE_KEY, on ? '1' : '0'); } catch { /* private mode */ }
  };

  const onPointerDown = (e) => {
    if (e.pointerType === 'mouse' && e.button !== 0) return;
    const el = e.currentTarget;
    el.setPointerCapture?.(e.pointerId);
    const rect = el.getBoundingClientRect();
    const base = pos ?? { x: rect.left, y: rect.top };
    drag.current = { startX: e.clientX, startY: e.clientY, base, moved: false };
  };

  const onPointerMove = (e) => {
    const d = drag.current;
    if (!d) return;
    const dx = e.clientX - d.startX, dy = e.clientY - d.startY;
    if (!d.moved && Math.hypot(dx, dy) < 6) return; // still a tap, not a drag
    d.moved = true;
    setDragging(true);
    setPos(clamp({ x: d.base.x + dx, y: d.base.y + dy }));
  };

  const onPointerUp = (e) => {
    const d = drag.current;
    drag.current = null;
    setDragging(false);
    if (!d || !d.moved) return;
    const final = clamp({ x: d.base.x + (e.clientX - d.startX), y: d.base.y + (e.clientY - d.startY) });
    setPos(final);
    try { localStorage.setItem(POS_KEY, JSON.stringify(final)); } catch { /* private mode */ }
    suppress.current = true;
  };

  const onClick = () => {
    if (suppress.current) { suppress.current = false; return; }
    primeAudio(); // the tap that opens the chat also opens the audio for the first answer
    setOpen(!open);
  };

  return (
    <>
      <button type="button" className={`adm-chat-fab${dragging ? ' dragging' : ''}`} aria-expanded={open}
        aria-label={open ? 'Close the office assistant' : 'Open the office assistant chat; drag to move it'}
        title="Tap to chat, drag to move"
        style={pos ? { left: pos.x, top: pos.y, right: 'auto', bottom: 'auto' } : undefined}
        onPointerDown={onPointerDown} onPointerMove={onPointerMove} onPointerUp={onPointerUp}
        onPointerCancel={onPointerUp} onClick={onClick}>
        <Icon name={open ? 'xmark' : 'chat'} size={26} weight={2.4} />
      </button>
      {open && (
        <section className="adm-chat" style={pos ? panelStyle(pos) : undefined} aria-label="Office assistant">
          <header>
            <div>
              <b>Office assistant</b>
              <small>Answers from this office&rsquo;s records — submissions, WhatsApp chats and calls</small>
            </div>
            <span className="adm-chat-hbtns">
              <button type="button" className={`adm-chat-voice${voice ? '' : ' off'}`} aria-pressed={voice}
                title={voice ? 'Answers are read aloud — tap to mute' : 'Answers are muted — tap to read them aloud'}
                onClick={() => pickVoice(!voice)}>
                <Icon name="speaker" size={18} />
              </button>
              <button type="button" aria-label="Close chat" onClick={() => setOpen(false)}><Icon name="xmark" size={18} /></button>
            </span>
          </header>
          <div className="adm-chat-log">
            {!msgs.length && !busy && SUGGESTIONS.map((s) => (
              <button key={s} type="button" className="adm-chat-chip" onClick={() => send(s)}>{s}</button>
            ))}
            {msgs.map((m, i) => (
              <div key={i} className={`adm-chat-msg ${m.role}${m.error ? ' error' : ''}`}>
                {m.role === 'bot' && !m.error && <Hear text={m.text} lang={lang} />}
                {m.text}
                {!!m.records && <small>{m.records} record{m.records === 1 ? '' : 's'} matched</small>}
              </div>
            ))}
            {busy && <div className="adm-chat-msg bot typing">Looking at the records…</div>}
            <div ref={endRef} />
          </div>
          <form onSubmit={(e) => { e.preventDefault(); send(); }}>
            <textarea rows={2} placeholder="Ask about submissions, WhatsApp chats, calls — or tap the mic and speak" value={text}
              onChange={(e) => setText(e.target.value)}
              onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send(); } }} />
            <div className="adm-chat-tools">
              <select value={lang} aria-label="Speaking language" onChange={(e) => pickLang(e.target.value)}>
                {LANGS.map((l) => <option key={l.code} value={l.code}>{l.name}</option>)}
              </select>
              <span className="adm-chat-ask" onPointerDown={primeAudio}>
                <MicButton lang={lang} question="A question to the office assistant about submissions, WhatsApp chats or calls"
                  label="Ask by voice" onText={(heard) => (busy || !heard.trim() ? setText(heard) : send(heard))} />
                <button type="submit" disabled={busy || !text.trim()}><Icon name="share" size={18} />Send</button>
              </span>
            </div>
          </form>
        </section>
      )}
    </>
  );
}
