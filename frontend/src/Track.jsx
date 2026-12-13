import { useState } from 'react';
import { bcp } from './languages.js';
import { SpeakButton, speak, VoiceField } from './voice.jsx';
import { PageHead, useSite } from './Site.jsx';

// A citizen checks a request with their mobile and the CH- reference. With the mobile alone they see dates and status only:
// anyone can type a number, so the page does not say what was asked for.
const STATUS = {
  received: ['Received', 'అందింది'], in_progress: ['In progress', 'పరిశీలనలో ఉంది'], approved: ['Approved', 'ఆమోదించబడింది'],
  rejected: ['Rejected', 'తిరస్కరించబడింది'], closed: ['Closed', 'ముగిసింది'],
};
// Each step on its own: a letter is not a filed complaint, and the office closing a case is not the problem being fixed.
const STAGE = {
  letter: ['Letter ready', 'లేఖ సిద్ధం'], sent: ['Sent to the office', 'కార్యాలయానికి పంపబడింది'],
  acknowledged: ['Office acknowledged', 'కార్యాలయం స్వీకరించింది'], office_done: ['Office answered', 'కార్యాలయం సమాధానం ఇచ్చింది'],
  citizen_fixed: ['You confirmed it is fixed', 'పరిష్కారమైందని మీరు చెప్పారు'],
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
  const date = (d) => new Date(d).toLocaleDateString(bcp(lang), { day: 'numeric', month: 'long', year: 'numeric' });
  const say = (s) => t(...(STATUS[s] || [s, s]));
  const sentence = (r) => (r.requests ? r.requests.map((x) => `${date(x.submitted_at)}: ${say(x.status)}`).join('. ') : [r.title, say(r.status), r.note].filter(Boolean).join('. '));
  const fixed = async (yes) => {
    setBusy(true); setErr('');
    try {
      const r = await fetch('/api/track/fixed', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ mobile, ref: toRef(ref), fixed: yes }) });
      const body = await r.json();
      if (!r.ok) throw new Error(body.detail || t('Something went wrong', 'పొరపాటు జరిగింది'));
      setRes(body);
      speak(yes ? t('Thank you. We noted that it is fixed.', 'ధన్యవాదాలు. పరిష్కారమైందని నమోదు చేశాం.') : t('We told the office it is not fixed yet.', 'ఇంకా పరిష్కారం కాలేదని కార్యాలయానికి తెలిపాం.'), lang);
    } catch (x) { setErr(x.message); } finally { setBusy(false); }
  };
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
  return (
    <>
      <PageHead title={t('Track a request', 'అర్జీ స్థితి')} lede={t('Give your mobile number. Add the reference that starts with CH to see everything about one request.', 'మీ మొబైల్ నంబర్ ఇవ్వండి. ఒక అర్జీ పూర్తి వివరాలకు CH తో మొదలయ్యే రిఫరెన్స్ కూడా ఇవ్వండి.')} />
      <div className="wrap section narrow">
        <form className="panel" onSubmit={check}>
          <VoiceField id="mobile" number label={t('Mobile number', 'మొబైల్ నంబర్')} value={mobile} onChange={setMobile} lang={lang} t={t} autoComplete="tel" required />
          <VoiceField id="ref" label={t('Reference (if you have it)', 'రిఫరెన్స్ (ఉంటే)')} value={ref} onChange={setRef} onBlur={() => setRef(toRef(ref))} lang={lang} t={t} placeholder="CH-1A2B3C" autoCapitalize="characters" />
          <button className="btn" disabled={busy}>{busy ? t('Checking…', 'చూస్తోంది…') : t('Check', 'చూడండి')}</button>
        </form>
        {err && <p className="note" role="alert">{err}</p>}
        {res?.requests && (
          <section className="check" aria-live="polite">
            <h2>{t('Requests from this number', 'ఈ నంబర్ నుంచి అర్జీలు')}: {res.requests.length}</h2>
            <ul>{res.requests.map((r) => <li key={r.submitted_at}>{date(r.submitted_at)}: <b>{say(r.status)}</b></li>)}</ul>
            <p>{t('Add the reference to see the details.', 'వివరాలకు రిఫరెన్స్ ఇవ్వండి.')}</p>
            <SpeakButton text={sentence(res)} lang={lang} label={t('Hear', 'వినండి')} />
          </section>
        )}
        {res && !res.requests && (
          <section className={`check ${res.status === 'approved' ? 'is-ok' : res.status === 'rejected' ? 'is-no' : ''}`} aria-live="polite">
            <p className="when">{res.ref}</p>
            <h2>{say(res.status)}</h2>
            <p><b>{res.title}</b>{res.office && `, ${res.office.replace(/\s*\(SAMPLE[^)]*\)/g, '')}`}</p>
            <p>{t('Submitted', 'ఇచ్చిన తేదీ')}: {date(res.submitted_at)}{res.updated_at && `. ${t('Updated', 'మార్పు')}: ${date(res.updated_at * 1000)}`}</p>
            {res.due_at && <p>{res.department}. {t('Answer due by', 'సమాధానం రావలసిన తేదీ')}: {date(res.due_at * 1000)}</p>}
            {res.note && <p>{res.note}</p>}
            {res.stages && (
              <ol className="stages" aria-label={t('Where it is', 'ఎక్కడ ఉంది')}>
                {res.stages.filter((s) => s.key !== 'citizen_fixed' || s.answer).map((s) => (
                  <li key={s.key} className={s.done ? 'done' : s.answer === 'no' ? 'no' : ''}>
                    {s.done ? '✓ ' : s.answer === 'no' ? '✗ ' : '○ '}
                    {s.key === 'citizen_fixed' && s.answer === 'no' ? t('You said it is not fixed: the office has been told', 'పరిష్కారం కాలేదని మీరు చెప్పారు: కార్యాలయానికి తెలిపాం') : t(...STAGE[s.key])}
                    {s.ref && `: ${s.ref}`}
                  </li>
                ))}
              </ol>
            )}
            {res.can_confirm && res.citizen_fixed !== 'yes' && (
              <div className="fixed-ask">
                <p><b>{t('Is the problem really fixed?', 'సమస్య నిజంగా పరిష్కారమైందా?')}</b></p>
                <button className="btn" type="button" disabled={busy} onClick={() => fixed(true)}>{t('Yes, fixed', 'అవును, అయింది')}</button>{' '}
                <button className="btn ghost" type="button" disabled={busy} onClick={() => fixed(false)}>{t('No, not fixed', 'లేదు, కాలేదు')}</button>
              </div>
            )}
            <SpeakButton text={sentence(res)} lang={lang} label={t('Hear', 'వినండి')} />
          </section>
        )}
      </div>
    </>
  );
}
