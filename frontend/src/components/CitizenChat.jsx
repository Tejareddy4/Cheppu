import { useEffect, useRef, useState } from 'react';
import { askOffice, deleteChat } from '../api.js';
import { useSite } from '../Site.jsx';
import { PhoneLink } from '../Contact.jsx';
import { usePath } from '../router.js';
import { hush, MicButton, primeAudio, speak, SpeakButton } from '../voice.jsx';
import Icon from './Icon.jsx';
import AssistantActions from './AssistantActions.jsx';
import { openAssistantAction } from '../assistantActions.js';
import useLiveConversation from '../hooks/useLiveConversation.js';
import LiveConversationControls from './LiveConversationControls.jsx';
import { liveCopy } from '../liveCopy.js';

const SUGGESTIONS = [
  ['What documents do I need for a pension?', 'పెన్షన్ కోసం ఏ పత్రాలు కావాలి?'],
  ['How do I report a water problem?', 'నీటి సమస్యను ఎలా తెలియజేయాలి?'],
];
const TIP = 'cheppu_tip_closed'; // per visit: a shared device greets the next person again
const tipClosed = () => { try { return sessionStorage.getItem(TIP) === '1'; } catch { return false; } };

export default function CitizenChat() {
  const home = usePath() === '/';
  const [tip, setTip] = useState(() => !tipClosed());
  const { lang, t } = useSite();
  const [open, setOpen] = useState(false);
  const [messages, setMessages] = useState([]);
  const [question, setQuestion] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [aloud, setAloud] = useState(false);
  const [slow, setSlow] = useState(false);
  const [micState, setMicState] = useState('idle');
  const [micKey, setMicKey] = useState(0);
  const [startLive, setStartLive] = useState(false);
  const [firstQuestion, setFirstQuestion] = useState(''); // from the corner guide, asked once the dialog is open
  const dialog = useRef(null), input = useRef(null), end = useRef(null), request = useRef(null);
  const conversation = useRef(crypto.randomUUID()), inputMode = useRef('text');
  const closeTip = () => { setTip(false); try { sessionStorage.setItem(TIP, '1'); } catch { /* private mode */ } };
  const cancelAnswer = () => { request.current?.abort(); request.current = null; setBusy(false); };
  const live = useLiveConversation({ open, lang, slow, onError: setError, cancelAnswer, answer: (text) => ask(text, true) });
  const stop = () => { live.stop(); cancelAnswer(); hush(); };
  const clear = () => { stop(); conversation.current = crypto.randomUUID(); inputMode.current = 'text'; setMessages([]); setError(''); setQuestion(''); setMicKey((key) => key + 1); setMicState('idle'); };
  const remove = async () => {
    stop();
    setBusy(true);
    try { await deleteChat(conversation.current); clear(); }
    catch { setError(t('Could not delete the saved chat. Try again.', 'సేవ్ చేసిన సంభాషణను తొలగించలేకపోయాము. మళ్లీ ప్రయత్నించండి.')); }
    finally { setBusy(false); }
  };
  useEffect(() => { clear(); }, [lang]);
  useEffect(() => () => { request.current?.abort(); hush(); }, []);
  useEffect(() => {
    if (open) { closeTip(); dialog.current.showModal(); input.current?.focus(); }
    else { dialog.current.close(); stop(); }
  }, [open]);
  useEffect(() => { end.current?.scrollIntoView({ block: 'nearest' }); }, [messages, busy, error]);
  useEffect(() => { if (open && startLive) { setStartLive(false); live.start(); } }, [open, startLive]);

  useEffect(() => { if (open && firstQuestion) { setFirstQuestion(''); ask(firstQuestion); } }, [open, firstQuestion]);

  const ask = async (value, liveTurn = false) => {
    const text = value.trim();
    if (request.current || micState !== 'idle' || (!liveTurn && live.active) || text.length < 2) return;
    hush(); primeAudio();
    const controller = new AbortController();
    request.current = controller;
    setQuestion(text); setError(''); setBusy(true);
    const timer = setTimeout(() => controller.abort(), 35000);
    try {
      const result = await askOffice(text, lang, controller.signal, messages.slice(-4), conversation.current, liveTurn ? 'voice' : inputMode.current);
      if (controller.signal.aborted) return;
      setMessages((old) => [...old.slice(-18), { question: text, answer: result.answer, actions: result.actions || [] }]);
      setQuestion('');
      inputMode.current = 'text';
      const destination = result.actions?.find((a) => a.id === result.navigation);
      if (destination && openAssistantAction(destination, 'citizen', () => setOpen(false))) return;
      if (aloud && !liveTurn) void speak(result.answer, lang, slow ? 0.8 : 1);
      return { answer: result.answer, lang: result.lang || lang };
    } catch (e) {
      if (request.current === controller) setError(t('We could not get an answer. Your question is still here. Try again, or browse Services.', 'సమాధానం రాలేదు. మీ ప్రశ్న ఇక్కడే ఉంది. మళ్లీ ప్రయత్నించండి లేదా సేవలు చూడండి.'));
    } finally {
      clearTimeout(timer);
      if (request.current === controller) { request.current = null; setBusy(false); }
    }
  };
  return <>
    <div className="chat-launch-group">
    {home && tip && <aside className="chat-tip" aria-labelledby="chat-tip-title">
      <button type="button" className="chat-tip-close" onClick={closeTip} aria-label={t('Close', 'మూసివేయి')}><Icon name="xmark" size={18} /></button>
      <h2 id="chat-tip-title">{t('New here? Start by asking Cheppu.', 'కొత్తగా వచ్చారా? చెప్పును అడగడంతో ప్రారంభించండి.')}</h2>
      <p>{t('Tap a question to see how it works, or use the buttons below.', 'ఎలా పనిచేస్తుందో చూడటానికి ఒక ప్రశ్న నొక్కండి, లేదా కింది బటన్లు వాడండి.')}</p>
      {SUGGESTIONS.map(([en, te]) => <button type="button" className="chat-tip-option" key={en} onClick={() => { primeAudio(); setFirstQuestion(t(en, te)); setOpen(true); }}><Icon name="chat" size={18} />{t(en, te)}</button>)}
      <PhoneLink className="chat-tip-option" />
    </aside>}
    <button className="btn live-launch" type="button" onClick={() => { primeAudio(); setOpen(true); setStartLive(true); }} aria-haspopup="dialog"><Icon name="mic" size={22} />{liveCopy(lang).start}</button>
    <button className="chat-launch btn" type="button" onClick={() => setOpen(true)} aria-haspopup="dialog">
      <Icon name="chat" size={22} />{t('Ask Cheppu', 'చెప్పును అడగండి')}
    </button>
    </div>
    <dialog ref={dialog} className="citizen-chat" aria-labelledby="chat-title" onCancel={() => setOpen(false)} onClose={() => setOpen(false)}>
      {open && <>
        <header className="chat-head"><div><span className="eyebrow">{t('YOUR CITIZEN ASSISTANT', 'మీ సహాయకుడు')}</span><h2 id="chat-title">{t('Ask Cheppu', 'చెప్పును అడగండి')}</h2></div><button className="btn ghost" type="button" onClick={() => setOpen(false)} aria-label={t('Close chat', 'మూసివేయి')}><Icon name="xmark" size={20} /></button></header>
        <div className="chat-options">
          <small>{t('Text conversations are saved for staff review and testing, with identity numbers removed. Audio is not saved.', 'గుర్తింపు సంఖ్యలను తొలగించి, సమీక్ష మరియు పరీక్షల కోసం సంభాషణలను సేవ్ చేస్తాము. ఆడియో సేవ్ చేయము.')}</small>
          <button type="button" className="btn ghost" onClick={remove} disabled={busy}>{t('Delete saved chat', 'సేవ్ చేసిన సంభాషణను తొలగించు')}</button>
          <label><input type="checkbox" checked={aloud} disabled={live.active} onChange={(e) => { setAloud(e.target.checked); hush(); }} />{t('Read replies aloud', 'సమాధానాలు వినండి')}</label>
          <label><input type="checkbox" checked={slow} onChange={(e) => { setSlow(e.target.checked); if (!live.active) hush(); }} />{t('Slower speech', 'నెమ్మదిగా మాట్లాడండి')}</label>
        </div>
        <div className="chat-log" role="log" aria-label={t('Conversation', 'సంభాషణ')} aria-live="polite" aria-relevant="additions" tabIndex={0}>
          <div className="chat-welcome"><p>{t('Hello! Ask about services, documents or your village office. Type a question, or tap the microphone.', 'నమస్కారం! సేవలు, పత్రాలు లేదా మీ గ్రామ కార్యాలయం గురించి అడగండి. టైప్ చేయండి లేదా మైక్ నొక్కండి.')}</p><small>{t('AI assistant and generated voice. Check important details with the office. Do not share identity numbers here.', 'ఇది AI సహాయకుడు, కృత్రిమ స్వరం. ముఖ్య వివరాలు కార్యాలయంలో నిర్ధారించుకోండి. గుర్తింపు సంఖ్యలను ఇక్కడ ఇవ్వకండి.')}</small></div>
          {!messages.length && <div className="chat-suggestions">{SUGGESTIONS.map(([en, te]) => <button className="btn ghost" type="button" key={en} disabled={busy || live.active || micState !== 'idle'} onClick={() => ask(t(en, te))}>{t(en, te)}</button>)}</div>}
          {messages.map((m, i) => <div className="chat-exchange" key={i}><p className="chat-question"><strong>{t('You', 'మీరు')}</strong>{m.question}</p><div className="chat-answer"><strong>Cheppu</strong><p>{m.answer}</p><AssistantActions actions={m.actions} onOpen={() => setOpen(false)} /><SpeakButton text={m.answer} lang={lang} rate={slow ? 0.8 : 1} disabled={live.active} label={t('Listen / stop', 'వినండి / ఆపండి')} /></div></div>)}
          {busy && <p className="chat-progress" role="status">{t('Checking the office information…', 'కార్యాలయ సమాచారం చూస్తున్నాం…')}</p>}
          {error && <p className="note" role="alert">{error} <a href="/services" onClick={() => setOpen(false)}>{t('Services', 'సేవలు')}</a></p>}
          <span ref={end} />
        </div>
        <form className="chat-compose" data-live={live.active} onSubmit={(e) => { e.preventDefault(); ask(question); }}>
          <label htmlFor="citizen-question">{t('Your question', 'మీ ప్రశ్న')}</label>
          <LiveConversationControls live={live} disabled={busy || micState !== 'idle'} />
          <textarea ref={input} id="citizen-question" rows={2} maxLength={600} value={question} disabled={busy || live.active} onChange={(e) => { inputMode.current = 'text'; setQuestion(e.target.value); }} placeholder={t('What would you like help with?', 'మీకు ఏ సహాయం కావాలి?')} />
          <div className="row"><MicButton key={micKey} lang={lang} disabled={busy || live.active} onStateChange={setMicState} onError={setError} label={t('Speak your question', 'మీ ప్రశ్న చెప్పండి')} onText={(text) => { inputMode.current = 'voice'; setQuestion(text); setError(''); }} /><span role="status">{micState === 'listening' ? t('Listening… tap the mic to finish', 'వింటున్నాం… ముగించడానికి మైక్ నొక్కండి') : micState === 'thinking' ? t('Writing your words…', 'మీ మాటలు రాస్తున్నాం…') : t('Speak, check, then send', 'చెప్పండి, చూసి పంపండి')}</span><button className="btn gold" disabled={busy || live.active || micState !== 'idle' || question.trim().length < 2}>{t('Send', 'పంపండి')}</button>{busy && <button type="button" className="more" onClick={stop}>{t('Cancel', 'రద్దు')}</button>}</div>
        </form>
        <div className="chat-foot"><a href="/kiosk">{t('Start a guided application', 'దరఖాస్తు ప్రారంభించండి')}</a><button type="button" className="more" onClick={clear}>{t('Clear chat', 'చాట్ తొలగించండి')}</button></div>
      </>}
    </dialog>
  </>;
}
