import { useEffect, useRef, useState } from 'react';
import { skipVerification, verifyDocument } from '../api';
import { gray, isReady, NEEDED, SIZE } from '../steady.js';
import { translate } from '../siteLanguage';
import Icon from './Icon';

/* The identity verification sheet: eligibility result, a photo of the required ID document
   (live camera or a file from the device), the outcome — eligible or not — and "Skip the process".
   It opens from the conversation (action "verify") right after the summary is confirmed;
   completing it (or skipping) lets the letter be drafted as before. */

const VERDICT = { pass: 'ok', concern: 'warn', fail: 'bad' };

export default function VerifySheet({ verification, sessionId, lang, onProceed, onClose }) {
  const T = (en, teTxt) => translate(lang, en, teTxt);
  const docName = (key) => ({ aadhaar: T('Aadhaar card', 'ఆధార్ కార్డు'), voter: T('voter ID card', 'ఓటరు గుర్తింపు కార్డు'), pan: T('PAN card', 'పాన్ కార్డు'), any: T('photo ID', 'ఫోటో గుర్తింపు కార్డు'), other: T('Other ID', 'ఇతర గుర్తింపు పత్రం') }[key] || T('photo ID', 'ఫోటో గుర్తింపు కార్డు'));
  const [doc, setDoc] = useState(verification?.doc || null);   // last verification result
  const [busy, setBusy] = useState('');                         // '', 'checking', 'sending'
  const [err, setErr] = useState('');
  const [camera, setCamera] = useState(false);                  // live camera mode
  const [shot, setShot] = useState(null);                       // captured blob preview
  const [streamTick, setStreamTick] = useState(0);              // bumps when a stream lands (first open was blank)
  const videoRef = useRef(null);
  const streamRef = useRef(null);
  const fileRef = useRef(null);
  const stage = verification?.stage;
  const eligible = verification?.eligible;
  const minAge = verification?.min_age;
  const required = docName(verification?.required_doc);
  const notEligible = stage === 'done' && eligible === false && !doc;  // shown, process skipped

  useEffect(() => () => stopCamera(), []);

  const stopCamera = () => {
    streamRef.current?.getTracks?.().forEach((t) => t.stop());
    streamRef.current = null;
  };

  const startCamera = async () => {
    setErr('');
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'environment', width: 1280 }, audio: false });
      streamRef.current = stream;
      setCamera(true);
      setStreamTick((t) => t + 1); // the effect below attaches the stream once the <video> is mounted
    } catch {
      setErr('Camera unavailable. Use "Upload from device" instead.');
      fileRef.current?.click();
    }
  };

  // The first open was blank: the stream used to be attached in a rAF that ran BEFORE React
  // mounted the <video>. Attach here instead — this effect runs after the video is in the DOM,
  // and again whenever a new stream lands.
  useEffect(() => {
    if (camera && streamRef.current && videoRef.current) {
      videoRef.current.srcObject = streamRef.current;
      videoRef.current.play().catch(() => {});
    }
  }, [camera, streamTick]);

  // The photo is taken by itself once the card is held still and in focus. The Capture button stays for when it is not.
  useEffect(() => {
    if (!camera) return undefined;
    const canvas = Object.assign(document.createElement('canvas'), { width: SIZE.w, height: SIZE.h });
    const ctx = canvas.getContext('2d', { willReadFrequently: true });
    let last = null;
    let good = 0;
    const timer = setInterval(() => {
      const v = videoRef.current;
      if (!v?.videoWidth) return;
      ctx.drawImage(v, 0, 0, SIZE.w, SIZE.h);
      const now = gray(ctx.getImageData(0, 0, SIZE.w, SIZE.h).data);
      good = last && isReady(last, now) ? good + 1 : 0;
      last = now;
      if (good >= NEEDED) { clearInterval(timer); takePhoto(); }
    }, 250);
    return () => clearInterval(timer);
  }, [camera, streamTick]);

  // Live capture: freeze the preview into a canvas, then a JPEG blob. The citizen then confirms with
  // "Verify this photo" or retakes it.
  const takePhoto = () => {
    const v = videoRef.current;
    if (!v || !v.videoWidth) return;
    const canvas = document.createElement('canvas');
    canvas.width = v.videoWidth;
    canvas.height = v.videoHeight;
    canvas.getContext('2d').drawImage(v, 0, 0);
    stopCamera();
    setCamera(false);
    canvas.toBlob((blob) => setShot(blob), 'image/jpeg', 0.9);
  };

  const picked = (e) => {
    const f = e.target.files?.[0];
    if (f) setShot(f);
    e.target.value = '';
  };

  const send = async () => {
    if (!shot) return;
    setBusy('sending');
    setErr('');
    try {
      const out = await verifyDocument(sessionId, shot);
      setDoc(out.doc);
      setShot(null);
    } catch {
      setErr('Verification failed. Try again or continue.');
    } finally {
      setBusy('');
    }
  };

  const doLater = async () => {
    setBusy('checking');
    try { await skipVerification(sessionId); } catch { /* the gate still passes without it */ }
    setBusy('');
    onProceed();
  };

  const verdict = doc ? VERDICT[doc.verdict] || VERDICT.concern : null;

  return (
    <div className="verify-backdrop" onClick={onClose}>
      <div className="verify-sheet" role="dialog" aria-modal="true" aria-label={T('Verify your identity', 'గుర్తింపు ధృవీకరణ')} onClick={(e) => e.stopPropagation()}>
        <span className="grabber" aria-hidden="true" />
        <button className="sheet-close" onClick={onClose} aria-label={T('Close', 'మూసివేయి')}><Icon name="xmark" size={16} weight={2.8} /></button>
        <h2>{T('Verify your identity', 'మీ గుర్తింపు ధృవీకరించండి')}</h2>

        {/* 1. eligibility — the verdict the moment "who the problem is" was confirmed */}
        {(stage === 'asked' || notEligible) && !doc && (
          <div className={`verify-elig ${eligible === false ? 'bad' : 'ok'}`}>
            <b>{eligible === false ? T('Not eligible', 'అర్హత లేదు') : eligible === true ? T('Eligible to apply', 'దరఖాస్తుకు అర్హులు') : T('Eligibility unknown', 'అర్హత తెలియదు')}</b>
            {verification?.criteria && <p>{verification.criteria}</p>}
            {verification?.reason && <p>{verification.reason}</p>}
            {minAge && <small>{T('Needs {age}+ years of age', '{age}+ ఏళ్ల వయస్సు అవసరం').replace('{age}', minAge)}</small>}
            {notEligible && <p>{T('The document check is skipped. You can still complete the form — the office will confirm.', 'పత్ర తనిఖీ వదిలివేయబడింది. మీరు ఫారం పూర్తి చేయవచ్చు — కార్యాలయం ధృవీకరిస్తుంది.')}</p>}
            <small>{!notEligible && (eligible === false
              ? T('You may still continue — the office will confirm.', 'మీరు కొనసాగవచ్చు — కార్యాలయం ధృవీకరిస్తుంది.')
              : T('Required proof: {document}', 'అవసరమైన రుజువు: {document}').replace('{document}', required))}</small>
          </div>
        )}

        {/* not eligible: shown, skipped — only Continue */}
        {notEligible && (
          <div className="verify-row">
            <button type="button" className="verify-btn" onClick={onProceed} autoFocus>{T('Continue', 'కొనసాగించు')}</button>
          </div>
        )}

        {/* 2. photo: live camera, or a file from the device (only when eligible) */}
        {!doc && !notEligible && !shot && !camera && (
          <div className="verify-actions">
            <button type="button" className="verify-btn" onClick={startCamera}><span aria-hidden="true">📷</span>{T('Take a photo now', 'ఇప్పుడే ఫోటో తీయండి')}</button>
            <button type="button" className="verify-btn" onClick={() => fileRef.current?.click()}><span aria-hidden="true">📁</span>{T('Upload from device', 'ఫోన్ నుంచి అప్‌లోడ్')}</button>
            <input ref={fileRef} type="file" accept="image/*" capture="environment" hidden onChange={picked} aria-label={T('ID photo file', 'గుర్తింపు ఫోటో ఫైల్')} />
          </div>
        )}
        {camera && (
          <div className="verify-camera">
            <video ref={videoRef} autoPlay playsInline muted aria-label={T('Camera preview', 'కెమెరా')} />
            <div className="verify-row">
              <button type="button" className="verify-btn" onClick={takePhoto} autoFocus>{T('📷 Capture', '📷 ఫోటో తీయండి')}</button>
              <button type="button" className="verify-btn ghost" onClick={() => { stopCamera(); setCamera(false); }}>{T('Cancel', 'రద్దు')}</button>
            </div>
            <small className="verify-note">{T('Fill the frame with the card and hold still. The photo is taken by itself, or press Capture.', 'కార్డును ఫ్రేమ్ నిండా ఉంచి కదలకుండా పట్టుకోండి. ఫోటో దానంతట అదే తీస్తుంది, లేదా Capture నొక్కండి.')}</small>
          </div>
        )}
        {shot && !doc && (
          <div className="verify-shot">
            <img src={URL.createObjectURL(shot)} alt={T('Photo to verify', 'ధృవీకరించే ఫోటో')} />
            <div className="verify-row">
              <button type="button" className="verify-btn" onClick={send} disabled={busy === 'sending'}>{busy === 'sending' ? T('Checking…', 'తనిఖీ అవుతోంది…') : T('Verify this photo', 'ఈ ఫోటో ధృవీకరించు')}</button>
              <button type="button" className="verify-btn ghost" onClick={() => setShot(null)}>{T('Retake', 'మళ్ళీ తీయండి')}</button>
            </div>
          </div>
        )}

        {/* 3. the outcome — eligible (green) or not eligible (red); the age bar is checked from the
            DOCUMENT's date of birth, and the failed check is spelled out below the headline */}
        {doc && (
          <div className={`verify-result ${verdict}`}>
            <b>{doc.verdict === 'pass' ? T('Eligible', 'అర్హులు') : doc.verdict === 'fail' ? T('Not eligible', 'అర్హత లేదు') : T('Needs a look', 'తనిఖీ అవసరం')}</b>
            <small>{verdict === 'ok'
              ? T('Your document is verified — you appear eligible to apply.', 'మీ పత్రం ధృవీకరించబడింది — దరఖాస్తుకు అర్హులుగా అనిపిస్తుంది.')
              : verdict === 'bad'
                ? T('The check did not pass — you may not be eligible. The office will confirm.', 'తనిఖీ నిలవలేదు — మీరు అర్హులు కాకపోవచ్చు. కార్యాలయం ధృవీకరిస్తుంది.')
                : T('The check could not decide. The office will take a final look.', 'తనిఖీ నిర్ణయించలేకపోయింది. కార్యాలయం చివరి తీర్పు చెబుతుంది.')}</small>
            {doc.doc_type && doc.doc_type !== 'unknown' && <small>{T('Document: ', 'పత్రం: ') + docName(doc.doc_type)}</small>}
            {doc.name && <small>{T('Name on card: ', 'కార్డు మీద పేరు: ') + doc.name}{doc.name_match === true ? ' ✓' : doc.name_match === false ? ' ✗' : ''}</small>}
            {doc.age != null && <small>{T('Age from card: ', 'కార్డు ప్రకారం వయస్సు: ') + doc.age}{doc.age_ok === false ? ` — ${T('needs {age}+', '{age}+ అవసరం').replace('{age}', doc.min_age)}` : doc.age_match === true ? ' ✓' : ''}</small>}
            {doc.reason && <p>{doc.reason}</p>}
            <div className="verify-row">
              <button type="button" className="verify-btn" onClick={onProceed} autoFocus>{T('Continue to my letter', 'నా లేఖకు కొనసాగండి')}</button>
              <button type="button" className="verify-btn ghost" onClick={() => { setDoc(null); startCamera(); }}>{T('Try another photo', 'మరో ఫోటో')}</button>
            </div>
          </div>
        )}

        {err && <p className="verify-err" role="alert">{err.startsWith('Camera') ? T('Camera unavailable. Use "Upload from device" instead.', 'కెమెరా అందుబాటులో లేదు. పరికరం నుంచి ఫోటో అప్‌లోడ్ చేయండి.') : T('Verification failed. Try again or continue.', 'ధృవీకరణ విఫలమైంది. మళ్లీ ప్రయత్నించండి లేదా కొనసాగండి.')}</p>}
        {/* Skip the process: the check is skipped and the letter continues — offered before the photo
            AND on the outcome screen (a fail or an unreadable photo is not a dead end). */}
        {busy !== 'sending' && !notEligible && (
          <button type="button" className="verify-btn verify-skip" onClick={doLater} disabled={busy === 'checking'}>
            {busy === 'checking' ? T('Skipping…', 'వదిలేస్తున్నాను…') : T('Skip the process', 'ఈ ప్రక్రియను వదిలేయండి')}
          </button>
        )}
        <small className="verify-note">{T('The photo is checked and deleted. Only the result is saved.', 'ఫోటో తనిఖీ చేసి తొలగించబడుతుంది. ఫలితం మాత్రమే పొందబడుతుంది.')}</small>
      </div>
    </div>
  );
}
