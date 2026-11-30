import { useState } from 'react';

import { tr } from '../languages';
import { getTranscript } from '../api';
import { turnsToText } from './Transcript';

const FILE = 'application-letter.pdf';

function saveBlob(blob) {
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = FILE;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 10000);
}

export default function DoneActions({ url, sessionId, checklist, office, lang }) {
  const [msg, setMsg] = useState('');
  const lbl = (k) => { const [n, e] = tr(lang, k); return n === e ? e : `${n} / ${e}`; };

  function print() {
    const w = window.open(url, '_blank');
    if (!w) return setMsg('పాప్-అప్ అనుమతించండి / Please allow pop-ups');
    try { w.addEventListener('load', () => w.print()); } catch { /* viewer opened; user can print there */ }
  }

  async function downloadChat() {
    try {
      const r = await getTranscript(sessionId);
      const a = document.createElement('a');
      a.href = URL.createObjectURL(new Blob([turnsToText(r.turns)], { type: 'text/plain;charset=utf-8' }));
      a.download = 'conversation.txt';
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 10000);
    } catch { setMsg('డౌన్‌లోడ్ కాలేదు / Could not download'); }
  }

  async function share() {
    try {
      const blob = await (await fetch(url)).blob();
      const file = new File([blob], FILE, { type: 'application/pdf' });
      if (navigator.canShare?.({ files: [file] })) await navigator.share({ files: [file], title: FILE });
      else saveBlob(blob);
    } catch (e) {
      if (e.name !== 'AbortError') setMsg('షేర్ కాలేదు / Could not share');
    }
  }

  return (
    <section className="done" aria-label="లేఖ / Letter">
      {url && (
        <div className="actions">
          <a className="btn primary" href={url} download={FILE} aria-label={lbl('download')}>
            {lbl('download')}
          </a>
          <button type="button" className="btn" onClick={print} aria-label={lbl('print')}>
            {lbl('print')}
          </button>
          <button type="button" className="btn" onClick={share} aria-label={lbl('share')}>
            {lbl('share')}
          </button>
        </div>
      )}
      <div className="actions">
        <button type="button" className="btn" onClick={downloadChat} aria-label={lbl('downloadChat')}>
          {lbl('downloadChat')}
        </button>
      </div>
      {msg && <p className="notice" role="alert">{msg}</p>}
      {office && (
        <p className="office" lang={lang}>
          <strong>కార్యాలయం / Office:</strong> {office}
        </p>
      )}
      {checklist?.length > 0 && (
        <>
          <h2>తీసుకెళ్ళాల్సినవి / Checklist</h2>
          <ul className="checklist" lang={lang}>
            {checklist.map((c, i) => <li key={i}>{c}</li>)}
          </ul>
        </>
      )}
    </section>
  );
}
