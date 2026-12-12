import { useEffect, useState } from 'react';
import { askOffice, listMeetings, listNotices, listServices } from './api.js';
import { MicButton, SpeakButton, speak } from './voice.jsx';
import { MeetingCard, NoticeRow } from './pages.jsx';
import { useSite } from './Site.jsx';
import { toast } from './components/Toasts.jsx';
import Icon from './components/Icon.jsx';

// Ask anything, typed or spoken: the answer comes from the office's own documents and is read aloud when the question was spoken.
function AskBar() {
  const { lang, t } = useSite();
  const [q, setQ] = useState('');
  const [answer, setAnswer] = useState('');
  const [busy, setBusy] = useState(false);
  const label = t('Ask about a service, a paper or an office', 'సేవ, పత్రం లేదా కార్యాలయం గురించి అడగండి');
  const ask = async (text, aloud) => {
    if (text.trim().length < 2) return;
    setBusy(true); setAnswer('');
    try {
      const r = await askOffice(text.trim(), lang);
      setAnswer(r.answer);
      if (aloud) speak(r.answer, lang);
    } catch (e) { toast.push(e.message); } finally { setBusy(false); }
  };
  return (
    <div className="ask">
      <form onSubmit={(e) => { e.preventDefault(); ask(q, false); }}>
        <label className="sr-only" htmlFor="ask">{label}</label>
        <input id="ask" value={q} onChange={(e) => setQ(e.target.value)} placeholder={label} maxLength={600} />
        <MicButton lang={lang} label={t('Ask by speaking', 'మాట్లాడి అడగండి')} onText={(x) => { setQ(x); ask(x, true); }} />
        <button className="btn gold" disabled={busy || q.trim().length < 2}>{busy ? t('Looking…', 'వెతుకుతోంది…') : t('Ask', 'అడగండి')}</button>
      </form>
      <div aria-live="polite">{answer && <div className="answer"><p>{answer}</p><SpeakButton text={answer} lang={lang} label={t('Hear', 'వినండి')} /></div>}</div>
    </div>
  );
}

export default function Home() {
  const { lang, t } = useSite();
  const [services, setServices] = useState([]);
  const [meetings, setMeetings] = useState(null);
  const [notices, setNotices] = useState(null);
  const [meetingFailed, setMeetingFailed] = useState(false);
  const [noticeFailed, setNoticeFailed] = useState(false);
  useEffect(() => { document.title = 'చెప్పు · Cheppu'; }, []);
  useEffect(() => { listServices(lang).then((r) => setServices(r.services)).catch((e) => toast.push(e.message)); }, [lang]);
  useEffect(() => {
    listMeetings().then(setMeetings).catch(() => setMeetingFailed(true));
    listNotices().then((r) => setNotices(r.notices)).catch(() => setNoticeFailed(true));
  }, []);

  return (
    <>
      <section className="hero">
        <div className="wrap hero-grid">
          <div className="hero-panel">
            <h1>
              <span className="hero-word" lang="te">చెప్పు</span>
              <span className="hero-line">{t('Say your problem. Cheppu writes the letter, fills the form and tells you which office to visit.',
                'మీ సమస్య చెప్పండి. చెప్పు లేఖ రాస్తుంది, ఫారం నింపుతుంది, ఏ కార్యాలయానికి వెళ్లాలో చెబుతుంది.')}</span>
            </h1>
            <AskBar />
          </div>
          <ul className="quick">
            {[['/kiosk', 'mic', 'Start by speaking, in 11 languages', 'మాట్లాడి ప్రారంభించండి, 11 భాషల్లో'],
              ['/services', 'check', 'Check if you are eligible', 'మీరు అర్హులో కాదో చూడండి'],
              ['/forms', 'doc', 'Fill an official form', 'ప్రభుత్వ ఫారం నింపండి'],
              ['/track', 'restart', 'See where your request is', 'మీ అర్జీ ఎక్కడ ఉందో చూడండి']].map(([href, icon, en, te]) => (
                <li key={href}><a href={href}><Icon name={icon} size={26} />{t(en, te)}</a></li>
            ))}
          </ul>
        </div>
      </section>

      <section className="playbill section">
        <div className="wrap">
          <div className="sec-head"><h2>{t('What do you need?', 'మీకు ఏం కావాలి?')}</h2><a className="more" href="/services">{t('All services', 'అన్ని సేవలు')}</a></div>
          <ol className="bill">
            {services.map((s, i) => (
              <li key={s.key}><a href={`/services/${s.key}`}><span className="bill-no" aria-hidden="true">{i + 1}</span><span><b>{s.title}</b><small>{s.about}</small></span></a></li>
            ))}
          </ol>
        </div>
      </section>

      <section className="section">
        <div className="wrap two">
          <div>
            <div className="sec-head"><h2>{t('Village meetings', 'గ్రామ సమావేశాలు')}</h2><a className="more" href="/meetings">{t('All meetings', 'అన్నీ')}</a></div>
            {meetingFailed && <p role="alert">{t('Meeting details could not be loaded.', 'సమావేశ వివరాలు రాలేదు.')} <a href="/meetings">{t('Try the meetings page', 'సమావేశాల పేజీ చూడండి')}</a></p>}
            {!meetings && !meetingFailed && <p role="status">{t('Loading…', 'వస్తోంది…')}</p>}
            {meetings && !meetings.upcoming.length && <p className="empty">{t('No meeting is planned now.', 'ప్రస్తుతం సమావేశాలు లేవు.')}</p>}
            <div className="stack">{meetings?.upcoming.slice(0, 3).map((m) => <MeetingCard key={m.id} m={m} />)}</div>
          </div>
          <div>
            <div className="sec-head"><h2>{t('Notices and orders', 'ప్రకటనలు, ఉత్తర్వులు')}</h2><a className="more" href="/notices">{t('All notices', 'అన్నీ')}</a></div>
            {noticeFailed && <p role="alert">{t('Notices could not be loaded.', 'ప్రకటనలు రాలేదు.')} <a href="/notices">{t('Try the notice board', 'ప్రకటనల బోర్డు చూడండి')}</a></p>}
            {!notices && !noticeFailed && <p role="status">{t('Loading…', 'వస్తోంది…')}</p>}
            {notices && !notices.length && <p className="empty">{t('No notices yet.', 'ఇంకా ప్రకటనలు లేవు.')}</p>}
            <div className="rows">{notices?.slice(0, 4).map((n) => <NoticeRow key={n.id} n={n} />)}</div>
          </div>
        </div>
      </section>

      <section className="helplines">
        <div className="wrap">
          <h2>{t('Give a grievance in person at Prajavani', 'ప్రజావాణిలో నేరుగా అర్జీ ఇవ్వండి')}</h2>
          <ul>
            <li><b>{t('Monday', 'సోమవారం')}</b><span>{t('Mandal office, MPDO', 'మండల కార్యాలయం, MPDO')}</span></li>
            <li><b>{t('Monday', 'సోమవారం')}</b><span>{t('Revenue division office, RDO', 'రెవెన్యూ డివిజన్ కార్యాలయం, RDO')}</span></li>
            <li><b>{t('Monday', 'సోమవారం')}</b><span>{t("District office, Collector", 'జిల్లా కార్యాలయం, కలెక్టర్')}</span></li>
            <li><b>{t('Tue, Fri', 'మంగళ, శుక్ర')}</b><span>{t('State, Praja Bhavan, Hyderabad', 'రాష్ట్రం, ప్రజా భవన్, హైదరాబాద్')}</span></li>
          </ul>
          <p className="row"><a className="btn gold" href="/services/grievance">{t('Write the grievance letter', 'అర్జీ రాయండి')}</a><a className="more" href="https://prajavani.cgg.gov.in/" target="_blank" rel="noreferrer">{t('Check its status on the Prajavani site', 'ప్రజావాణి సైట్‌లో స్థితి చూడండి')}</a></p>
        </div>
      </section>
    </>
  );
}
