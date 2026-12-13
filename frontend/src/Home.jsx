import { useEffect, useState } from 'react';
import { listMeetings, listNotices, listServices } from './api.js';
import { Journey } from './Guide.jsx';
import { MeetingCard, NoticeRow } from './pages.jsx';
import { useSite } from './Site.jsx';
import Icon from './components/Icon.jsx';
import { CallHelp } from './Contact.jsx';

export default function Home() {
  const { lang, t } = useSite();
  const [services, setServices] = useState(null);
  const [serviceFailed, setServiceFailed] = useState(false);
  const [meetings, setMeetings] = useState(null);
  const [notices, setNotices] = useState(null);
  const [meetingFailed, setMeetingFailed] = useState(false);
  const [noticeFailed, setNoticeFailed] = useState(false);
  useEffect(() => { document.title = 'చెప్పు · Cheppu'; }, []);
  useEffect(() => {
    let active = true;
    setServices(null); setServiceFailed(false);
    listServices(lang).then((r) => { if (active) setServices(r.services); }).catch(() => { if (active) setServiceFailed(true); });
    return () => { active = false; };
  }, [lang]);
  useEffect(() => {
    listMeetings().then(setMeetings).catch(() => setMeetingFailed(true));
    listNotices().then((r) => setNotices(r.notices)).catch(() => setNoticeFailed(true));
  }, []);

  return (
    <>
      <section className="citizen-hero wrap">
        <div className="citizen-intro">
          <span className="eyebrow">{t('YOUR VOICE. YOUR VILLAGE. YOUR SERVICES.', 'మీ మాట. మీ గ్రామం. మీ సేవలు.')}</span>
          <h1>{t('A helping hand for your office work.', 'మీ కార్యాలయ పనులకు ఒక సహాయక హస్తం.')}</h1>
          <p>{t('Tell us what you need. We’ll help you find the service, prepare your papers and take the next step.', 'మీ అవసరం చెప్పండి. సరైన సేవను వెతకడానికి, పత్రాలు సిద్ధం చేసుకోవడానికి, తదుపరి అడుగు వేయడానికి సహాయం చేస్తాం.')}</p>
          <div className="row"><a className="btn gold" href="/kiosk"><Icon name="mic" size={22} />{t('Start by speaking', 'మాట్లాడి ప్రారంభించండి')}</a><a className="btn ghost" href="/services">{t('Browse services', 'సేవలు చూడండి')}</a></div>
          <p className="hero-caption">{t('11 spoken languages · One question at a time · Typing is always welcome', '11 భాషల్లో మాటలు · ఒక్కో ప్రశ్న · టైప్ కూడా చేయవచ్చు')}</p>
        </div>
        <figure className="citizen-picture"><img src="/images/meetings/community.webp" width="1672" height="941" fetchPriority="high" alt={t('Illustration of village residents of different ages discussing their needs together', 'వివిధ వయసుల గ్రామ పౌరులు తమ అవసరాలు చర్చిస్తున్న చిత్రణ')} /><figcaption>{t('A place for every voice.', 'ప్రతి మాటకూ ఒక చోటు.')}</figcaption></figure>
      </section>
      <nav className="wrap citizen-shortcuts" aria-label={t('Quick actions', 'త్వరిత చర్యలు')}>
        {[['/services', 'check', 'Find a service', 'సేవను వెతకండి'], ['/forms', 'doc', 'Prepare a form', 'ఫారం సిద్ధం చేయండి'], ['/track', 'restart', 'Track a request', 'అర్జీ స్థితి'], ['/guide', 'bag', 'Get step-by-step help', 'దశలవారీ సహాయం']].map(([href, icon, en, te]) => <a key={href} href={href}><Icon name={icon} size={24} /><span>{t(en, te)}</span><span aria-hidden="true">↗</span></a>)}
      </nav>
      <section className="section wrap">
        <div className="sec-head"><div><span className="eyebrow">{t('FROM START TO FINISH', 'ప్రారంభం నుంచి చివరి వరకు')}</span><h2>{t('Your next step, made clear.', 'మీ తదుపరి అడుగు స్పష్టంగా.')}</h2></div><a className="more" href="/guide">{t('Read the guide', 'సూచనలు చదవండి')}</a></div>
        <Journey />
      </section>

      <section className="playbill section">
        <div className="wrap">
          <div className="sec-head"><h2>{t('What do you need?', 'మీకు ఏం కావాలి?')}</h2><a className="more" href="/services">{t('All services', 'అన్ని సేవలు')}</a></div>
          {serviceFailed && <p role="alert">{t('Services could not be loaded.', 'సేవలు రాలేదు.')} <a href="/services">{t('Try the services page', 'సేవల పేజీ చూడండి')}</a></p>}
          {!services && !serviceFailed && <p role="status">{t('Loading services…', 'సేవలు వస్తున్నాయి…')}</p>}
          {services?.length === 0 && <p>{t('No services are listed yet. Ask the village office for help.', 'ఇంకా సేవలు జాబితాలో లేవు. గ్రామ కార్యాలయంలో సహాయం అడగండి.')}</p>}
          <ol className="bill">
            {services?.map((s, i) => (
              <li key={s.key}><a href={`/services/${s.key}`}><span className="bill-no" aria-hidden="true">{i + 1}</span><span><b>{s.title}</b><small>{s.about}</small></span></a></li>
            ))}
          </ol>
        </div>
      </section>

      <section className="wrap guide-prepare citizen-help">
        <img src="/images/citizens/office-help.webp" width="1536" height="1024" loading="lazy" decoding="async" alt={t('Illustration of an older resident getting help with her papers at a village office', 'గ్రామ కార్యాలయంలో పత్రాల విషయంలో సహాయం పొందుతున్న వృద్ధురాలి చిత్రణ')} />
        <div>
          <span className="eyebrow">{t('A LITTLE GUIDANCE GOES A LONG WAY', 'కొంచెం మార్గదర్శనం, ఎంతో సహాయం')}</span>
          <h2>{t('Not sure where to begin?', 'ఎక్కడ ప్రారంభించాలో తెలియడం లేదా?')}</h2>
          <p>{t('You do not need to know the name of a form. Tell Cheppu what you need, in your own words. We will take it one question at a time.', 'మీకు ఫారం పేరు తెలియనవసరం లేదు. మీ అవసరం మీ మాటల్లో చెప్పుకు చెప్పండి. ఒక్కో ప్రశ్నతో ముందుకు వెళ్దాం.')}</p>
          <div className="row"><a className="btn" href="/kiosk">{t('Talk to Cheppu', 'చెప్పుతో మాట్లాడండి')}</a><a className="more" href="/guide">{t('See how it works', 'ఎలా ఉపయోగించాలో చూడండి')}</a></div>
        </div>
      </section>

      <section className="section">
        <CallHelp compact />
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
