import { useEffect, useRef, useState } from 'react';
import { askMeeting, checkEligibility, deleteChat, listMeetings, listNotices, listServices } from './api.js';
import { hush, MicButton, speak, SpeakButton, VoiceField } from './voice.jsx';
import { PageHead, useSite } from './Site.jsx';
import { toast } from './components/Toasts.jsx';
import Icon from './components/Icon.jsx';
import { bcp } from './languages.js';

const day = (d, lang, opts = { day: 'numeric', month: 'long', year: 'numeric' }) => {
  const x = new Date(`${d}T00:00:00`);
  return Number.isNaN(+x) ? d : x.toLocaleDateString(bcp(lang), opts);
};
const clock = (hm, lang) => {
  const x = new Date(`2000-01-01T${hm}`);
  return Number.isNaN(+x) ? hm : x.toLocaleTimeString(bcp(lang), { hour: 'numeric', minute: '2-digit' });
};
// The tag is for the office to act on; citizens see one plain line instead (see Service).
const plain = (s) => s.replace(/\s*\(SAMPLE[^)]*\)/g, '');

/* ---------- meetings ---------- */

// A question sent before the meeting reaches the office list, so it can go on the agenda.
function MeetingQuestion({ id }) {
  const { lang, t } = useSite();
  const [q, setQ] = useState('');
  const [name, setName] = useState('');
  const [state, setState] = useState(''); // '', 'sending', 'sent', or the error
  const send = async (e) => {
    e.preventDefault();
    setState('sending');
    try { await askMeeting(id, q, name, lang); setQ(''); setState('sent'); } catch (x) { setState(x.message); }
  };
  return (
    <details><summary>{t('Send a question for this meeting', 'ఈ సమావేశానికి ప్రశ్న పంపండి')}</summary>
      <form onSubmit={send}>
        <VoiceField id={`mq-${id}`} area rows={2} label={t('Your question', 'మీ ప్రశ్న')} value={q} onChange={setQ} lang={lang} t={t} maxLength={300} required />
        <VoiceField id={`mn-${id}`} label={t('Your name (if you like)', 'మీ పేరు (ఇష్టమైతే)')} value={name} onChange={setName} lang={lang} t={t} maxLength={80} autoComplete="name" />
        <button className="btn" disabled={state === 'sending' || !q.trim()}>{t('Send to the office', 'కార్యాలయానికి పంపండి')}</button>
        {state === 'sent' && <p role="status">{t('Sent. The office sees it before the meeting.', 'పంపాం. సమావేశానికి ముందు కార్యాలయం చూస్తుంది.')}</p>}
        {state && state !== 'sent' && state !== 'sending' && <p role="alert">{state}</p>}
      </form>
    </details>
  );
}

export function MeetingCard({ m, past }) {
  const { lang, t } = useSite();
  const when = `${day(m.date, lang)}, ${clock(m.time, lang)}`;
  const aloud = [m.name, when, m.description, ...(m.agenda || []).map((a) => [a.name, a.description].filter(Boolean).join(': '))].filter(Boolean).join('. ');
  const share = [`*Cheppu · ${t(past ? 'Meeting details' : 'Meeting invitation', past ? 'సమావేశ వివరాలు' : 'సమావేశ ఆహ్వానం')}*`, m.name, `${when} IST`, m.description,
    ...(m.agenda || []).map((a) => `• ${a.name}${a.description ? `: ${a.description}` : ''}`),
    `${location.origin}/meetings#${encodeURIComponent(m.id)}`].filter(Boolean).join('\n\n');
  return (
    <article id={m.id} className={`meeting${past ? ' is-past' : ''}`}>
      <p className="meeting-date" aria-hidden="true"><b>{day(m.date, lang, { day: 'numeric' })}</b>{day(m.date, lang, { month: 'short' })}</p>
      <div>
        <h3>{m.name}</h3>
        <p className="when">{when}{past && ` · ${t('held', 'జరిగింది')}`}</p>
        {m.description && <p>{m.description}</p>}
        {!!m.agenda?.length && (
          <details><summary>{t('What will be discussed', 'చర్చించే విషయాలు')}</summary>
            <ol>{m.agenda.map((a, i) => <li key={i}><b>{a.name}</b>{a.description && ` ${a.description}`}</li>)}</ol>
          </details>
        )}
        {!past && <MeetingQuestion id={m.id} />}
        <div className="row"><SpeakButton text={aloud} lang={lang} label={t('Hear', 'వినండి')} /><a className="more" href={`https://wa.me/?text=${encodeURIComponent(share)}`} target="_blank" rel="noreferrer">{t('Share on WhatsApp', 'WhatsAppలో పంచుకోండి')}</a></div>
      </div>
    </article>
  );
}

export function Meetings() {
  const { t } = useSite();
  const [m, setM] = useState(null);
  const [failed, setFailed] = useState(false);
  const load = () => { setFailed(false); setM(null); listMeetings().then(setM).catch(() => setFailed(true)); };
  useEffect(load, []);
  useEffect(() => { if (m && location.hash) document.getElementById(location.hash.slice(1))?.scrollIntoView(); }, [m]);
  return (
    <>
      <PageHead title={t('Meetings', 'సమావేశాలు')} lede={t('Gram Sabha and other meetings, with the date and what will be discussed.', 'గ్రామ సభ మరియు ఇతర సమావేశాల తేదీలు, చర్చించే విషయాలు.')} />
      <div className="wrap section">
        <figure className="meeting-hero">
          <img src="/images/meetings/community.webp" width="1672" height="941" alt={t('Illustration of residents discussing village needs at a community meeting', 'గ్రామ సమావేశంలో అవసరాల గురించి చర్చిస్తున్న ప్రజల దృష్టాంతం')} fetchPriority="high" />
          <figcaption>{t('Community meeting illustration', 'గ్రామ సమావేశం దృష్టాంతం')}</figcaption>
        </figure>
        <div className="meeting-layout">
          <div>
            <div className="sec-head"><h2>{t('Upcoming meetings', 'రాబోయే సమావేశాలు')}</h2><span className="when">{t('Times in IST', 'సమయాలు ISTలో')}</span></div>
            {!m && !failed && <p className="empty" role="status">{t('Loading…', 'వస్తోంది…')}</p>}
            {failed && <div className="note" role="alert"><p>{t('Meeting details could not be loaded. Please try again.', 'సమావేశ వివరాలు రాలేదు. మళ్లీ ప్రయత్నించండి.')}</p><button type="button" className="btn ghost" onClick={load}>{t('Try again', 'మళ్లీ ప్రయత్నించండి')}</button></div>}
            {m && !m.upcoming.length && <div className="note"><h3>{t('No upcoming meeting is listed', 'రాబోయే సమావేశం నమోదు కాలేదు')}</h3><p>{t('Check back for the next announcement. You can still view notices or prepare your request.', 'తదుపరి ప్రకటన కోసం మళ్లీ చూడండి. ప్రకటనలు చూడవచ్చు లేదా మీ అర్జీ సిద్ధం చేసుకోవచ్చు.')}</p><a className="more" href="/notices">{t('View notices', 'ప్రకటనలు చూడండి')}</a></div>}
            <div className="stack">{m?.upcoming.map((x) => <MeetingCard key={x.id} m={x} />)}</div>
            {!!m?.past.length && <><h2 className="group-title">{t('Past meetings', 'జరిగిన సమావేశాలు')}</h2><div className="stack">{m.past.map((x) => <MeetingCard key={x.id} m={x} past />)}</div></>}
          </div>
          <aside className="meeting-prepare">
            <img src="/images/meetings/prepare.webp" width="1672" height="941" alt="" loading="lazy" decoding="async" />
            <div><h2>{t('Before you attend', 'హాజరయ్యే ముందు')}</h2><p>{t('Read the agenda, note your questions, and check the latest notice for the venue and any papers to bring.', 'అజెండా చదవండి, మీ ప్రశ్నలు రాసుకోండి. వేదిక, తీసుకురావాల్సిన పత్రాల కోసం తాజా ప్రకటన చూడండి.')}</p><a className="btn ghost" href="/notices">{t('Read the notice board', 'ప్రకటనల బోర్డు చూడండి')}</a><a className="more" href="/services/grievance">{t('Prepare a grievance', 'అర్జీ సిద్ధం చేయండి')}</a></div>
          </aside>
        </div>
      </div>
    </>
  );
}

/* ---------- notices ---------- */

const KINDS = { notification: ['Notification', 'ప్రకటన'], order: ['Government order', 'ప్రభుత్వ ఉత్తర్వు'], eligibility: ['Who can apply', 'అర్హత'], grievance: ['Grievance', 'ఫిర్యాదు'], guide: ['Guide', 'మార్గదర్శి'] };

const inLang = (n, t) => ({ title: t(n.title, n.title_te || n.title), body: t(n.body, n.body_te || n.body) });

export function NoticeRow({ n }) {
  const { lang, t } = useSite();
  return (
    <a className="notice-row" href={`/notices#${n.id}`}>
      <small>{t(...KINDS[n.kind])} · {day(n.date, lang)}</small><b>{inLang(n, t).title}</b>
    </a>
  );
}

export function Notices() {
  const { lang, t } = useSite();
  const [list, setList] = useState(null);
  const [kind, setKind] = useState('');
  const [failed, setFailed] = useState(false);
  const load = () => { setFailed(false); setList(null); listNotices().then((r) => setList(r.notices)).catch(() => setFailed(true)); };
  useEffect(load, []);
  useEffect(() => { if (list && location.hash) document.getElementById(location.hash.slice(1))?.scrollIntoView(); }, [list]);
  const kinds = Object.keys(KINDS).filter((k) => list?.some((n) => n.kind === k));
  return (
    <>
      <PageHead title={t('Notices and orders', 'ప్రకటనలు, ఉత్తర్వులు')} lede={t('Government notifications, orders, who can apply, and where to take a grievance.', 'ప్రభుత్వ ప్రకటనలు, ఉత్తర్వులు, ఎవరు అర్హులు, ఫిర్యాదు ఎక్కడ ఇవ్వాలి.')} />
      <div className="wrap section narrow">
        {!list && !failed && <p className="empty" role="status">{t('Loading…', 'వస్తోంది…')}</p>}
        {failed && <div className="note" role="alert"><p>{t('Notices could not be loaded. Please try again.', 'ప్రకటనలు రాలేదు. మళ్లీ ప్రయత్నించండి.')}</p><button type="button" className="btn ghost" onClick={load}>{t('Try again', 'మళ్లీ ప్రయత్నించండి')}</button></div>}
        {kinds.length > 1 && (
          <div className="chips" role="group" aria-label={t('Show', 'చూపించు')}>
            {['', ...kinds].map((k) => <button key={k} type="button" aria-pressed={kind === k} onClick={() => setKind(k)}>{k ? t(...KINDS[k]) : t('All', 'అన్నీ')}</button>)}
          </div>
        )}
        {list && !list.length && <p className="empty">{t('No notices yet.', 'ఇంకా ప్రకటనలు లేవు.')}</p>}
        {list?.filter((n) => !kind || n.kind === kind).map((n) => {
          const x = inLang(n, t);
          return (
            <article className="notice" key={n.id} id={n.id}>
              <p className="when">{t(...KINDS[n.kind])} · {day(n.date, lang)}</p>
              <h2>{x.title}</h2>
              <p>{x.body}</p>
              <div className="row">
                <SpeakButton text={`${x.title}. ${x.body}`} lang={lang} label={t('Hear', 'వినండి')} />
                {n.source_url && <a className="more" href={n.source_url} target="_blank" rel="noreferrer">{t('Government source', 'ప్రభుత్వ మూలం')}</a>}
              </div>
            </article>
          );
        })}
      </div>
    </>
  );
}

/* ---------- services ---------- */

function useServices() {
  const { lang } = useSite();
  const [list, setList] = useState(null);
  useEffect(() => {
    let active = true;
    listServices(lang).then((r) => { if (active) setList(r.services); }).catch((e) => { if (active) { setList([]); toast.push(e.message); } });
    return () => { active = false; };
  }, [lang]);
  return list;
}

export function Services() {
  const { t } = useSite();
  const list = useServices();
  return (
    <>
      <PageHead title={t('Services', 'సేవలు')} lede={t('Choose a service to see who can apply, which papers to carry and which office to visit.', 'ఎవరు అర్హులు, ఏ పత్రాలు కావాలి, ఏ కార్యాలయానికి వెళ్లాలి అని చూడటానికి సేవను ఎంచుకోండి.')}
        image={{ src: '/images/citizens/office-help.webp', width: 1536, height: 1024, alt: t('Illustration of residents reviewing papers with a village-office worker', 'గ్రామ కార్యాలయ ఉద్యోగితో పత్రాలు చూస్తున్న పౌరుల చిత్రణ') }} />
      <div className="wrap section">
        <ol className="index">
          {list?.map((s, i) => (
            <li key={s.key}><a href={`/services/${s.key}`}>
              <span className="index-no" aria-hidden="true">{i + 1}</span>
              <span><b>{s.title}</b><small>{s.about}</small></span>
              <span className="index-tag">{s.has_check ? t('Eligibility check', 'అర్హత తనిఖీ') : t('Letter', 'లేఖ')}</span>
            </a></li>
          ))}
        </ol>
      </div>
    </>
  );
}

// The same questions Cheppu asks on the phone, one at a time: each is read aloud and can be tapped, typed or spoken.
function EligibilityCheck({ service }) {
  const { lang, t } = useSite();
  const [s, setS] = useState(null); // the server's last answer: {answers, status, question, reason, unclear, total}
  const [busy, setBusy] = useState(false);
  const [typed, setTyped] = useState('');
  const request = useRef(0);
  const conversation = useRef(crypto.randomUUID());
  useEffect(() => { // language changed midway: the same question again, in the new language
    const mine = ++request.current;
    setBusy(!!s);
    if (s) checkEligibility(service.key, { answers: s.answers, lang })
      .then((value) => { if (mine === request.current) setS(value); })
      .catch(() => {})
      .finally(() => { if (mine === request.current) setBusy(false); });
    return () => { request.current++; hush(); };
  }, [lang]); // eslint-disable-line react-hooks/exhaustive-deps

  const apply = () => {
    try { sessionStorage.setItem('cheppu_from', JSON.stringify({ service: service.key, answers: s?.answers || {} })); } catch { /* private mode: the kiosk asks again */ }
  };
  const send = async (text, answers = s?.answers || {}) => {
    const mine = ++request.current;
    setBusy(true);
    try {
      const r = await checkEligibility(service.key, { answers, text, lang, conversation_id: conversation.current });
      if (mine !== request.current) return;
      setS(r); setTyped('');
      const sorry = t('I did not understand. ', 'అర్థం కాలేదు. ');
      speak(r.status === 'ask' ? (r.unclear ? sorry : '') + r.question.question + (r.question.options.length ? ` ${r.question.options.map((o) => o.label).join(', ')}` : '')
        : r.status === 'eligible' && Object.values(r.answers).includes('unsure') ? t('You can apply. The office checks your papers and makes the final decision.', 'మీరు దరఖాస్తు చేయవచ్చు. కార్యాలయం మీ పత్రాలు పరిశీలించి తుది నిర్ణయం తీసుకుంటుంది.')
        : r.status === 'eligible' ? t('You look eligible. You can apply now.', 'మీరు అర్హులు. ఇప్పుడు దరఖాస్తు చేయవచ్చు.') : r.reason, lang);
    } catch (e) { if (mine === request.current) toast.push(e.message); } finally { if (mine === request.current) setBusy(false); }
  };
  const restart = () => { request.current++; hush(); setBusy(false); setS(null); };
  const remove = async () => {
    try { await deleteChat(conversation.current); conversation.current = crypto.randomUUID(); restart(); }
    catch (e) { toast.push(e.message); }
  };

  if (!s) return (
    <section className="check"><button type="button" className="btn ghost" disabled={busy} onClick={remove}>{t('Delete saved check', 'సేవ్ చేసిన తనిఖీని తొలగించు')}</button>
      <h2>{t('Can you apply?', 'మీరు అర్హులా?')}</h2>
      <p>{t('Answer a few questions before you fill anything. Redacted text is saved for staff review and testing; audio is not saved.', 'కొన్ని ప్రశ్నలకు సమాధానం చెప్పండి. గుర్తింపు సంఖ్యలు తొలగించిన సంభాషణను సమీక్ష కోసం సేవ్ చేస్తాము. ఆడియో సేవ్ చేయము.')}</p>
      <button type="button" className="btn" disabled={busy} onClick={() => send('', {})}>{t('Start the check', 'తనిఖీ ప్రారంభించండి')}</button>
    </section>
  );
  if (s.status !== 'ask') {
    const ok = s.status === 'eligible';
    const sure = !Object.values(s.answers).includes('unsure');
    return (
      <section className={`check ${ok ? 'is-ok' : 'is-no'}`} aria-live="polite"><button type="button" className="btn ghost" disabled={busy} onClick={remove}>{t('Delete saved check', 'సేవ్ చేసిన తనిఖీని తొలగించు')}</button>
        <h2>{ok ? sure ? t('You look eligible', 'మీరు అర్హులుగా కనిపిస్తున్నారు') : t('You can apply', 'మీరు దరఖాస్తు చేయవచ్చు') : t('You may not be eligible', 'మీరు అర్హులు కాకపోవచ్చు')}</h2>
        {s.reason && <p>{s.reason}</p>}
        <p>{t('The office checks your papers and makes the final decision.', 'కార్యాలయం మీ పత్రాలు పరిశీలించి తుది నిర్ణయం తీసుకుంటుంది.')}</p>
        <div className="row">
          <a className="btn gold" href="/kiosk" onClick={apply}>{ok ? t('Apply by speaking', 'మాట్లాడి దరఖాస్తు చేయండి') : t('Apply anyway', 'అయినా దరఖాస్తు చేయండి')}</a>
          <button type="button" className="btn ghost" onClick={restart}>{t('Check again', 'మళ్లీ చూడండి')}</button>
        </div>
      </section>
    );
  }
  const q = s.question;
  const options = q.kind === 'yes_no' ? [{ value: 'yes', label: t('Yes', 'అవును') }, { value: 'no', label: t('No', 'కాదు') }] : q.options;
  return (
    <section className="check"><button type="button" className="btn ghost" disabled={busy} onClick={remove}>{t('Delete saved check', 'సేవ్ చేసిన తనిఖీని తొలగించు')}</button>
      <p className="when">{t('Question', 'ప్రశ్న')} {Object.keys(s.answers).length + 1}</p>
      <h2 aria-live="polite">{q.question}</h2>
      {s.unclear && <p role="alert">{t('I did not understand. Please answer again.', 'అర్థం కాలేదు. మళ్లీ చెప్పండి.')}</p>}
      {(!!options.length || q.unsure) && <div className="options">{[...options, ...(q.unsure ? [q.unsure] : [])].map((o) => <button key={o.value} type="button" className="option" disabled={busy} onClick={() => send(o.value)}>{o.label}</button>)}</div>}
      <form className="field-box" onSubmit={(e) => { e.preventDefault(); if (typed.trim()) send(typed); }}>
        {q.kind === 'number' && <><input value={typed} onChange={(e) => setTyped(e.target.value)} inputMode="numeric" aria-label={q.question} autoFocus /><button className="btn" disabled={busy || !typed.trim()}>{t('Next', 'తర్వాత')}</button></>}
        <MicButton key={q.key} lang={lang} question={q.question} label={t('Speak the answer', 'సమాధానం చెప్పండి')} onText={(x) => send(x)} />
        <SpeakButton key={`${q.key}-s`} text={q.question} lang={lang} label={t('Hear', 'వినండి')} />
      </form>
      <button type="button" className="more" onClick={restart}>{t('Stop the check', 'తనిఖీ ఆపండి')}</button>
    </section>
  );
}

export function Service({ id }) {
  const { lang, t } = useSite();
  const list = useServices();
  const s = list?.find((x) => x.key === id);
  if (!list) return <p className="wrap empty">{t('Loading…', 'వస్తోంది…')}</p>;
  if (!s) return <NotFound />;
  const docs = s.documents.map(plain);
  const sample = [s.office, ...s.documents].some((x) => x.includes('(SAMPLE'));
  const start = () => { try { sessionStorage.setItem('cheppu_from', JSON.stringify({ service: s.key, answers: {} })); } catch { /* the kiosk asks which service */ } };
  return (
    <>
      <section id="service-eligibility" tabIndex={-1}><PageHead title={s.title} lede={s.about} crumbs={[['/services', t('Services', 'సేవలు')]]} /></section>
      <div className="wrap section article">
        <div>
          {s.has_check && <EligibilityCheck service={s} />}
          <section id="service-documents" tabIndex={-1}><h2>{t('Papers to carry', 'తీసుకెళ్లాల్సిన పత్రాలు')}</h2>
          <ul className="papers">{docs.map((d) => <li key={d}><Icon name="check" size={20} />{d}</li>)}</ul>
          {sample && <p className="note">{t('This list is not confirmed by the office yet. Ask the office before you go.', 'ఈ జాబితాను కార్యాలయం ఇంకా నిర్ధారించలేదు. వెళ్లే ముందు కార్యాలయంలో అడగండి.')}</p>}
          <SpeakButton text={`${t('Papers to carry', 'తీసుకెళ్లాల్సిన పత్రాలు')}. ${docs.join('. ')}`} lang={lang} label={t('Hear the list', 'జాబితా వినండి')} />
          </section><h2>{t('What Cheppu will ask', 'చెప్పు అడిగేవి')}</h2>
          <p>{s.asks.join(', ')}.</p>
        </div>
        <aside className="facts">
          <h2>{t('Apply', 'దరఖాస్తు')}</h2>
          <a className="btn" href="/kiosk" onClick={start}><Icon name="mic" size={20} />{t('Apply by speaking', 'మాట్లాడి దరఖాస్తు చేయండి')}</a>
          {s.forms.map((f) => <a key={f.id} className="btn ghost" href={`/forms/${f.id}`}><Icon name="doc" size={20} />{t('Fill the official form', 'ప్రభుత్వ ఫారం నింపండి')}</a>)}
          <dl><div><dt>{t('Submit at', 'ఎక్కడ ఇవ్వాలి')}</dt><dd>{plain(s.office)}</dd></div></dl>
          <section id="service-sources" tabIndex={-1}>{!!s.sources.length && (
            <><h3>{t('Where the rules come from', 'నియమాల మూలం')}</h3>
              <ul>{s.sources.map((x) => <li key={x.url}><a href={x.url} target="_blank" rel="noreferrer">{x.title}</a></li>)}</ul>
              {s.verified_on && <p className="when">{t('Checked on', 'పరిశీలించిన తేదీ')} {day(s.verified_on, lang)}</p>}</>
          )}</section>
        </aside>
      </div>
    </>
  );
}

export function NotFound() {
  const { t } = useSite();
  return (
    <>
      <PageHead title={t('This page does not exist', 'ఈ పేజీ లేదు')} lede={t('The address may have changed. Start again from the services.', 'చిరునామా మారి ఉండవచ్చు. సేవల నుంచి మళ్లీ ప్రారంభించండి.')}><a className="btn" href="/services">{t('See all services', 'అన్ని సేవలు చూడండి')}</a></PageHead>
      <div className="section" />
    </>
  );
}
