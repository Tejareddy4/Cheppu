import { useEffect, useRef, useState } from 'react';
import { probeDocument, skipVerification, verifyDocument } from '../api';
import Icon from './Icon';

/* The identity verification sheet: eligibility result, a photo of the required ID document
   (live camera or a file from the device), the verification verdict, and "I'll do it later".
   It opens from the conversation (action "verify") right after the summary is confirmed;
   completing it (or skipping) lets the letter be drafted as before. */

const DOC_NAMES = { aadhaar: 'Aadhaar card', voter: 'voter ID card', pan: 'PAN card', any: 'photo ID' };
const VERDICT = { pass: { cls: 'ok', label: 'Verified' }, concern: { cls: 'warn', label: 'Needs a look' }, fail: { cls: 'bad', label: 'Not verified' } };

export default function VerifySheet({ verification, sessionId, lang, onProceed, onClose }) {
  const [doc, setDoc] = useState(verification?.doc || null);   // last verification result
  const [busy, setBusy] = useState('');                         // '', 'checking', 'sending'
  const [err, setErr] = useState('');
  const [camera, setCamera] = useState(false);                  // live camera mode
  const [shot, setShot] = useState(null);                       // captured blob preview
  const [autoMsg, setAutoMsg] = useState('');                   // the auto-detect status line
  const videoRef = useRef(null);
  const streamRef = useRef(null);
  const fileRef = useRef(null);
  const stage = verification?.stage;
  const eligible = verification?.eligible;
  const minAge = verification?.min_age;
  const required = DOC_NAMES[verification?.required_doc] || DOC_NAMES.any;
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
      requestAnimationFrame(() => { if (videoRef.current) videoRef.current.srcObject = stream; });
    } catch {
      setErr('Camera unavailable. Use "Upload from device" instead.');
      fileRef.current?.click();
    }
  };

  // Live capture: freeze the preview into a canvas, then a JPEG blob.
  const takePhoto = (auto = false) => {
    const v = videoRef.current;
    if (!v || !v.videoWidth) return;
    const canvas = document.createElement('canvas');
    canvas.width = v.videoWidth;
    canvas.height = v.videoHeight;
    canvas.getContext('2d').drawImage(v, 0, 0);
    stopCamera();
    setCamera(false);
    setAutoMsg('');
    canvas.toBlob((blob) => {
      setShot(blob);
      if (auto) send(blob); // auto: the photo is verified the moment it is taken
    }, 'image/jpeg', 0.9);
  };

  // Auto-detect: the camera watches for a card — bright enough, detailed enough (printed text
  // and borders make the gradients), and not moving much (hand tremor is allowed; big motion
  // like moving the card in is not). 4 good frames out of ~6 ask the AI one cheap question —
  // "is this a document, not a human face?" — and only a confirmed document is captured and
  // verified automatically. The button stays as the manual fallback.
  useEffect(() => {
    if (!camera) return undefined;
    const W = 128, H = 96;
    const c = document.createElement('canvas');
    c.width = W; c.height = H;
    const ctx = c.getContext('2d', { willReadFrequently: true });
    let prev = null, timer = null, done = false, probing = false;
    const hist = [];
    const probeFrame = () => { // a small frame straight from the live video
      const v = videoRef.current;
      if (!v || !v.videoWidth) return Promise.resolve(true);
      const pc = document.createElement('canvas');
      pc.width = 320; pc.height = Math.round(320 * (v.videoHeight / v.videoWidth));
      pc.getContext('2d').drawImage(v, 0, 0, pc.width, pc.height);
      return new Promise((resolve) => pc.toBlob(async (blob) => {
        if (!blob) return resolve(true);
        try { resolve((await probeDocument(sessionId, blob)).is_document); }
        catch { resolve(true); /* the probe must never block a capture */ }
      }, 'image/jpeg', 0.6));
    };
    const tick = () => {
      if (!camera || done) return;
      const v = videoRef.current;
      if (v?.videoWidth) {
        ctx.drawImage(v, 0, 0, W, H);
        const px = ctx.getImageData(0, 0, W, H).data;
        const gray = new Uint8Array(W * H);
        let sum = 0;
        for (let i = 0; i < W * H; i++) { const g = (px[i * 4] + px[i * 4 + 1] + px[i * 4 + 2]) / 3; gray[i] = g; sum += g; }
        let diff = 0;
        if (prev) for (let i = 0; i < W * H; i++) diff += Math.abs(gray[i] - prev[i]);
        let edges = 0; // gradients = printed text, photo, borders
        for (let y = 1; y < H - 1; y++) for (let x = 1; x < W - 1; x++) {
          const i = y * W + x;
          edges += Math.abs(gray[i] - gray[i + 1]) + Math.abs(gray[i] - gray[i + W]);
        }
        prev = gray;
        const bright = sum / (W * H), still = diff / (W * H), detail = edges / (W * H);
        const good = bright > 40 && bright < 240 && still < 18 && detail > 5;
        hist.push(good);
        if (hist.length > 6) hist.shift();
        const goods = hist.filter(Boolean).length;
        if (goods >= 4 && !probing) { // held well for about a second: is it a document?
          probing = true;
          setAutoMsg(te ? 'పత్రం అని ధృవీకరిస్తున్నాను…' : 'Checking it is a document…');
          probeFrame().then((isDoc) => {
            probing = false;
            if (done || !camera) return;
            if (isDoc) {
              done = true;
              setAutoMsg(te ? 'పట్టుకున్నాను… ఫోటో తీస్తున్నాను' : 'Got it… taking the photo');
              takePhoto(true);
            } else {
              hist.length = 0; // a face/person is not a document: keep watching
              setAutoMsg(te ? 'ఇది పత్రం కాదు — మీ ID కార్డును చూపించండి' : 'Not a document — show your ID card');
            }
          });
        } else if (!probing) {
          if (goods >= 2) setAutoMsg(te ? 'కార్డు పట్టుబడింది, పట్టుకుని ఉండండి…' : 'Card detected — hold still…');
          else if (bright <= 40) setAutoMsg(te ? 'వెలుతురు లేదు — కార్డును వెలుగులో పెట్టండి' : 'Too dark — move into the light');
          else setAutoMsg(te ? 'మీ ID కార్డును కెమెరా దగ్గరగా పట్టుకోండి' : 'Hold your ID card close to the camera');
        }
      }
      timer = setTimeout(tick, 250);
    };
    tick();
    return () => { clearTimeout(timer); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [camera]);

  const picked = (e) => {
    const f = e.target.files?.[0];
    if (f) setShot(f);
    e.target.value = '';
  };

  const send = async (blobArg) => {
    const b = blobArg || shot;
    if (!b) return;
    setBusy('sending');
    setErr('');
    try {
      const out = await verifyDocument(sessionId, b);
      setDoc(out.doc);
      setShot(null);
    } catch (e) {
      setErr(e.message || 'Verification failed. Try again or continue.');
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
  const te = lang === 'te-IN';
  const T = (en, teTxt) => (te ? teTxt : en);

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
            {minAge && <small>{T(`Needs ${minAge}+ years of age`, `${minAge}+ ఏళ్ల వయస్సు అవసరం`)}</small>}
            {notEligible && <p>{T('The document check is skipped. You can still complete the form — the office will confirm.', 'పత్ర తనిఖీ వదిలివేయబడింది. మీరు ఫారం పూర్తి చేయవచ్చు — కార్యాలయం ధృవీకరిస్తుంది.')}</p>}
            <small>{!notEligible && (eligible === false
              ? T('You may still continue — the office will confirm.', 'మీరు కొనసాగవచ్చు — కార్యాలయం ధృవీకరిస్తుంది.')
              : T(`Required proof: ${required}`, `అవసరమైన రుజువు: ${required}`))}</small>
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
            {autoMsg && <p className="verify-auto" role="status" aria-live="polite">{autoMsg}</p>}
            <div className="verify-row">
              <button type="button" className="verify-btn" onClick={() => takePhoto(false)} autoFocus>{T('📷 Capture now', '📷 ఇప్పుడే ఫోటో తీయండి')}</button>
              <button type="button" className="verify-btn ghost" onClick={() => { stopCamera(); setCamera(false); setAutoMsg(''); }}>{T('Cancel', 'రద్దు')}</button>
            </div>
            <small className="verify-note">{T('The card is detected and captured automatically — hold it steady and fill the frame.', 'కార్డు దానంతట అదే గుర్తించి ఫోటో తీస్తుంది — పట్టుకుని, ఫ్రేమ్ నిండా ఉంచండి.')}</small>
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

        {/* 3. verdict — the age bar is checked from the DOCUMENT's date of birth */}
        {doc && (
          <div className={`verify-result ${verdict.cls}`}>
            <b>{verdict.label}</b>
            {doc.doc_type && doc.doc_type !== 'unknown' && <small>{T('Document: ', 'పత్రం: ') + (DOC_NAMES[doc.doc_type] || doc.doc_type)}</small>}
            {doc.name && <small>{T('Name on card: ', 'కార్డు మీద పేరు: ') + doc.name}{doc.name_match === true ? ' ✓' : doc.name_match === false ? ' ✗' : ''}</small>}
            {doc.age != null && <small>{T('Age from card: ', 'కార్డు ప్రకారం వయస్సు: ') + doc.age}{doc.age_ok === false ? ` — ${T(`needs ${doc.min_age}+`, `${doc.min_age}+ అవసరం`)}` : doc.age_match === true ? ' ✓' : ''}</small>}
            {doc.reason && <p>{doc.reason}</p>}
            <div className="verify-row">
              <button type="button" className="verify-btn" onClick={onProceed} autoFocus>{T('Continue to my letter', 'నా లేఖకు కొనసాగండి')}</button>
              <button type="button" className="verify-btn ghost" onClick={() => { setDoc(null); startCamera(); }}>{T('Try another photo', 'మరో ఫోటో')}</button>
            </div>
          </div>
        )}

        {err && <p className="verify-err" role="alert">{err}</p>}
        {busy !== 'sending' && !doc && !notEligible && (
          <button type="button" className="verify-later" onClick={doLater} disabled={busy === 'checking'}>
            {te ? 'తర్వాత చేస్తా — ఇప్పుడు లేఖ కావాలి' : "I'll do it later — continue now"}
          </button>
        )}
        <small className="verify-note">{T('The photo is checked and deleted. Only the result is saved.', 'ఫోటో తనిఖీ చేసి తొలగించబడుతుంది. ఫలితం మాత్రమే పొందబడుతుంది.')}</small>
      </div>
    </div>
  );
}
