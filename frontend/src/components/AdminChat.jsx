import { useEffect, useRef, useState } from 'react';
import { api, json } from '../Admin.jsx';
import Icon from './Icon.jsx';

/* The office assistant: a round button on every admin page that opens a small chat window.
   It asks POST /api/admin/chat, which answers with RAG over the office's own Postgres records
   (submissions, WhatsApp chats, calls) plus the knowledge base and exact counts. The history
   stays in localStorage; the window keeps working with plain records when the AI is down. */

const KEY = 'adm-chat';
const SUGGESTIONS = [
  'How many requests came this week?',
  'Show the pending submissions',
  'What did people ask on WhatsApp?',
  'Any calls handed to the office?',
];

export default function AdminChat() {
  const [open, setOpen] = useState(false);
  const [msgs, setMsgs] = useState(() => { try { return JSON.parse(localStorage.getItem(KEY)) || []; } catch { return []; } });
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  const endRef = useRef(null);

  useEffect(() => { try { localStorage.setItem(KEY, JSON.stringify(msgs.slice(-40))); } catch { /* private mode */ } }, [msgs]);
  useEffect(() => { if (open) endRef.current?.scrollIntoView({ block: 'end' }); }, [msgs, open, busy]);

  const send = async (q) => {
    const question = (q ?? text).trim();
    if (!question || busy) return;
    setText('');
    setMsgs((m) => [...m, { role: 'me', text: question }]);
    setBusy(true);
    try {
      const r = await api('/chat', json('POST', { question }));
      setMsgs((m) => [...m, { role: 'bot', text: r.answer, records: r.records }]);
    } catch (e) {
      setMsgs((m) => [...m, { role: 'bot', text: e.message, error: true }]);
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <button type="button" className="adm-chat-fab" aria-expanded={open} aria-label={open ? 'Close the office assistant' : 'Open the office assistant chat'} onClick={() => setOpen(!open)}>
        <Icon name={open ? 'xmark' : 'chat'} size={26} weight={2.4} />
      </button>
      {open && (
        <section className="adm-chat" aria-label="Office assistant">
          <header>
            <div>
              <b>Office assistant</b>
              <small>Answers from this office&rsquo;s records — submissions, WhatsApp chats and calls</small>
            </div>
            <button type="button" aria-label="Close chat" onClick={() => setOpen(false)}><Icon name="xmark" size={18} /></button>
          </header>
          <div className="adm-chat-log">
            {!msgs.length && !busy && SUGGESTIONS.map((s) => (
              <button key={s} type="button" className="adm-chat-chip" onClick={() => send(s)}>{s}</button>
            ))}
            {msgs.map((m, i) => (
              <div key={i} className={`adm-chat-msg ${m.role}${m.error ? ' error' : ''}`}>
                {m.text}
                {!!m.records && <small>{m.records} record{m.records === 1 ? '' : 's'} matched</small>}
              </div>
            ))}
            {busy && <div className="adm-chat-msg bot typing">Looking at the records…</div>}
            <div ref={endRef} />
          </div>
          <form onSubmit={(e) => { e.preventDefault(); send(); }}>
            <textarea rows={2} placeholder="Ask about submissions, WhatsApp chats, calls…" value={text}
              onChange={(e) => setText(e.target.value)}
              onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send(); } }} />
            <button type="submit" disabled={busy || !text.trim()}><Icon name="share" size={18} />Send</button>
          </form>
        </section>
      )}
    </>
  );
}
