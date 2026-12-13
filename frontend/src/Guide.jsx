import { PageHead, useSite } from './Site.jsx';

export function Journey() {
  const { t } = useSite();
  return <ol className="journey">{[
    ['/services', 'Choose a service', 'సేవను ఎంచుకోండి', 'Find the right service and check its requirements.', 'సరైన సేవను ఎంచుకుని అవసరాలు చూడండి.'],
    ['/kiosk', 'Tell us what you need', 'మీ అవసరం చెప్పండి', 'Speak in your language or type. Answer one question at a time.', 'మీ భాషలో మాట్లాడండి లేదా టైప్ చేయండి. ఒక్కో ప్రశ్నకు సమాధానం ఇవ్వండి.'],
    ['/forms', 'Review your document', 'మీ పత్రాన్ని చూడండి', 'Check names and details before downloading or submitting.', 'డౌన్‌లోడ్ లేదా సమర్పణకు ముందు పేర్లు, వివరాలు సరిచూడండి.'],
    ['/track', 'Keep your reference', 'రిఫరెన్స్ ఉంచుకోండి', 'Save your receipt. Track a request after it is submitted.', 'రసీదు దాచుకోండి. సమర్పించిన తర్వాత అర్జీ స్థితి చూడండి.'],
  ].map(([href, en, te, detail, detailTe], i) => <li key={href}><span className="journey-number" aria-hidden="true">0{i + 1}</span><h3><a href={href}>{t(en, te)}</a></h3><p>{t(detail, detailTe)}</p></li>)}</ol>;
}

export default function Guide() {
  const { t } = useSite();
  return <>
    <PageHead title={t('A little help, at every step', 'ప్రతి అడుగులో సహాయం')} lede={t('From your first question to a document you can take to the office. Go at your own pace.', 'మీ మొదటి ప్రశ్న నుంచి కార్యాలయానికి తీసుకెళ్లే పత్రం వరకు. మీ వేగంతో ముందుకు వెళ్లండి.')} />
    <section className="section wrap"><Journey /></section>
    <section className="wrap guide-prepare"><img src="/images/meetings/prepare.webp" alt={t('Illustration of two residents checking documents together', 'కలిసి పత్రాలు చూస్తున్న ఇద్దరు పౌరుల చిత్రణ')} width="1672" height="941" loading="lazy" /><div><span className="eyebrow">{t('BEFORE YOU BEGIN', 'ప్రారంభించే ముందు')}</span><h2>{t('Keep the details. We’ll help with the words.', 'వివరాలు సిద్ధం చేసుకోండి. రాయడంలో మేము సహాయపడతాం.')}</h2><p>{t('Check the document list on your service page. Keep your name, village and a short description of your request ready. Provide personal details only in the application when asked.', 'సేవ పేజీలో పత్రాల జాబితా చూడండి. పేరు, గ్రామం, మీ అవసరం వివరాలు సిద్ధం చేసుకోండి. వ్యక్తిగత వివరాలు దరఖాస్తులో అడిగినప్పుడు మాత్రమే ఇవ్వండి.')}</p><a className="btn" href="/services">{t('Find my service', 'నా సేవను వెతకండి')}</a></div></section>
    <section className="section wrap guide-faq"><h2>{t('Good to know', 'తెలుసుకోవాల్సినవి')}</h2>{[
      ['Can I type instead of speaking?', 'మాట్లాడకుండా టైప్ చేయవచ్చా?', 'Yes. Use the chat box or the typing option in your application. You can read every answer on screen.', 'అవును. చాట్ బాక్స్ లేదా దరఖాస్తులో టైప్ చేసే ఎంపిక వాడండి. ప్రతి సమాధానం తెరపై చదవవచ్చు.'],
      ['What if I cannot hear the voice?', 'స్వరం వినిపించకపోతే?', 'Use Listen to replay a reply, check your device volume, or keep reading. In chat, choose Slower speech if that helps.', 'వినండి నొక్కి మళ్లీ వినండి, పరికరం వాల్యూమ్ చూడండి లేదా చదవండి. చాట్‌లో నెమ్మదిగా మాట్లాడండి ఎంపిక వాడవచ్చు.'],
      ['Is my downloaded letter already submitted?', 'డౌన్‌లోడ్ చేసిన లేఖ సమర్పించినట్లేనా?', 'No. Downloading prepares your document. Follow the submission instructions and keep the receipt or reference. The office decides on your request.', 'కాదు. డౌన్‌లోడ్ చేస్తే పత్రం సిద్ధమవుతుంది. సమర్పణ సూచనలు పాటించి రసీదు లేదా రిఫరెన్స్ దాచుకోండి. నిర్ణయం కార్యాలయం తీసుకుంటుంది.'],
      ['What if the assistant cannot answer?', 'సహాయకుడు సమాధానం ఇవ్వలేకపోతే?', 'Browse the service information or contact the office listed there. Confirm fees, deadlines and eligibility with the office before you travel.', 'సేవ వివరాలు చూడండి లేదా అక్కడ తెలిపిన కార్యాలయాన్ని సంప్రదించండి. వెళ్లే ముందు ఫీజులు, గడువులు, అర్హతను నిర్ధారించుకోండి.'],
    ].map(([en, te, answer, answerTe]) => <details key={en}><summary>{t(en, te)}</summary><p>{t(answer, answerTe)}</p></details>)}</section>
  </>;
}
