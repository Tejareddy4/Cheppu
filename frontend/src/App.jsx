import { useEffect, useRef, useState } from 'react';
import { useVoiceSession } from './hooks/useVoiceSession';
import { letterUrl, warm } from './api';
import { LANGS, STATUS, NEW_LABEL, guideFor } from './languages';
import Avatar from './components/Avatar';
import LiveOfficer from './components/LiveOfficer';
import { ensureOfficer } from './avatar/liveOfficer';
import DoneActions from './components/DoneActions';
import DebugPanel from './components/DebugPanel';
import Icon from './components/Icon';
import VerifySheet from './components/VerifySheet';
import './styles.css';

const debug = new URLSearchParams(window.location.search).get('debug') === '1';
const FIELD_ICONS = { applicant_name: '👤', beneficiary_name: '👵', village: '🏘️', mandal: '📍', district: '📍', since_when: '📅', survey_number: '🔢', description: '💬', location_detail: '🛣️' };
const TYPE_ICONS = { pension_new: '👵', pension_stopped: '💰', income_certificate: '📄', job_card: '⛏️', grievance: '📢', water_or_streetlight_complaint: '🚰💡', land_record_correction: '🌾📜' };
const TYPE_NAMES = ['pension', 'water', 'streetlight', 'land', 'record'];
const yesWords = /^(yes|అవును|हाँ|होय|ஆம்|ಹೌದು|അതെ|હા|হ্যাঁ|ହଁ|ਹਾਂ)$/iu;
const noWords = /^(no|కాదు|नहीं|नाही|இல்லை|ಇಲ್ಲ|ഇല്ല|ના|না|ନାହିଁ|ਨਹੀਂ)$/iu;
const YES_NO = [yesWords, noWords];
const stepNumber = (step) => ({ DESCRIBE: 1, CONFIRM_TYPE: 1, ELIGIBILITY: 1, NOT_ELIGIBLE: 1, NOTIFY: 1, COLLECT: 2, CONFIRM_VALUE: 2, SUMMARY: 2, LETTER_LANG: 3, DRAFT: 3, REVIEW: 3, DONE: 4 }[step] || 1);
const iconForType = (value) => {
  const found = Object.keys(TYPE_ICONS).find((key) => TYPE_NAMES.some((word) => key.includes(word) && String(value).toLowerCase().includes(word)));
  return TYPE_ICONS[found] || '📄';
};

function Orb({ status, level = 0, onClick, disabled, label }) {
  return <button type="button" className={`orb orb-${status}`} style={{ '--lvl': level }} onClick={(e) => { e.stopPropagation(); onClick(); }} disabled={disabled} aria-label={label}>
    {status === 'listening' ? <span className="wave" aria-hidden="true">{[10,22,12,28,15,22,11,18,14].map((h, i) => <i key={i} style={{ '--bar': `${h}px`, '--delay': `${i * 45}ms` }} />)}</span> : status === 'thinking' || status === 'connecting' ? <span className="dots" aria-hidden="true"><i/><i/><i/></span> : <Icon name={status === 'speaking' ? 'speaker' : 'mic'} size={46} weight={2.1} />}
  </button>;
}

export default function App() {
  const s = useVoiceSession();
  const { data, sessionId, status } = s;
  const [level, setLevel] = useState(0);
  const [deleteArmed, setDeleteArmed] = useState(false);
  const [audioPrimed, setAudioPrimed] = useState(false);
  const [languagePickerOpen, setLanguagePickerOpen] = useState(false);
  const [typing, setTyping] = useState(false);
  const [typedAnswer, setTypedAnswer] = useState('');
  const [verifyOpen, setVerifyOpen] = useState(false);
  const levelRef = useRef(0);
  const languageTriggerRef = useRef(null);
  const languagePickerRef = useRef(null);
  const phase = status === 'paused' ? 'paused' : status === 'connecting' ? 'thinking' : status;
  const step = data?.step || 'START';
  const done = step === 'DONE';
  const currentChoices = data?.choices || [];
  const fields = (data?.fields || []).filter((f) => f.value);
  const url = data?.letter_ready ? data.letter_url || (sessionId ? letterUrl(sessionId) : null) : null;

  useEffect(() => {
    if (status !== 'listening' && status !== 'speaking') { levelRef.current *= 0.75; setLevel(levelRef.current); return undefined; }
    let raf;
    const tick = () => { const target = status === 'speaking' ? (s.speech.current?.level || 0) : (s.level?.current || 0); levelRef.current += (target - levelRef.current) * (target > levelRef.current ? 0.6 : 0.08); setLevel(levelRef.current); raf = requestAnimationFrame(tick); };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [status, s.level]);

  useEffect(() => { warm(); }, []);

  // The verification sheet opens the moment the gate fires (right after the name is confirmed):
  // the camera and upload options show up directly. The small chip stays only as a way back
  // after closing it, and at the summary the sheet reopens while the check is still pending.
  useEffect(() => {
    if (data?.action === 'verify' || (step === 'SUMMARY' && data?.verification?.stage === 'asked')) setVerifyOpen(true);
  }, [data?.action, data?.verification?.stage, step]);
  // Closing the sheet after a decision (document checked, or 'later'): mid-conversation the
  // agent re-asks the question that was pending when the gate fired; at the summary the
  // confirm proceeds to the letter as before.
  const proceedFromSheet = () => {
    setVerifyOpen(false);
    if (step === 'SUMMARY') choose('yes');
    else s.askPending();
  };

  // While the sheet is open, the conversation holds: no mic, no background question audio.
  useEffect(() => { if (verifyOpen) s.hold(); }, [verifyOpen]);

  useEffect(() => {
    const requestLock = () => { if (document.visibilityState === 'visible') navigator.wakeLock?.request?.('screen').catch(() => {}); };
    document.addEventListener('visibilitychange', requestLock);
    return () => document.removeEventListener('visibilitychange', requestLock);
  }, []);

  useEffect(() => {
    if (!languagePickerOpen) return undefined;
    languagePickerRef.current?.querySelector('[aria-pressed="true"]')?.focus();
    const closeOnEscape = (event) => { if (event.key === 'Escape') setLanguagePickerOpen(false); };
    window.addEventListener('keydown', closeOnEscape);
    return () => {
      window.removeEventListener('keydown', closeOnEscape);
      languageTriggerRef.current?.focus();
    };
  }, [languagePickerOpen]);

  function onFirstPointer() {
    if (audioPrimed) return;
    setAudioPrimed(true);
    const Ctx = window.AudioContext || window.webkitAudioContext;
    if (Ctx) { try { const context = new Ctx(); context.resume?.().catch(() => {}); } catch {} }
    navigator.wakeLock?.request?.('screen').catch(() => {});
  }
  const officerTap = () => { ensureOfficer(); };
  const action = () => { onFirstPointer(); officerTap(); s.onMic(); };
  const choose = (value) => { onFirstPointer(); s.choose(value); };
  const answers = currentChoices.filter((c) => c.value !== 'unsure'); // "Not sure" is a third, plain button next to yes and no
  const isYesNo = ['CONFIRM_TYPE', 'CONFIRM_VALUE', 'ELIGIBILITY', 'NOT_ELIGIBLE', 'NOTIFY'].includes(step) && answers.length === 2 && YES_NO.every((rx, i) => rx.test(answers[i].label.trim()));
  const tone = (c, i) => isYesNo && c.value !== 'unsure' ? (i ? 'no' : 'yes') : '';
  // Said before the question (an answer, "could not hear that"): on the screen too, unless the caption already is the whole reply.
  const captionIsReply = !data?.display_prompt && !['SUMMARY', 'REVIEW'].includes(step);
  const notice = s.heard || captionIsReply ? '' : data?.notice || '';
  let typeIcon = '📄';
  if (data?.request_type) typeIcon = TYPE_ICONS[data.request_type] || iconForType(data.request_type);
  const confirmedField = data?.fields?.find((f) => f.value && !f.confirmed) || data?.fields?.filter((f) => f.value).at(-1);
  const fieldIcon = confirmedField?.key;
  const labels = STATUS[s.lang] || STATUS['en-IN'];
  const guide = guideFor(s.lang);
  const micLabel = guide[status] || guide.idle;
  const micAction = status === 'listening' ? guide.stop : status === 'speaking' ? guide.skip : status === 'paused' ? guide.continue : status === 'thinking' ? guide.thinking : guide.tap;
  const submitTyped = (e) => { e.preventDefault(); const answer = typedAnswer.trim(); if (!answer) return; setTypedAnswer(''); setTyping(false); s.sendText(answer); };
  const newConversation = () => { setTyping(false); setTypedAnswer(''); setLanguagePickerOpen(false); setDeleteArmed(false); s.startFresh(); };

  return <main className="app" data-phase={phase}>
    <section className={`stage${!sessionId ? ' stage-start' : ''}${done ? ' stage-done' : ''}`}>
      {sessionId && <header className="topbar">
        <button type="button" className="new-conversation" onClick={newConversation} aria-label={NEW_LABEL[s.lang] || 'New'}><Icon name="plus" size={18} weight={2.6} /><span>{NEW_LABEL[s.lang] || 'New'}</span></button>
        <div className="step-dots" role="img" aria-label={`Step ${stepNumber(step)} of 4`}>{[1,2,3,4].map((n) => <i key={n} className={n < stepNumber(step) ? 'active' : n === stepNumber(step) ? 'active current' : ''} />)}</div>
        <button ref={languageTriggerRef} type="button" className="icon-btn globe" onClick={(e) => { e.stopPropagation(); setLanguagePickerOpen((open) => !open); }} aria-label="Change language" aria-expanded={languagePickerOpen}><Icon name="globe" size={22} /></button>
      </header>}
      {sessionId && languagePickerOpen && <div className="sheet-backdrop" onClick={() => setLanguagePickerOpen(false)}>
        <div ref={languagePickerRef} className="sheet language-switcher" role="dialog" aria-modal="true" aria-label="Choose language" onClick={(e) => e.stopPropagation()}>
          <span className="grabber" aria-hidden="true" />
          <div className="sheet-head"><h2>{guide.choose}</h2><button type="button" className="sheet-close" onClick={(e) => { e.stopPropagation(); setLanguagePickerOpen(false); }} aria-label="Close language menu"><Icon name="xmark" size={16} weight={2.8} /></button></div>
          <div className="lang-grid lang-grid-switch">
            {LANGS.map((l) => <button key={l.code} className="lang-btn" type="button" lang={l.code.slice(0,2)} aria-pressed={s.lang === l.code} onClick={(e) => { e.stopPropagation(); s.switchLang(l.code); setLanguagePickerOpen(false); }}>{l.name}{s.lang === l.code && <Icon name="check" size={18} weight={2.8} className="lang-check" />}</button>)}
          </div>
        </div>
      </div>}
      {!sessionId ? <>
        <a className="home-link" href="/"><Icon name="chevron" size={18} weight={2.6} />హోమ్ <span lang="en">Home</span></a>
        <div className="brand"><span lang="te">చెప్పు</span><small lang="en">Cheppu</small></div>
        <Avatar status="idle" gesture={s.gesture} speech={s.speech} />
        <div className="start-guide"><h1>{guide.choose}<span lang="en">Choose your language</span></h1><p>{guide.start}</p></div>
        <div className="lang-grid" role="group" aria-label="Choose language">
          {LANGS.map((l) => <button key={l.code} className="lang-btn" type="button" lang={l.code.slice(0,2)} onClick={(e) => { e.stopPropagation(); onFirstPointer(); officerTap(); s.startSession(l.code); }} aria-label={l.en}>{l.name}</button>)}
        </div>
      </> : <>
        {done ? <>
          <LiveOfficer status={status} gesture={s.gesture} speech={s.speech} happy />
          <p className="caption" aria-live="polite" lang={s.lang}>{labels.letterReady}</p>
          {url ? <a className="letter-preview" href={url} target="_blank" rel="noopener noreferrer" aria-label="Open letter PDF"><span className="doc-tile" aria-hidden="true"><Icon name="doc" size={30} weight={1.8} /></span><span className="letter-meta"><strong>{data?.request_title || labels.letterReady}</strong><small>PDF</small></span><Icon name="chevron" size={20} className="chev" /></a> : <div className="document-icon" aria-hidden="true"><Icon name="doc" size={56} weight={1.5} /></div>}
          <DoneActions url={url} sessionId={sessionId} lang={s.lang} />
          <div className="done-tools">
            <button className="corner replay" onClick={(e) => { e.stopPropagation(); if (data?.reply) { window.speechSynthesis?.cancel(); const utterance = new SpeechSynthesisUtterance(data.reply); utterance.lang = s.lang; window.speechSynthesis?.speak(utterance); } }} aria-label="Replay last reply"><Icon name="speaker" /></button>
            <button className="corner restart" onClick={newConversation} aria-label={labels.startOver}><Icon name="restart" /></button>
            <button className={`corner delete ${deleteArmed ? 'armed' : ''}`} onClick={(e) => { e.stopPropagation(); if (deleteArmed) { s.deleteData(); setDeleteArmed(false); } else { setDeleteArmed(true); setTimeout(() => setDeleteArmed(false), 4000); } }} aria-label={labels.deleteData}><Icon name="trash" />{deleteArmed && <span>{labels.deleteData}</span>}</button>
          </div>
          {(data?.checklist?.length || data?.office) ? <details className="take"><summary><Icon name="bag" size={20} /><span>{labels.whatToTake}</span><Icon name="chevron" size={16} className="chev" /></summary>{data.office && <p>{data.office}</p>}{data.checklist?.map((item, i) => <p key={i}>{item.replace(/\(SAMPLE\s*-\s*verify before use\)/gi, '')}</p>)}</details> : null}
        </> : <>
          <LiveOfficer status={status} gesture={s.gesture} speech={s.speech} />
          {step === 'DRAFT' ? (
            <p className="caption caption-drafting" aria-live="polite" lang={s.lang}>
              <span className="pen" aria-hidden="true">✍️</span>
              {guide.drafting || 'Writing your letter, one moment…'}
            </p>
          ) : (
            <>{notice && <p className="notice" role="status" lang={s.lang}>{notice}</p>}
            <p className={`caption${step === 'CONFIRM_VALUE' ? ' caption-confirm-value' : ''}`} aria-live="polite" lang={s.lang}>{s.heard ? '' : step === 'REVIEW' ? labels.letterReady : step === 'SUMMARY' ? '' : data?.display_prompt || data?.reply || ''}</p></>
          )}
          {s.micError && <div className="mic-error" role="alert">{guide.micError}</div>}
          {step === 'COLLECT' && <div className="collect-icon" aria-hidden="true">{FIELD_ICONS[data?.current_field || data?.fields?.find((f) => !f.value)?.key] || '📝'}</div>}
          {step === 'CONFIRM_VALUE' ? <div className="confirm-value"><span>{FIELD_ICONS[fieldIcon] || '📝'}</span><strong>{data?.confirming || confirmedField?.value}</strong><div>{currentChoices.map((c, i) => <button key={c.value} disabled={status === 'thinking'} className={`answer ${i ? 'no' : 'yes'}`} onClick={(e) => { e.stopPropagation(); choose(c.value); }} aria-label={isYesNo ? (i ? 'No' : 'Yes') : c.label}><span aria-hidden="true">{isYesNo ? <Icon name={i ? 'xmark' : 'check'} size={40} weight={3} /> : c.label}</span>{isYesNo && <small>{c.label}</small>}</button>)}</div></div> : step === 'SUMMARY' ? <div className="summary-grid">{fields.map((f) => <button key={f.key} className="summary-chip" disabled={status === 'thinking'} onClick={(e) => { e.stopPropagation(); choose(`change:${f.key}`); }} aria-label={`Change ${f.label}`}><span>{FIELD_ICONS[f.key] || '📝'}</span><b>{f.value}</b></button>)}{currentChoices.filter((c) => !String(c.value).startsWith('change:')).slice(0, 1).map((c) => <button key={c.value} className="summary-ok" disabled={status === 'thinking'} onClick={(e) => { e.stopPropagation(); choose(c.value); }} aria-label="Confirm and make my letter"><Icon name="check" size={40} weight={3} /></button>)}</div> : currentChoices.length > 0 ? <div className="choices">{currentChoices.map((c, i) => <button key={`${c.value}-${i}`} disabled={status === 'thinking'} className={`choice-card ${isYesNo ? tone(c, i) : step === 'REVIEW' ? (i ? 'review-change' : 'review-fine') : ''}`} onClick={(e) => { e.stopPropagation(); choose(c.value); }} aria-label={tone(c, i) ? (i ? 'No' : 'Yes') : c.label}><span>{tone(c, i) ? <Icon name={i ? 'xmark' : 'check'} size={42} weight={3} /> : c.value === 'unsure' ? '?' : step === 'REVIEW' ? <Icon name={i ? 'pencil' : 'check'} size={40} weight={i ? 2.2 : 3} /> : step === 'ELIGIBILITY' ? '•' : iconForType(c.value)}</span><small>{isYesNo ? c.label : step === 'REVIEW' ? (i ? labels.reviewChange : labels.reviewFine) : c.label}</small></button>)}</div> : null}
          <div className="voice-controls">
            <p className="status-guide" role="status" aria-live="polite">{micLabel}</p>
            <Orb status={status} level={level} onClick={action} disabled={status === 'thinking' || status === 'connecting'} label={micAction} />
            <p className="action-hint">{micAction}</p>
            <button type="button" className="type-toggle" onClick={() => { if (!typing) s.pauseForTyping(); setTyping((open) => !open); }} aria-expanded={typing}><Icon name="keyboard" size={20} /><span>{guide.type}</span></button>
          </div>
          {typing && <form className="type-panel sheet" onSubmit={submitTyped}>
            <span className="grabber" aria-hidden="true" />
            <button type="button" className="sheet-close type-panel-close" onClick={() => setTyping(false)} aria-label="Close typed answer"><Icon name="xmark" size={16} weight={2.8} /></button>
            <label htmlFor="typed-answer">{guide.type}</label>
            <textarea id="typed-answer" value={typedAnswer} onChange={(e) => setTypedAnswer(e.target.value)} placeholder={guide.placeholder} rows="3" autoFocus />
            <button type="submit" disabled={!typedAnswer.trim() || status === 'thinking'}>{guide.send}</button>
          </form>}
          {s.banner && <button className="retry" onClick={(e) => { e.stopPropagation(); s.retry(); }}><Icon name="restart" size={18} />Retry</button>}
        </>}
      </>}
    </section>
    {/* Mid-conversation: a small, non-blocking button while the photo check is pending.
        At the summary the sheet opens by itself; the chip disappears once verification is done. */}
    {!verifyOpen && !done && data?.verification?.stage === 'asked' && step !== 'SUMMARY' && (
      <button type="button" className="verify-chip" onClick={() => setVerifyOpen(true)}>
        <span aria-hidden="true">🪪</span>{s.lang === 'te-IN' ? 'ధృవీకరణ' : 'Verify ID'}
      </button>
    )}
    {verifyOpen && (
      <VerifySheet
        verification={data?.verification}
        sessionId={sessionId}
        lang={s.lang}
        onProceed={proceedFromSheet}
        onClose={() => setVerifyOpen(false)}
      />
    )}
    {debug && <DebugPanel data={data} sessionId={sessionId} onSend={(t) => s.sendText(t, 'text')} onSilence={s.silence} onNew={newConversation} />}
  </main>;
}
