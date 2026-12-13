import { useEffect, useRef, useState } from 'react';
import { api, json } from '../Admin.jsx';
import { LANGS, bcp } from '../languages.js';
import { supportedLanguage, translate } from '../siteLanguage.js';
import { MicButton, SpeakButton, hush, primeAudio, speak } from '../voice.jsx';
import { assistantCopy } from '../assistantCopy.js';
import { openAssistantAction } from '../assistantActions.js';
import AssistantActions from './AssistantActions.jsx';
import Icon from './Icon.jsx';
import useLiveConversation from '../hooks/useLiveConversation.js';
import LiveConversationControls from './LiveConversationControls.jsx';
import '../office-assistant.css';

const initialLanguage = () => {
  try { const code = localStorage.getItem('dictate_lang') || localStorage.getItem('site_lang'); return supportedLanguage(code) ? code : 'en-IN'; }
  catch { return 'en-IN'; }
};

/** Staff-only client for the admin agent. History stays in this signed-in component, not shared localStorage. */
export default function AdminChat({ open, onClose }) {
  const [messages, setMessages] = useState([]), [question, setQuestion] = useState('');
  const [lang, setLang] = useState(initialLanguage), [busy, setBusy] = useState(false);
  const [aloud, setAloud] = useState(false), [slow, setSlow] = useState(false);
  const [error, setError] = useState(''), [micState, setMicState] = useState('idle'), [micKey, setMicKey] = useState(0);
  const dialog = useRef(null), input = useRef(null), end = useRef(null), request = useRef(null);
  const preferences = useRef({ aloud, slow, lang });
  preferences.current = { aloud, slow, lang };
  const t = (en, te) => translate(lang, en, te);
  const copy = assistantCopy(lang);
  const cancelAnswer = () => { request.current?.abort(); request.current = null; setBusy(false); };
  const live = useLiveConversation({ open, lang, slow, onError: setError, cancelAnswer, answer: (text) => send(text, true) });
  const stop = () => { live.stop(); cancelAnswer(); hush(); };
  const close = () => { stop(); onClose(); };
  const clear = () => {
    stop(); setMessages([]); setQuestion(''); setError(''); setMicKey((n) => n + 1); setMicState('idle');
    try { localStorage.removeItem('adm-chat'); } catch { /* legacy history may be unavailable */ }
  };
  useEffect(() => {
    if (open) { dialog.current.showModal(); input.current?.focus(); }
    else { dialog.current.close(); stop(); }
  }, [open]);
  useEffect(() => () => { request.current?.abort(); hush(); }, []);
  useEffect(() => { end.current?.scrollIntoView({ block: 'nearest' }); }, [messages, busy, error]);
  const changeLanguage = (code) => {
    if (!supportedLanguage(code)) return;
    stop(); setLang(code); setError(''); setMicKey((n) => n + 1); setMicState('idle');
    try { localStorage.setItem('dictate_lang', code); } catch { /* private mode */ }
  };
  const send = async (value = question, liveTurn = false) => {
    const text = value.trim();
    if (request.current || micState !== 'idle' || (!liveTurn && live.active) || text.length < 2) return;
    hush(); primeAudio();
    const controller = new AbortController();
    request.current = controller;
    setQuestion(text); setBusy(true); setError('');
    const timer = setTimeout(() => controller.abort(), 35000);
    try {
      const result = await api('/assistant/chat', { ...json('POST', {
        question: text, lang, history: messages.slice(-4).map(({ question, answer }) => ({ question, answer: answer.slice(0, 4000) })),
        page: location.pathname + location.search + location.hash,
      }), signal: controller.signal });
      if (controller.signal.aborted || request.current !== controller) return;
      const reply = { question: text, answer: String(result.answer), lang: result.lang || lang, actions: result.actions || [] };
      setMessages((old) => [...old.slice(-19), reply]); setQuestion('');
      const destination = reply.actions.find((a) => a.id === result.navigation);
      if (destination && openAssistantAction(destination, 'admin', close)) return;
      if (preferences.current.aloud && !liveTurn) void speak(reply.answer, reply.lang, preferences.current.slow ? 0.8 : 1);
      return reply;
    } catch {
      if (request.current === controller) setError(t('We could not get an answer. Your question is still here. Try again, or browse Services.', 'సమాధానం రాలేదు. మీ ప్రశ్న ఇక్కడే ఉంది. మళ్లీ ప్రయత్నించండి, లేదా సేవలు చూడండి.'));
    } finally {
      clearTimeout(timer);
      if (request.current === controller) { request.current = null; setBusy(false); }
    }
  };
  const quick = [
    { id: 'page:submissions', href: '/admin/submissions', label: copy.requests, kind: 'navigate' },
    { id: 'page:services', href: '/admin/services', label: copy.eligibility, kind: 'navigate' },
    { id: 'page:quality', href: '/admin/quality', label: copy.quality, kind: 'navigate' },
  ];
  return <dialog ref={dialog} className="office-assistant" aria-labelledby="office-assistant-title" lang={bcp(lang)} onCancel={close} onClose={onClose}>
    {open && <>
      <header className="office-assistant-head"><div><small>Cheppu</small><h2 id="office-assistant-title">{copy.title}</h2><p>{copy.subtitle}</p></div>
        <button type="button" onClick={close} aria-label={t('Close chat', 'మూసివేయి')}><Icon name="xmark" size={24} /></button></header>
      <div className="office-assistant-settings">
        <label>{t('Language', 'భాష')}<select value={lang} onChange={(e) => changeLanguage(e.target.value)}>{LANGS.map((l) => <option key={l.code} value={l.code}>{l.name}</option>)}</select></label>
        <label><input type="checkbox" checked={aloud} disabled={live.active} onChange={(e) => { setAloud(e.target.checked); hush(); }} />{t('Read replies aloud', 'సమాధానాలు వినండి')}</label>
        <label><input type="checkbox" checked={slow} onChange={(e) => { setSlow(e.target.checked); if (!live.active) hush(); }} />{t('Slower speech', 'నెమ్మదిగా మాట్లాడండి')}</label>
      </div>
      <div className="office-assistant-log" role="log" aria-label={t('Conversation', 'సంభాషణ')} aria-live="polite" aria-relevant="additions" tabIndex={0}>
        <div className="office-assistant-welcome"><p>{t('What would you like help with?', 'మీకు ఏ సహాయం కావాలి?')}</p><AssistantActions actions={quick} audience="admin" onOpen={close} /></div>
        {messages.map((m, index) => <div className="office-exchange" key={index}>
          <p className="office-question">{m.question}</p>
          <div className="office-answer" lang={bcp(m.lang)}><strong>Cheppu</strong><p>{m.answer}</p>
            <AssistantActions actions={m.actions} audience="admin" onOpen={close} />
            <SpeakButton text={m.answer} lang={m.lang} rate={slow ? 0.8 : 1} disabled={live.active} label={t('Listen / stop', 'వినండి / ఆపండి')} /></div>
        </div>)}
        {busy && <p role="status">{t('Checking the office information…', 'కార్యాలయ సమాచారం చూస్తున్నాం…')}</p>}
        {error && <p className="office-assistant-error" role="alert">{error}</p>}
        <span ref={end} />
      </div>
      <form className="office-assistant-compose" data-live={live.active} onSubmit={(e) => { e.preventDefault(); send(); }}>
        <LiveConversationControls live={live} disabled={busy || micState !== 'idle'} />
        <label htmlFor="office-question">{t('Your question', 'మీ ప్రశ్న')}</label>
        <textarea ref={input} id="office-question" rows={2} maxLength={600} value={question} disabled={busy || live.active} onChange={(e) => setQuestion(e.target.value)}
          placeholder={t('What would you like help with?', 'మీకు ఏ సహాయం కావాలి?')} onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); send(); } }} />
        <div className="office-assistant-controls">
          <MicButton key={micKey} lang={lang} disabled={busy || live.active} onStateChange={setMicState} onError={setError}
            label={t('Speak your question', 'మీ ప్రశ్న చెప్పండి')} onText={(text) => { setQuestion(text); setError(''); }} />
          <button type="submit" className="adm-primary" disabled={busy || live.active || micState !== 'idle' || question.trim().length < 2}><Icon name="share" size={18} />{t('Send', 'పంపండి')}</button>
          {busy ? <button type="button" onClick={stop}>{t('Cancel', 'రద్దు')}</button> : <button type="button" onClick={clear}>{t('Clear chat', 'చాట్ తొలగించండి')}</button>}
        </div>
        <small role="status">{micState === 'listening' ? t('Listening… tap the mic to finish', 'వింటున్నాం… ముగించడానికి మైక్ నొక్కండి') : micState === 'thinking' ? t('Writing your words…', 'మీ మాటలు రాస్తున్నాం…') : t('Speak, check, then send', 'చెప్పండి, చూసి పంపండి')}</small>
      </form>
    </>}
  </dialog>;
}
