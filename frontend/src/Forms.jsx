import { useEffect, useRef, useState } from 'react';
import { fillForm, listForms, matchForm, openForm } from './api.js';
import { navigate } from './router.js';
import { hush, speak, useMic, VoiceField } from './voice.jsx';
import { NotFound } from './pages.jsx';
import { PageHead, useSite } from './Site.jsx';
import { toast } from './components/Toasts.jsx';
import Icon from './components/Icon.jsx';

const slug = (s) => (s || 'form').replace(/[^\w.-]+/g, '_').slice(0, 60);

/** /forms lists every official form and finds one from a spoken problem; /forms/:id fills it. */
export default function Forms({ id }) {
  return id ? <Fill id={id} /> : <Find />;
}

function Find() {
  const { lang, t } = useSite();
  const [forms, setForms] = useState(null);
  const [problem, setProblem] = useState('');
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const load = () => { setFailed(false); setForms(null); listForms().then((r) => setForms(r.forms)).catch(() => setFailed(true)); };
  useEffect(load, []);
  const find = async (e) => {
    e.preventDefault();
    setBusy(true);
    try { navigate(`/forms/${(await matchForm(problem.trim(), lang)).form.id}`); } catch (err) { toast.push(err.message); } finally { setBusy(false); }
  };
  return (
    <>
      <PageHead title={t('Official forms', 'ప్రభుత్వ ఫారాలు')} lede={t('Say what you need and Cheppu opens the right form. Speak the answers, then download the filled form.', 'మీకు ఏం కావాలో చెప్పండి, చెప్పు సరైన ఫారం తెరుస్తుంది. సమాధానాలు మాట్లాడండి, నింపిన ఫారం డౌన్‌లోడ్ చేసుకోండి.')}
        image={{ src: '/images/meetings/prepare.webp', width: 1672, height: 941, alt: t('Illustration of two residents preparing their documents together', 'కలిసి పత్రాలు సిద్ధం చేసుకుంటున్న ఇద్దరు పౌరుల చిత్రణ') }} />
      <div className="wrap section narrow">
        {!!forms?.length && (
          <form className="panel" onSubmit={find}>
            <VoiceField id="problem" area rows={3} label={t('What do you need?', 'మీకు ఏం కావాలి?')} value={problem} onChange={setProblem} lang={lang} t={t} placeholder={t('For example: my mother needs a widow pension', 'ఉదాహరణ: మా అమ్మకు వితంతు పెన్షన్ కావాలి')} />
            <button className="btn" disabled={busy || problem.trim().length < 3}>{busy ? t('Finding…', 'వెతుకుతోంది…') : t('Find my form', 'నా ఫారం వెతకండి')}</button>
          </form>
        )}
        {!forms && !failed && <p className="empty" role="status">{t('Loading…', 'వస్తోంది…')}</p>}
        {failed && <div className="note" role="alert"><p>{t('Forms could not be loaded. Please try again.', 'ఫారాలు రాలేదు. మళ్లీ ప్రయత్నించండి.')}</p><button type="button" className="btn ghost" onClick={load}>{t('Try again', 'మళ్లీ ప్రయత్నించండి')}</button></div>}
        {forms && !forms.length && <p className="empty">{t('No forms are ready yet. You can still apply by speaking.', 'ఫారాలు ఇంకా సిద్ధంగా లేవు. మాట్లాడి దరఖాస్తు చేయవచ్చు.')} <a className="more" href="/services">{t('See the services', 'సేవలు చూడండి')}</a></p>}
        <ul className="index">
          {forms?.map((f) => (
            <li key={f.id}><a href={`/forms/${f.id}`}>
              <span className="index-no" aria-hidden="true"><Icon name="doc" size={28} /></span>
              <span><b>{f.title}</b><small>{f.office}</small></span>
              <span className="index-tag">{f.fields.length} {t('questions', 'ప్రశ్నలు')}</span>
            </a></li>
          ))}
        </ul>
      </div>
    </>
  );
}

function Fill({ id }) {
  const { lang, t } = useSite();
  const [form, setForm] = useState(null); // {form, labels} | false when it does not exist
  const [values, setValues] = useState({});
  const [record, setRecord] = useState('');
  const [ref, setRef] = useState('');
  const [busy, setBusy] = useState(false);
  const [url, setUrl] = useState('');
  const [asking, setAsking] = useState(''); // the field being asked aloud, in the hands-free round
  const [failed, setFailed] = useState(false);
  const round = useRef(0);
  const mic = useMic(lang);
  const loading = useRef(0);
  const load = () => {
    const mine = ++loading.current;
    setFailed(false);
    openForm(id, lang).then((r) => { if (mine === loading.current) setForm(r.form ? r : false); })
      .catch((e) => { if (mine === loading.current) e.status === 404 ? setForm(false) : setFailed(true); });
    return () => { loading.current++; };
  };
  useEffect(load, [id, lang]);
  useEffect(() => { setAsking(''); return () => { round.current += 1; hush(); }; }, [lang]);
  useEffect(() => () => { if (url) URL.revokeObjectURL(url); }, [url]);

  if (form === false) return <NotFound />;
  if (failed && !form) return <div className="wrap section" role="alert"><p>{t('This form could not be loaded. Please try again.', 'ఈ ఫారం రాలేదు. మళ్లీ ప్రయత్నించండి.')}</p><button type="button" className="btn ghost" onClick={load}>{t('Try again', 'మళ్లీ ప్రయత్నించండి')}</button></div>;
  if (!form) return <p className="wrap empty">{t('Loading…', 'వస్తోంది…')}</p>;
  const { fields, title, office, documents, service } = form.form;
  const name = (f) => form.labels[f.key] || f.label_en;
  const set = (k, v) => setValues((x) => ({ ...x, [k]: v }));

  const stopAsking = () => { round.current += 1; hush(); mic.stop(); setAsking(''); };
  // Hands free: read each empty field, listen, write it in, go on. Silence twice moves to the next field.
  const askAll = async () => {
    const mine = ++round.current;
    for (const f of fields) {
      if (values[f.key]?.trim()) continue;
      setAsking(f.key);
      document.getElementById(`f-${f.key}`)?.scrollIntoView({ block: 'center', behavior: 'smooth' });
      for (let tries = 0; tries < 2; tries += 1) {
        await speak(name(f), lang);
        if (mine !== round.current) return;
        const text = await mic.listen({ question: name(f), number: ['phone', 'number'].includes(f.kind) });
        if (mine !== round.current) return;
        if (text === null) { setAsking(''); return; }
        if (text) { set(f.key, text); break; }
      }
    }
    setAsking('');
    speak(t('All questions are done. Check the answers, then download the form.', 'ప్రశ్నలు అయిపోయాయి. సమాధానాలు సరిచూసి ఫారం డౌన్‌లోడ్ చేయండి.'), lang);
  };

  const download = async (e) => {
    e.preventDefault();
    setBusy(true);
    try {
      const r = await fillForm(record ? { record_id: record, values } : { form_id: id, values, lang });
      setRecord(r.record || '');
      setRef(r.ref || '');
      const u = URL.createObjectURL(r.blob);
      setUrl(u);
      Object.assign(document.createElement('a'), { href: u, download: `${slug(title)}.pdf` }).click();
    } catch (err) { toast.push(err.message); } finally { setBusy(false); }
  };
  const blank = fields.filter((f) => !values[f.key]?.trim()).length;
  return (
    <>
      <PageHead title={title} lede={office && `${t('Submit at', 'ఎక్కడ ఇవ్వాలి')}: ${office}`} crumbs={[['/forms', t('Forms', 'ఫారాలు')]]} />
      <div className="wrap section article">
        <form onSubmit={download}>
          <div className="panel row">
            <button type="button" className="btn gold" onClick={asking ? stopAsking : askAll}><Icon name={asking ? 'xmark' : 'mic'} size={20} />{asking ? t('Stop asking', 'ఆపండి') : t('Answer everything by speaking', 'అన్నీ మాట్లాడి చెప్పండి')}</button>
            <p role="status">{asking ? (mic.state === 'listening' ? t('Listening', 'వింటున్నాను') : t('Asking', 'అడుగుతున్నాను')) : t('Cheppu reads each question and writes your answer.', 'చెప్పు ప్రతి ప్రశ్న చదివి మీ సమాధానం రాస్తుంది.')}</p>
          </div>
          {fields.map((f) => (
            <div key={f.key} className={asking === f.key ? 'is-asking' : undefined}>
              <VoiceField id={`f-${f.key}`} label={name(f)} hint={lang === 'en-IN' ? '' : f.label_en} placeholder={f.example} value={values[f.key] || ''} onChange={(v) => set(f.key, v)} lang={lang} t={t} number={f.kind === 'phone'} />
            </div>
          ))}
          <div className="row">
            <button className="btn" disabled={busy || blank === fields.length}><Icon name="download" size={20} />{busy ? t('Writing the form…', 'ఫారం రాస్తోంది…') : t('Download the filled form', 'నింపిన ఫారం డౌన్‌లోడ్')}</button>
            {blank > 0 && <p>{blank} {t('left blank. Fill them by hand at the office.', 'ఖాళీగా ఉన్నాయి. కార్యాలయంలో చేతితో నింపండి.')}</p>}
          </div>
          {ref && <p className="note" role="status">{t('Your reference', 'మీ రిఫరెన్స్')}: <b>{ref}</b>. <a href={`/track?ref=${ref}`}>{t('Track a request', 'అర్జీ స్థితి')}</a></p>}
          {url && <iframe className="pdf" src={url} title={t('Filled form', 'నింపిన ఫారం')} />}
        </form>
        <aside className="facts first">
          {service && <><h2>{t('Before you fill this', 'నింపే ముందు')}</h2><a className="btn ghost" href={`/services/${service}`}>{t('Check if you can apply', 'మీరు అర్హులో చూడండి')}</a></>}
          {!!documents.length && <><h3>{t('Attach these papers', 'ఈ పత్రాలు జతచేయండి')}</h3><ul>{documents.map((d) => <li key={d}>{d.replace(/\s*\(SAMPLE[^)]*\)/g, '')}</li>)}</ul></>}
        </aside>
      </div>
    </>
  );
}
