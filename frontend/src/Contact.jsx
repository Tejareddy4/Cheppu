import { useEffect, useRef, useState } from 'react';
import { getContact, requestCallback } from './api.js';
import { PageHead, useSite } from './Site.jsx';
import { VoiceField } from './voice.jsx';
import Icon from './components/Icon.jsx';

// One request for the header, the corner guide and the call section; a failure is retried by the next page that asks.
let contactRequest;
function useContact() {
  const [contact, setContact] = useState(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let active = true;
    contactRequest ||= getContact();
    contactRequest.then((value) => { if (active) setContact(value); }).catch(() => { contactRequest = null; if (active) setFailed(true); });
    return () => { active = false; };
  }, []);
  return { contact, failed };
}

/** The helpline as a tap-to-call link; nothing until the number is known. */
export function PhoneLink({ className }) {
  const { t } = useSite();
  const { contact } = useContact();
  if (!contact?.phone) return null;
  return <a className={className} href={`tel:${contact.phone}`}><Icon name="phone" size={22} /><span>{t('Call us', 'మాకు ఫోన్ చేయండి')}</span><strong lang="en">{phoneText(contact.phone)}</strong></a>;
}
const phoneText = (phone) => phone.replace(/^(\+91)(\d{5})(\d{5})$/, '$1 $2 $3');

export function CallHelp({ compact = false }) {
  const { t } = useSite();
  const { contact, failed } = useContact();
  return <section className={`wrap guide-prepare citizen-help phone-help${compact ? ' compact' : ''}`} aria-labelledby="phone-help-title">
    <img src="/images/citizens/phone-help.webp" width="1536" height="1024" loading="lazy" decoding="async" alt={t('Illustration of an older resident speaking by phone with a helpful support agent', 'సహాయకునితో ఫోన్‌లో మాట్లాడుతున్న వృద్ధ పౌరుడి చిత్రణ')} />
    <div>
      <span className="eyebrow">{t('A CONVERSATION CAN HELP', 'మాట్లాడితే సహాయం అందుతుంది')}</span>
      <h2 id="phone-help-title">{t('Let’s work through it together.', 'కలిసి పరిష్కారం వెతుకుదాం.')}</h2>
      <p>{t('Call Cheppu about a service, a form or a problem you need help with. Or leave a request for our support team to call you.', 'సేవ, ఫారం లేదా మీ సమస్య గురించి చెప్పుకు ఫోన్ చేయండి. లేదా మా సహాయక బృందం మీకు ఫోన్ చేయడానికి అభ్యర్థన ఇవ్వండి.')}</p>
      {contact?.phone && <>
        <a className="support-number" href={`tel:${contact.phone}`}><span>{t('Call us', 'మాకు ఫోన్ చేయండి')}</span><strong lang="en">{phoneText(contact.phone)}</strong></a>
        {contact.hours && <p>{contact.hours}</p>}
      </>}
      {failed && <p role="status">{t('The phone number could not be loaded. You can still request a call below.', 'ఫోన్ నంబరు రాలేదు. కింద కాల్ కోసం అభ్యర్థించవచ్చు.')}</p>}
      {!contact && !failed && <p role="status">{t('Loading contact details…', 'సంప్రదింపు వివరాలు వస్తున్నాయి…')}</p>}
      <p>{t('We listen to the issue, explain the next step and help you follow up. The relevant office makes decisions on applications.', 'మీ సమస్య విని, తదుపరి అడుగు వివరించి, పురోగతి తెలుసుకోవడంలో సహాయం చేస్తాం. దరఖాస్తులపై సంబంధిత కార్యాలయం నిర్ణయం తీసుకుంటుంది.')}</p>
      <a className="btn gold" href={compact ? '/contact#callback' : '#callback'}>{t('Request a call', 'కాల్ కోసం అభ్యర్థించండి')}</a>
    </div>
  </section>;
}

function CallbackForm() {
  const { lang, t } = useSite();
  const [name, setName] = useState(''), [mobile, setMobile] = useState(''), [issue, setIssue] = useState('');
  const [consent, setConsent] = useState(false), [busy, setBusy] = useState(false);
  const [error, setError] = useState(''), [reference, setReference] = useState('');
  const request = useRef(null), last = useRef(null), receipt = useRef(null);
  useEffect(() => () => { request.current?.abort(); request.current = null; }, []);
  useEffect(() => { if (reference) receipt.current?.focus(); }, [reference]);
  const send = async (event) => {
    event.preventDefault();
    if (request.current || !consent || issue.trim().length < 5) return;
    const body = { name: name.trim(), mobile: mobile.trim(), issue: issue.trim(), lang, consent };
    const key = JSON.stringify(body);
    if (last.current?.key !== key) last.current = { key, id: crypto.randomUUID() };
    const controller = new AbortController();
    request.current = controller;
    const timer = setTimeout(() => controller.abort(), 15000);
    setBusy(true); setError('');
    try {
      const result = await requestCallback({ ...body, request_id: last.current.id }, controller.signal);
      if (request.current !== controller) return;
      setReference(result.reference); setName(''); setMobile(''); setIssue(''); setConsent(false);
    } catch (failure) {
      if (request.current !== controller) return;
      setError(failure.status === 429 ? 'limit' : failure.status === 422 || failure.status === 400 ? 'invalid' : 'failed');
    } finally {
      clearTimeout(timer);
      if (request.current === controller) { request.current = null; setBusy(false); }
    }
  };
  return <section id="callback" className="wrap section narrow callback-section" aria-labelledby="callback-title">
    <h2 id="callback-title">{t('Ask our team to call you', 'మా బృందం మీకు ఫోన్ చేయాలని అడగండి')}</h2>
    <p>{t('Share your number and a short description. We will use the language selected at the top of this page. A callback time is not confirmed yet.', 'మీ నంబరు, సమస్య గురించి క్లుప్తంగా చెప్పండి. ఈ పేజీ పైన ఎంచుకున్న భాషను ఉపయోగిస్తాం. తిరిగి ఫోన్ చేసే సమయం ఇంకా నిర్ధారించలేదు.')}</p>
    {reference ? <div ref={receipt} tabIndex={-1} className="panel callback-receipt" role="status">
      <h3>{t('Your call request is received', 'మీ కాల్ అభ్యర్థన అందింది')}</h3>
      <p>{t('Our support team can now see your request and contact you. Keep this reference if you call us to follow up.', 'మా సహాయక బృందానికి మీ అభ్యర్థన అందుబాటులో ఉంది. వారు మిమ్మల్ని సంప్రదించవచ్చు. పురోగతి తెలుసుకోవడానికి ఫోన్ చేస్తే ఈ రిఫరెన్స్ ఉంచుకోండి.')}</p>
      <strong lang="en">{reference}</strong>
      <p><a href="/services">{t('Browse services', 'సేవలు చూడండి')}</a></p>
    </div> : <form className="panel" onSubmit={send}>
      <fieldset disabled={busy}>
        <VoiceField id="callback-name" label={t('Your name (optional)', 'మీ పేరు (ఐచ్ఛికం)')} value={name} onChange={setName} lang={lang} t={t} maxLength={80} autoComplete="name" />
        <VoiceField id="callback-mobile" number type="tel" label={t('Mobile number', 'మొబైల్ నంబర్')} hint={t('An Indian mobile number we can call', 'మేము ఫోన్ చేయగల భారతీయ మొబైల్ నంబరు')} value={mobile} onChange={setMobile} lang={lang} t={t} minLength={10} maxLength={30} autoComplete="tel" required />
        <VoiceField id="callback-issue" area rows={4} label={t('What do you need help with?', 'మీకు ఏ విషయంలో సహాయం కావాలి?')} hint={t('A short description is enough. Do not include Aadhaar, bank details or passwords.', 'క్లుప్తంగా చెబితే చాలు. ఆధార్, బ్యాంకు వివరాలు లేదా పాస్‌వర్డ్‌లు ఇవ్వకండి.')} value={issue} onChange={setIssue} lang={lang} t={t} minLength={5} maxLength={600} required />
        <label className="callback-consent"><input type="checkbox" checked={consent} onChange={(event) => setConsent(event.target.checked)} required />{t('I agree that the Cheppu support team may call this number about my request.', 'నా అభ్యర్థన గురించి చెప్పు సహాయక బృందం ఈ నంబరుకు ఫోన్ చేయడానికి అంగీకరిస్తున్నాను.')}</label>
        <p className="when">{t('These details are shared with our support team to handle your call request.', 'మీ కాల్ అభ్యర్థనను చూసేందుకు ఈ వివరాలు మా సహాయక బృందానికి అందుతాయి.')}</p>
        <button className="btn" disabled={busy || !consent || issue.trim().length < 5}>{busy ? t('Sending your request…', 'మీ అభ్యర్థన పంపుతున్నాం…') : t('Request a call', 'కాల్ కోసం అభ్యర్థించండి')}</button>
      </fieldset>
      {error && <p className="note" role="alert">{error === 'limit' ? t('You have requested several calls recently. Please wait before trying again, or call us directly.', 'ఇటీవల మీరు పలుమార్లు కాల్ అభ్యర్థించారు. కొంతసేపటి తర్వాత ప్రయత్నించండి లేదా నేరుగా ఫోన్ చేయండి.') : error === 'invalid' ? t('Check your mobile number and description, then try again.', 'మొబైల్ నంబరు, వివరణ సరిచూసి మళ్లీ ప్రయత్నించండి.') : t('We could not confirm your request. Your details are still here. Try again, or call us directly.', 'మీ అభ్యర్థన అందినట్లు నిర్ధారించలేకపోయాం. మీ వివరాలు ఇక్కడే ఉన్నాయి. మళ్లీ ప్రయత్నించండి లేదా నేరుగా ఫోన్ చేయండి.')}</p>}
    </form>}
  </section>;
}

export default function Contact() {
  const { t } = useSite();
  useEffect(() => {
    if (location.hash === '#callback') document.getElementById('callback')?.scrollIntoView();
  }, []);
  return <>
    <PageHead title={t('Call & support', 'ఫోన్ మరియు సహాయం')} lede={t('Talk through your question, or request a call from our team.', 'మీ ప్రశ్న గురించి మాట్లాడండి లేదా మా బృందం నుంచి కాల్ అభ్యర్థించండి.')} />
    <CallHelp />
    <CallbackForm />
  </>;
}
