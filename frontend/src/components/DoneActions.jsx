import { useEffect, useState } from 'react';
import { letterDownloadUrl } from '../api';
import { STATUS } from '../languages';
import { translate } from '../siteLanguage';
import Icon from './Icon';

const FILE = 'cheppu-letter.pdf';

// Prints without a new tab, so it also works from a voice command (no click, so popups would be blocked).
export function printPdf(url) {
  document.getElementById('cheppu-print')?.remove();
  const frame = Object.assign(document.createElement('iframe'), { id: 'cheppu-print', src: url });
  frame.style.cssText = 'position:fixed;width:0;height:0;border:0;right:0;bottom:0';
  frame.onload = () => { try { frame.contentWindow.focus(); frame.contentWindow.print(); } catch { window.open(url, '_blank'); } };
  document.body.appendChild(frame);
}
function download(blob) {
  const href = URL.createObjectURL(blob);
  const a = document.createElement('a'); a.href = href; a.download = FILE; a.click();
  setTimeout(() => URL.revokeObjectURL(href), 10000);
}

export default function DoneActions({ url, sessionId, lang }) {
  const [message, setMessage] = useState('');
  const t = (en, te) => translate(lang, en, te);
  const labels = STATUS[lang] || STATUS['en-IN'];
  const [ref, setRef] = useState('');
  useEffect(() => { // the CH- reference to track this request at /track
    if (sessionId) fetch(`/api/session/${sessionId}/submission`).then((r) => r.json()).then((d) => setRef(d.submissions?.at(-1)?.ref || '')).catch(() => {});
  }, [sessionId, url]);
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
      <a className="done-action primary" href={sessionId ? letterDownloadUrl(sessionId) : `${url}?download=1`} aria-label={labels.download}><Icon name="download" size={26} /><span>{labels.download}</span></a>
      <button className="done-action" onClick={share} aria-label={labels.share}><Icon name="share" size={24} /><span>{labels.share}</span></button>
      <button className="done-action" onClick={() => printPdf(url)} aria-label={labels.print}><Icon name="print" size={24} /><span>{labels.print}</span></button>
    </>}
    {ref && <p className="done-note">{t('Reference', 'రిఫరెన్స్ నంబర్')} <b>{ref}</b> · <a href={`/track?ref=${ref}`}>{t('Track status', 'స్థితి తెలుసుకోండి')}</a></p>}
    {message && <p className="done-note" role="alert">{t('Sharing is unavailable', 'షేర్ చేయడం అందుబాటులో లేదు')}</p>}
  </div>;
}
