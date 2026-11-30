import { useState } from 'react';

export default function DebugPanel({ data, sessionId, onSend, onSilence, onNew }) {
  const [text, setText] = useState('');
  const submit = (e) => {
    e.preventDefault();
    if (!text.trim()) return;
    onSend(text);
    setText('');
  };
  return (
    <section className="debug" aria-label="Debug">
      <h2>Debug</h2>
      <p>session: <code>{sessionId || '-'}</code></p>
      <form onSubmit={submit}>
        <input value={text} onChange={(e) => setText(e.target.value)} placeholder="text" aria-label="Debug text" lang="te" />
        <button type="submit" disabled={!sessionId} aria-label="Send">send</button>
      </form>
      <div className="debug-row">
        <button type="button" onClick={onSilence} disabled={!sessionId} aria-label="Send silence">silence</button>
        <button type="button" onClick={onNew} aria-label="New session">new session</button>
      </div>
      <pre>{data ? JSON.stringify({ ...data, audio: data.audio ? `<${data.audio.length} b64 chars>` : null }, null, 2) : 'no response yet'}</pre>
    </section>
  );
}
