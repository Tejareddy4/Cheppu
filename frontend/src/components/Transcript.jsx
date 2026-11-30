import { useEffect, useState } from 'react';
import { getTranscript } from '../api';
import { tr } from '../languages';

export const turnsToText = (turns) =>
  (turns || []).map((t) => `${t.role === 'user' ? 'You' : 'Cheppu'}: ${t.text}`).join('\n');

// Collapsed chat log. Loads when opened and again after every turn (`data` changes) while open.
export default function Transcript({ sessionId, data, lang }) {
  const [open, setOpen] = useState(false);
  const [turns, setTurns] = useState([]);
  const [n, e] = tr(lang, 'conversation');

  useEffect(() => {
    if (!open || !sessionId) return undefined;
    let live = true;
    getTranscript(sessionId).then((r) => live && setTurns(r.turns || []), () => {});
    return () => { live = false; };
  }, [open, sessionId, data]);

  return (
    <details className="chat" onToggle={(ev) => setOpen(ev.currentTarget.open)}>
      <summary>{n === e ? e : `${n} / ${e}`}</summary>
      <ul>
        {turns.map((t, i) => (
          <li key={i} className={t.role === 'user' ? 'me' : 'bot'} lang={t.lang || lang}>{t.text}</li>
        ))}
      </ul>
    </details>
  );
}
