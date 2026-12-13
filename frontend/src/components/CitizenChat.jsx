import { useEffect, useRef, useState } from 'react';
import { askOffice, deleteChat } from '../api.js';
import { useSite } from '../Site.jsx';
import { hush, MicButton, primeAudio, speak, SpeakButton } from '../voice.jsx';
import Icon from './Icon.jsx';
import AssistantActions from './AssistantActions.jsx';
import { openAssistantAction } from '../assistantActions.js';

export default function CitizenChat() {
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
  const dialog = useRef(null), input = useRef(null), end = useRef(null), request = useRef(null);
  const conversation = useRef(crypto.randomUUID()), inputMode = useRef('text');
  const stop = () => { request.current?.abort(); request.current = null; setBusy(false); hush(); };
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
    if (open) { dialog.current.showModal(); input.current?.focus(); }
    else { dialog.current.close(); stop(); }
  }, [open]);
  useEffect(() => { end.current?.scrollIntoView({ block: 'nearest' }); }, [messages, busy, error]);

  const ask = async (value) => {
    const text = value.trim();
    if (request.current || micState !== 'idle' || text.length < 2) return;
    hush(); primeAudio();
    const controller = new AbortController();
    request.current = controller;
    setQuestion(text); setError(''); setBusy(true);
    const timer = setTimeout(() => controller.abort(), 35000);
    try {
      const result = await askOffice(text, lang, controller.signal, messages.slice(-4), conversation.current, inputMode.current);
      if (controller.signal.aborted) return;
      setMessages((old) => [...old.slice(-18), { question: text, answer: result.answer, actions: result.actions || [] }]);
      setQuestion('');
      inputMode.current = 'text';
      const destination = result.actions?.find((a) => a.id === result.navigation);
      if (destination && openAssistantAction(destination, 'citizen', () => setOpen(false))) return;
      if (aloud) void speak(result.answer, lang, slow ? 0.8 : 1);
    } catch (e) {
      if (request.current === controller) setError(t('We could not get an answer. Your question is still here. Try again, or browse Services.', 'సమాధానం రాలేదు. మీ ప్రశ్న ఇక్కడే ఉంది. మళ్లీ ప్రయత్నించండి లేదా సేవలు చూడండి.'));
    } finally {
      clearTimeout(timer);
      if (request.current === controller) { request.current = null; setBusy(false); }
    }
  };
  return <>
    <button className="chat-launch btn" type="button" onClick={() => setOpen(true)} aria-haspopup="dialog">
      <Icon name="mic" size={22} />{t('Chat or speak', 'అడగండి లేదా మాట్లాడండి')}
    </button>
    <dialog ref={dialog} className="citizen-chat" aria-labelledby="chat-title" onCancel={() => setOpen(false)} onClose={() => setOpen(false)}>
      {open && <>
        <header className="chat-head"><div><span className="eyebrow">{t('YOUR CITIZEN ASSISTANT', 'మీ సహాయకుడు')}</span><h2 id="chat-title">{t('Ask Cheppu', 'చెప్పును అడగండి')}</h2></div><button className="btn ghost" type="button" onClick={() => setOpen(false)} aria-label={t('Close chat', 'మూసివేయి')}><Icon name="xmark" size={20} /></button></header>
        <div className="chat-options">
          <small>{t('Text conversations are saved for staff review and testing, with identity numbers removed. Audio is not saved.', 'గుర్తింపు సంఖ్యలను తొలగించి, సమీక్ష మరియు పరీక్షల కోసం సంభాషణలను సేవ్ చేస్తాము. ఆడియో సేవ్ చేయము.')}</small>
          <button type="button" className="btn ghost" onClick={remove} disabled={busy}>{t('Delete saved chat', 'సేవ్ చేసిన సంభాషణను తొలగించు')}</button>
          <label><input type="checkbox" checked={aloud} onChange={(e) => { setAloud(e.target.checked); hush(); }} />{t('Read replies aloud', 'సమాధానాలు వినండి')}</label>
          <label><input type="checkbox" checked={slow} onChange={(e) => { setSlow(e.target.checked); hush(); }} />{t('Slower speech', 'నెమ్మదిగా మాట్లాడండి')}</label>
        </div>
        <div className="chat-log" role="log" aria-label={t('Conversation', 'సంభాషణ')} aria-live="polite" aria-relevant="additions" tabIndex={0}>
          <div className="chat-welcome"><p>{t('Hello! Ask about services, documents or your village office. Type a question, or tap the microphone.', 'నమస్కారం! సేవలు, పత్రాలు లేదా మీ గ్రామ కార్యాలయం గురించి అడగండి. టైప్ చేయండి లేదా మైక్ నొక్కండి.')}</p><small>{t('AI assistant and generated voice. Check important details with the office. Do not share identity numbers here.', 'ఇది AI సహాయకుడు, కృత్రిమ స్వరం. ముఖ్య వివరాలు కార్యాలయంలో నిర్ధారించుకోండి. గుర్తింపు సంఖ్యలను ఇక్కడ ఇవ్వకండి.')}</small></div>
          {!messages.length && <div className="chat-suggestions">{[
            ['What documents do I need for a pension?', 'పెన్షన్ కోసం ఏ పత్రాలు కావాలి?'],
            ['How do I report a water problem?', 'నీటి సమస్యను ఎలా తెలియజేయాలి?'],
          ].map(([en, te]) => <button className="btn ghost" type="button" key={en} disabled={busy || micState !== 'idle'} onClick={() => ask(t(en, te))}>{t(en, te)}</button>)}</div>}
          {messages.map((m, i) => <div className="chat-exchange" key={i}><p className="chat-question"><strong>{t('You', 'మీరు')}</strong>{m.question}</p><div className="chat-answer"><strong>Cheppu</strong><p>{m.answer}</p><AssistantActions actions={m.actions} onOpen={() => setOpen(false)} /><SpeakButton text={m.answer} lang={lang} rate={slow ? 0.8 : 1} label={t('Listen / stop', 'వినండి / ఆపండి')} /></div></div>)}
          {busy && <p className="chat-progress" role="status">{t('Checking the office information…', 'కార్యాలయ సమాచారం చూస్తున్నాం…')}</p>}
          {error && <p className="note" role="alert">{error} <a href="/services" onClick={() => setOpen(false)}>{t('Services', 'సేవలు')}</a></p>}
          <span ref={end} />
        </div>
        <form className="chat-compose" onSubmit={(e) => { e.preventDefault(); ask(question); }}>
          <label htmlFor="citizen-question">{t('Your question', 'మీ ప్రశ్న')}</label>
          <textarea ref={input} id="citizen-question" rows={2} maxLength={600} value={question} disabled={busy} onChange={(e) => { inputMode.current = 'text'; setQuestion(e.target.value); }} placeholder={t('What would you like help with?', 'మీకు ఏ సహాయం కావాలి?')} />
          <div className="row"><MicButton key={micKey} lang={lang} disabled={busy} onStateChange={setMicState} onError={setError} label={t('Speak your question', 'మీ ప్రశ్న చెప్పండి')} onText={(text) => { inputMode.current = 'voice'; setQuestion(text); setError(''); }} /><span role="status">{micState === 'listening' ? t('Listening… tap the mic to finish', 'వింటున్నాం… ముగించడానికి మైక్ నొక్కండి') : micState === 'thinking' ? t('Writing your words…', 'మీ మాటలు రాస్తున్నాం…') : t('Speak, check, then send', 'చెప్పండి, చూసి పంపండి')}</span><button className="btn gold" disabled={busy || micState !== 'idle' || question.trim().length < 2}>{t('Send', 'పంపండి')}</button>{busy && <button type="button" className="more" onClick={stop}>{t('Cancel', 'రద్దు')}</button>}</div>
        </form>
        <div className="chat-foot"><a href="/kiosk">{t('Start a guided application', 'దరఖాస్తు ప్రారంభించండి')}</a><button type="button" className="more" onClick={clear}>{t('Clear chat', 'చాట్ తొలగించండి')}</button></div>
      </>}
    </dialog>
  </>;
}
