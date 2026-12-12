import { useState } from 'react';
import { SpeakButton, speak, VoiceField } from './voice.jsx';
import { PageHead, useSite } from './Site.jsx';

// A citizen checks a request with their mobile and the CH- reference. Shows status only, never personal details.
const STATUS = {
  received: ['Received', 'అందింది'], in_progress: ['In progress', 'పరిశీలనలో ఉంది'], approved: ['Approved', 'ఆమోదించబడింది'],
  rejected: ['Rejected', 'తిరస్కరించబడింది'], closed: ['Closed', 'ముగిసింది'],
};
// A spoken reference arrives as "c h 1 a 2 b 3 c": keep the six characters after CH.
const toRef = (s) => { const x = s.toUpperCase().replace(/[^A-Z0-9]/g, '').replace(/^CH/, ''); return x ? `CH-${x.slice(0, 6)}` : ''; };

export default function Track() {
  const { lang, t } = useSite();
  const [mobile, setMobile] = useState('');
  const [ref, setRef] = useState(() => new URLSearchParams(location.search).get('ref') || '');
  const [res, setRes] = useState(null);
  const [err, setErr] = useState('');
  const [busy, setBusy] = useState(false);
  const sentence = (r) => [r.title, t(...(STATUS[r.status] || [r.status, r.status])), r.note].filter(Boolean).join('. ');
  const check = async (e) => {
    e.preventDefault();
    setBusy(true); setErr(''); setRes(null);
    try {
      const r = await fetch(`/api/track?${new URLSearchParams({ mobile, ref: toRef(ref) })}`);
      const body = await r.json();
      if (!r.ok) throw new Error(r.status === 404 ? t('No request found. Check the mobile number and the reference.', 'అర్జీ దొరకలేదు. మొబైల్ నంబర్, రిఫరెన్స్ సరిచూడండి.') : body.detail || t('Something went wrong', 'పొరపాటు జరిగింది'));
      setRes(body);
      speak(sentence(body), lang);
    } catch (x) { setErr(x.message); } finally { setBusy(false); }
  };
  const date = (d) => new Date(d).toLocaleDateString(lang, { day: 'numeric', month: 'long', year: 'numeric' });
  return (
    <>
      <PageHead title={t('Track a request', 'అర్జీ స్థితి')} lede={t('Use the mobile number you gave and the reference that starts with CH.', 'మీరు ఇచ్చిన మొబైల్ నంబర్, CH తో మొదలయ్యే రిఫరెన్స్ ఇవ్వండి.')} />
      <div className="wrap section narrow">
        <form className="panel" onSubmit={check}>
          <VoiceField id="mobile" number label={t('Mobile number', 'మొబైల్ నంబర్')} value={mobile} onChange={setMobile} lang={lang} t={t} autoComplete="tel" required />
          <VoiceField id="ref" label={t('Reference', 'రిఫరెన్స్')} value={ref} onChange={setRef} onBlur={() => setRef(toRef(ref))} lang={lang} t={t} placeholder="CH-1A2B3C" autoCapitalize="characters" required />
          <button className="btn" disabled={busy}>{busy ? t('Checking…', 'చూస్తోంది…') : t('Check', 'చూడండి')}</button>
        </form>
        {err && <p className="note" role="alert">{err}</p>}
        {res && (
          <section className={`check ${res.status === 'approved' ? 'is-ok' : res.status === 'rejected' ? 'is-no' : ''}`} aria-live="polite">
            <p className="when">{res.ref}</p>
            <h2>{t(...(STATUS[res.status] || [res.status, res.status]))}</h2>
            <p><b>{res.title}</b>{res.office && `, ${res.office.replace(/\s*\(SAMPLE[^)]*\)/g, '')}`}</p>
            <p>{t('Submitted', 'ఇచ్చిన తేదీ')}: {date(res.submitted_at)}{res.updated_at && `. ${t('Updated', 'మార్పు')}: ${date(res.updated_at * 1000)}`}</p>
            {res.note && <p>{res.note}</p>}
            <SpeakButton text={sentence(res)} lang={lang} label={t('Hear', 'వినండి')} />
          </section>
        )}
      </div>
    </>
  );
}
