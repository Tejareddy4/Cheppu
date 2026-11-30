import { useState } from 'react';

const FILE = 'application-letter.pdf';

function saveBlob(blob) {
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = FILE;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 10000);
}

export default function DoneActions({ url, checklist, office }) {
  const [msg, setMsg] = useState('');

  function print() {
    const w = window.open(url, '_blank');
    if (!w) return setMsg('పాప్-అప్ అనుమతించండి / Please allow pop-ups');
    try { w.addEventListener('load', () => w.print()); } catch { /* viewer opened; user can print there */ }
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
          <a className="btn primary" href={url} download={FILE} aria-label="డౌన్‌లోడ్ / Download">
            డౌన్‌లోడ్ / Download
          </a>
          <button type="button" className="btn" onClick={print} aria-label="ప్రింట్ / Print">
            ప్రింట్ / Print
          </button>
          <button type="button" className="btn" onClick={share} aria-label="షేర్ / Share">
            షేర్ / Share
          </button>
        </div>
      )}
      {msg && <p className="notice" role="alert">{msg}</p>}
      {office && (
        <p className="office" lang="te">
          <strong>కార్యాలయం / Office:</strong> {office}
        </p>
      )}
      {checklist?.length > 0 && (
        <>
          <h2>తీసుకెళ్ళాల్సినవి / Checklist</h2>
          <ul className="checklist" lang="te">
            {checklist.map((c, i) => <li key={i}>{c}</li>)}
          </ul>
        </>
      )}
    </section>
  );
}
