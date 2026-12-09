import { useState } from 'react';
import { letterDownloadUrl } from '../api';
import { STATUS } from '../languages';

const FILE = 'cheppu-letter.pdf';
function download(blob) {
  const href = URL.createObjectURL(blob);
  const a = document.createElement('a'); a.href = href; a.download = FILE; a.click();
  setTimeout(() => URL.revokeObjectURL(href), 10000);
}

export default function DoneActions({ url, sessionId, lang }) {
  const [message, setMessage] = useState('');
  const labels = STATUS[lang] || STATUS['en-IN'];
  async function share() {
    try {
      const blob = await (await fetch(url)).blob();
      const file = new File([blob], FILE, { type: 'application/pdf' });
      if (navigator.canShare?.({ files: [file] })) await navigator.share({ files: [file], title: FILE });
      else download(blob);
    } catch (error) { if (error.name !== 'AbortError') setMessage('Sharing is unavailable'); }
  }
  return <div className="done-actions">
    {url && <>
      <a className="done-action primary" href={sessionId ? letterDownloadUrl(sessionId) : `${url}?download=1`} aria-label={labels.download}><span>⬇️</span>{labels.download}</a>
      <button className="done-action" onClick={share} aria-label={labels.share}><span>📤</span>{labels.share}</button>
      <button className="done-action" onClick={() => { const w = window.open(url, '_blank'); if (w) w.addEventListener('load', () => w.print()); }} aria-label={labels.print}><span>🖨️</span>{labels.print}</button>
    </>}
    {message && <p role="alert">{message}</p>}
  </div>;
}
