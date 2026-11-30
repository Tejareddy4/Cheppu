import { useState } from 'react';

const FILE = 'cheppu-letter.pdf';
function download(blob, url) {
  const href = blob ? URL.createObjectURL(blob) : url;
  const a = document.createElement('a'); a.href = href; a.download = FILE; a.click();
  if (blob) setTimeout(() => URL.revokeObjectURL(href), 10000);
}

export default function DoneActions({ url, checklist, office }) {
  const [message, setMessage] = useState('');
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
      <a className="done-action primary" href={url} download={FILE} aria-label="Download letter"><span>⬇️</span>Download</a>
      <button className="done-action" onClick={share} aria-label="Share letter"><span>📤</span>Share</button>
      <button className="done-action" onClick={() => { const w = window.open(url, '_blank'); if (w) w.addEventListener('load', () => w.print()); }} aria-label="Print letter"><span>🖨️</span>Print</button>
    </>}
    {message && <p role="alert">{message}</p>}
    {(checklist?.length || office) ? <span className="sr-only">{office} {checklist?.join(', ')}</span> : null}
  </div>;
}
