import { useState, useRef, useEffect } from 'react';
import * as api from '../api';
import { useRecorder, playEarcon } from './useRecorder';
import { DEFAULT_LANG, bcp, iso2, STATUS } from '../languages';
import { useLiveVoice } from './useLiveVoice';
import { printPdf } from '../components/DoneActions';
import * as officer from '../avatar/liveOfficer';

const KEY = 'cheppu_session_id';
const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
const SR_NO_SPEECH_MS = 8000;
const CONFIRM_STEPS = ['CONFIRM_VALUE', 'CONFIRM_TYPE'];
const LIVE_LANGS = ['te-IN', 'hi-IN', 'ta-IN', 'kn-IN', 'ml-IN', 'en-IN'];
const LIVE_RETRY = {
  'en-IN': 'I could not complete that. Please try again, or type your answer.',
  'te-IN': 'అది పూర్తి చేయలేకపోయాను. దయచేసి మళ్లీ ప్రయత్నించండి లేదా మీ సమాధానం టైప్ చేయండి.',
  'hi-IN': 'यह पूरा नहीं हो पाया। कृपया फिर कोशिश करें या अपना जवाब लिखें।',
  'ta-IN': 'அதை முடிக்க முடியவில்லை. மீண்டும் முயற்சிக்கவும் அல்லது பதிலை எழுதவும்.',
  'kn-IN': 'ಅದನ್ನು ಪೂರ್ಣಗೊಳಿಸಲು ಆಗಲಿಲ್ಲ. ಮತ್ತೆ ಪ್ರಯತ್ನಿಸಿ ಅಥವಾ ಉತ್ತರವನ್ನು ಬರೆಯಿರಿ.',
  'ml-IN': 'അത് പൂർത്തിയാക്കാനായില്ല. വീണ്ടും ശ്രമിക്കുക അല്ലെങ്കിൽ ഉത്തരം എഴുതുക.',
};

// Avatar gesture for a new reply: laugh when the letter is ready, shake when not heard / user said no
// (same confirm step asked again), nod when a confirmation moved the flow forward.
function pickGesture(prev, resp) {
  if (!prev || prev === resp || prev.session_id !== resp.session_id || resp.deleted) return null;
  if (resp.step === 'DONE' && prev.step !== 'DONE') return 'laugh';
  if (resp.error) return 'shake';
  if (CONFIRM_STEPS.includes(prev.step)) return resp.step === prev.step ? 'shake' : 'nod';
  return null;
}

const store = {
  get: () => { try { return localStorage.getItem(KEY); } catch { return null; } },
  set: (v) => { try { localStorage.setItem(KEY, v); } catch { /* private mode */ } },
  clear: () => { try { localStorage.removeItem(KEY); } catch { /* private mode */ } },
};

// Browser speech recognition (mock mode). Resolves { text } | { silence: true }.
function listenSR(srRef, lang) {
  return new Promise((resolve, reject) => {
    const r = new SR();
    srRef.current = r;
    r.lang = bcp(lang);
    r.interimResults = false;
    r.maxAlternatives = 1;
    let text = '';
    let err = null;
    const timer = setTimeout(() => r.stop(), SR_NO_SPEECH_MS);
    r.onspeechstart = () => clearTimeout(timer);
    r.onresult = (e) => { text = e.results[0][0].transcript; };
    r.onerror = (e) => {
      if (e.error === 'not-allowed' || e.error === 'service-not-allowed') {
        err = new Error(e.error);
        err.name = 'NotAllowedError';
      }
    };
    r.onend = () => {
      clearTimeout(timer);
      srRef.current = null;
      if (err) reject(err);
      else resolve(text.trim() ? { text } : { silence: true });
    };
    r.start();
  });
}

// True when most words of what was "heard" are words Cheppu itself just said (speaker -> mic echo).
function isEcho(heard, lastReply) {
  const words = (t) => t.toLowerCase().split(/[\s,.!?;:।]+/).filter(Boolean);
  const h = words(heard);
  if (h.length < 3) return false;
  const said = new Set(words(lastReply));
  return h.filter((w) => said.has(w)).length / h.length >= 0.6;
}

// Opened from a service page: that service and the eligibility answers already given. Used once, then forgotten.
function cameFrom() {
  try {
    const from = JSON.parse(sessionStorage.getItem('cheppu_from') || '{}');
    sessionStorage.removeItem('cheppu_from');
    return from;
  } catch { return {}; }
}

export function useVoiceSession() {
  const [data, setData] = useState(null); // last TurnResponse
  const [sessionId, setSessionId] = useState(null);
  const [status, setStatus] = useState('idle'); // idle | listening | thinking | speaking | paused
  const [banner, setBanner] = useState(false); // network error
  const [micError, setMicError] = useState(null); // error name
  const [lang, setLang] = useState(DEFAULT_LANG); // shared device always opens at language selection
  const [gesture, setGesture] = useState(null); // { type: nod | shake | laugh, id } for the avatar
  const [heard, setHeard] = useState(false); // local end-of-speech fired: show "…" until the reply arrives

  const rec = useRecorder();
  // Everything async reads state through refs so closures from older renders stay correct.
  const runRef = useRef(0); // bumped to invalidate in-flight work
  const sidRef = useRef(null);
  const mockRef = useRef(false);
  const dataRef = useRef(null);
  const srRef = useRef(null);
  const stopPlayRef = useRef(null);
  const redoRef = useRef(null);
  const langRef = useRef(lang);
  // What the avatar animates the mouth from: the playing <audio> (real mode) or speechSynthesis boundaries (mock).
  const speech = useRef({ audio: null, synth: false, boundaryAt: 0 });
  const gestureId = useRef(0);
  const quietRef = useRef(false); // skip the gesture for the next reply (language switch re-asks the same step)
  const liveModeRef = useRef(false);
  const liveAllowed = new URLSearchParams(window.location.search).get('live') !== '0';
  const liveToolWait = useRef(null);
  const liveTurnQueue = useRef(Promise.resolve());
  const liveEpochRef = useRef(0);
  const live = useLiveVoice({
    speech,
    onStatus: setStatus,
    onLevel: (value) => { rec.level.current = value; },
    onFallback: ({ paused = false } = {}) => {
      const wasLive = liveModeRef.current; liveModeRef.current = false;
      if (wasLive && sidRef.current) { if (paused) setStatus('idle'); else listen(); }
    },
    onTool: async (call, respond, current = () => true) => {
      clearTimeout(liveToolWait.current);
      const sid = sidRef.current;
      const epoch = liveEpochRef.current;
      const valid = () => current() && sid === sidRef.current && epoch === liveEpochRef.current;
      const failed = () => {
        if (!valid()) return;
        setBanner(true);
        respond({ say: LIVE_RETRY[langRef.current] || LIVE_RETRY['en-IN'], status: 'error' });
      };
      const asking = call.name === 'cheppu_ask';
      const utterance = (call.args?.utterance || '').trim();
      // Echo guard: Live sometimes hears its own voice or our "say this" instruction. Never send that as the user's answer.
      if (!asking && (!utterance || /say exactly this text/i.test(utterance) || isEcho(utterance, dataRef.current?.reply || ''))) {
        respond({ say: '' });
        return;
      }
      // Reads wait for form writes too: a canceled turn can already have changed the pending field.
      liveTurnQueue.current = liveTurnQueue.current.catch(() => {}).then(async () => {
        if (!valid()) return;
        try {
          if (asking) {
            const result = await api.ask(sid, call.args?.question || '');
            if (!valid()) return;
            if (result.say) applyData({ ...dataRef.current, reply: result.say });
            respond(result);
            return;
          }
          const run = runRef.current;
          const resp = await api.sendText(sid, utterance, 'text', undefined, false, call.args?.age_band);
          if (!valid()) {
            // Keep saved fields in sync without replaying the canceled answer or reviving an old session.
            if (sid === sidRef.current && run === runRef.current) {
              if (resp.deleted) await apply({ ...resp, reply: '', action: null }, ++runRef.current, false);
              else applyData({ ...resp, reply: dataRef.current?.reply || '' });
            }
            return;
          }
          await apply(resp, ++runRef.current, false);
          respond({ say: resp.reply, step: resp.step, pace: resp.pace, choices: (resp.choices || []).map((c) => c.label) });
        } catch { failed(); }
      });
      await liveTurnQueue.current;
    },
  });
  const liveRef = useRef(live);
  liveRef.current = live;

  function changeLang(l) {
    if (!l) return;
    langRef.current = l;
    setLang(l);
  }

  useEffect(() => { if (status !== 'thinking') setHeard(false); }, [status]);

  useEffect(() => { document.documentElement.lang = iso2(lang); }, [lang]);

  // ---- speaking ----------------------------------------------------------
  function play(resp) {
    return new Promise((resolve) => {
      let done = false;
      let audio = null;
      let guard = null;
      const finish = () => {
        if (done) return;
        done = true;
        clearTimeout(guard);
        speech.current = { audio: null, synth: false, boundaryAt: 0 };
        stopPlayRef.current = null;
        resolve();
      };
      stopPlayRef.current = () => {
        officer.interrupt();
        audio?.pause();
        window.speechSynthesis?.cancel();
        finish();
      };

      const synth = () => {
        const ss = window.speechSynthesis;
        if (!ss || !resp.reply) return finish();
        const u = new SpeechSynthesisUtterance(resp.reply);
        const l = bcp(resp.lang || langRef.current);
        u.lang = l;
        const v = ss.getVoices().find((x) => x.lang.toLowerCase().replace('_', '-').startsWith(l.slice(0, 2)));
        if (v) u.voice = v;
        u.onend = finish;
        u.onerror = finish;
        u.onboundary = () => { speech.current.boundaryAt = performance.now(); };
        speech.current = { audio: null, synth: true, boundaryAt: 0 };
        ss.cancel();
        ss.speak(u);
        // some browsers never fire onend for long text
        guard = setTimeout(finish, 60000);
      };

      const voice = (v) => {
        if (done) return; // skipped or interrupted while the voice was being made
        if (!v.audio) return synth();
        audio = new Audio(`data:${v.audio_mime || 'audio/wav'};base64,${v.audio}`);
        // With the video officer live, she speaks the reply; Cheppu's copy plays muted to keep the turn timing,
        // and the mic waits until she has finished.
        if (officer.isLive()) { audio.muted = true; officer.sendEncoded(v.audio); }
        audio.onended = () => { officer.waitDone().then(finish); };
        audio.onerror = () => { audio = null; synth(); };
        speech.current = { audio, synth: false, boundaryAt: 0 };
        audio.play().catch(() => { audio = null; synth(); });
      };
      // The text is already on screen; its voice is still being made on the server.
      if (resp.audio_pending && !resp.audio) api.getSpeech(resp.session_id).then(voice, () => voice({}));
      else voice(resp);
    });
  }

  // ---- listening ---------------------------------------------------------
  function interrupt() {
    runRef.current++;
    liveEpochRef.current++;
    stopPlayRef.current?.();
    srRef.current?.abort();
    rec.cancel();
    liveRef.current?.close(); liveModeRef.current = false;
  }

  async function listen() {
    const run = ++runRef.current;
    setMicError(null);
    try {
      let out;
      if (mockRef.current) {
        if (!SR) { setStatus('idle'); return; }
        setStatus('listening');
        out = await listenSR(srRef, langRef.current);
      } else {
        setStatus('listening');
        out = await rec.record({
          onEnd: () => { // instant "got it" before the upload starts
            if (run !== runRef.current) return;
            playEarcon();
            setHeard(true);
            setStatus('thinking');
            setGesture({ type: 'nod', id: ++gestureId.current });
          },
        });
      }
      if (run !== runRef.current || out.cancelled) return;
      const id = sidRef.current;
      if (out.text) send(() => api.sendText(id, out.text, 'text'));
      else if (out.blob) send(() => api.sendAudio(id, out.blob));
      else send(async () => {
        const resp = await api.sendText(id, '', 'silence');
        const labels = STATUS[langRef.current] || STATUS['en-IN'];
        return { ...resp, error: 'stt_failed', reply: labels.didNotHear };
      });
    } catch (e) {
      if (run !== runRef.current) return;
      setStatus('idle');
      setMicError(e.name || 'Error');
    }
  }

  // ---- turn handling -----------------------------------------------------
  function applyData(resp) {
    mockRef.current = !!resp.mock;
    dataRef.current = resp;
    setData(resp);
    changeLang(resp.lang);
    store.set(resp.session_id);
    sidRef.current = resp.session_id;
    setSessionId(resp.session_id);
  }

  async function apply(resp, run, speak = true) {
    const g = quietRef.current ? null : pickGesture(dataRef.current, resp);
    quietRef.current = false;
    if (g) setGesture({ type: g, id: ++gestureId.current });
    applyData(resp);
    if (resp.action === 'print' && resp.letter_url) printPdf(resp.letter_url);
    if (resp.deleted) {
      store.clear();
      sidRef.current = null;
      setSessionId(null);
    }
    setStatus(speak ? 'speaking' : (liveModeRef.current ? 'thinking' : 'idle'));
    if (speak && !liveModeRef.current) await play(resp);
    if (run !== runRef.current) return;
    if (resp.deleted) return setStatus('idle');
    if (resp.paused) return setStatus('paused');
    if (liveModeRef.current) return;
    setStatus('idle');
    listen(); // also at DONE, so "print" can be said aloud; two silences pause it
  }

  async function send(make) {
    const run = ++runRef.current;
    redoRef.current = () => send(make);
    setStatus('thinking');
    setBanner(false);
    let resp;
    try {
      // A language change must follow any in-flight form write. Otherwise that
      // older request can save its old language over the new selection.
      const pending = liveTurnQueue.current.catch(() => {}).then(() => run === runRef.current ? make() : null);
      liveTurnQueue.current = pending.then(() => {}, () => {});
      resp = await pending;
    } catch (e) {
      if (run !== runRef.current) return;
      if (e.status === 404) { // session gone server-side
        store.clear();
        sidRef.current = null;
        setSessionId(null);
        setData(null);
        redoRef.current = null;
      } else {
        setBanner(true);
      }
      return setStatus('idle');
    }
    if (run !== runRef.current) return;
    redoRef.current = null; // drop any retained audio blob
    // Instant screen, honest voice state: the conversation opens the moment the session
    // exists, and the orb clearly shows 'connecting the voice…' while the Gemini Live
    // token mint + websocket happen (a second or two). When Live is up it speaks the
    // greeting and owns the mic; if it fails or is slow, the HTTP voice flow takes over
    // (greeting over TTS, recorder listening) so the citizen is never left waiting silently.
    const wantLive = liveAllowed && LIVE_LANGS.includes(resp.lang) && resp.session_id && !liveModeRef.current;
    if (!wantLive) {
      await apply(resp, run, true);
      return;
    }
    applyData(resp);
    setStatus('connecting');
    let settled = false;
    const fallback = async () => {
      if (settled || run !== runRef.current) return;
      settled = true;
      live.close(); liveModeRef.current = false;
      await apply(resp, run, true); // greet over HTTP TTS, then listen
    };
    const giveUp = setTimeout(fallback, 12000); // Live is unusually slow: do not wait longer
    (async () => {
      try {
        const token = await api.getLive(resp.session_id);
        if (settled || run !== runRef.current) return;
        if (token.enabled && await live.start(token, resp.reply, resp.session_id)) {
          if (settled || run !== runRef.current) return; // fallback invalidates a pending start through close()
          settled = true;
          clearTimeout(giveUp);
          stopPlayRef.current?.();
          srRef.current?.abort();
          rec.cancel(); // the mic belongs to Gemini Live from here; never close live itself
          liveModeRef.current = true;
          return; // Live is speaking the greeting; its own status events take over
        }
      } catch { /* fall back below */ }
      clearTimeout(giveUp);
      fallback();
    })();
  }

  useEffect(() => {
    // A shared kiosk must never show the previous visitor's answers after reload.
    const previousId = store.get();
    store.clear();
    if (previousId) api.deleteSession(previousId).catch(() => {});
    return () => interrupt();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // ---- public actions ----------------------------------------------------
  function onMic() {
    if (status === 'listening') return liveModeRef.current ? live.pause() : mockRef.current ? srRef.current?.stop() : rec.stop();
    if (status === 'speaking') return liveModeRef.current ? live.interrupt() : stopPlayRef.current?.(); // skip speech, continue loop
    if (status === 'idle' || status === 'paused') return liveModeRef.current ? live.resume() : listen();
  }

  function pauseForTyping() {
    interrupt();
    setStatus('idle');
  }

  function sendText(text, event = 'text') {
    if (liveModeRef.current) {
      live.interrupt();
      const run = ++runRef.current;
      setStatus('thinking'); setBanner(false);
      const id = sidRef.current;
      liveTurnQueue.current = liveTurnQueue.current.catch(() => {}).then(() => {
        if (run !== runRef.current) return null;
        return api.sendText(id, text, event, undefined, false);
      }).then(async (resp) => {
        if (!resp) return;
        if (run !== runRef.current) return;
        await apply(resp, run, false);
        live.say(resp.reply || '');
      }).catch(() => { if (run === runRef.current) { setBanner(true); setStatus('idle'); } });
      return;
    }
    interrupt();
    const id = sidRef.current;
    send(() => api.sendText(id, text, event));
  }

  function startSession(l = langRef.current) {
    interrupt();
    store.clear();
    changeLang(l);
    const from = cameFrom(); // outside send(): a retry must start the same service
    send(() => api.createSession(l, from));
  }

  // After the verification sheet closes (done or skipped): a resume turn makes the agent
  // ask the pending question again (the village, or whatever was next when the gate fired).
  function askPending() {
    if (!sidRef.current) return;
    if (liveModeRef.current) { // Live stays connected: it speaks the question again directly
      const run = ++runRef.current;
      setStatus('thinking'); setBanner(false);
      api.getSession(sidRef.current).then(async (resp) => {
        if (run !== runRef.current) return;
        await apply(resp, run, false); // update the screen only; Live carries the voice
        live.resume();
        live.say(resp.reply || '');
      }).catch(() => { if (run === runRef.current) { setBanner(true); setStatus('idle'); } });
      return;
    }
    send(() => api.getSession(sidRef.current));
  }

  // The verification sheet is open: stop HEARING (recorder, browser recognition, Live's mic)
  // but never cut the current speech and never tear Gemini Live down — the spoken ask
  // finishes, then silence until the sheet closes; resume is instant, no reconnect delay.
  // The run bump makes any turn that is still finishing skip its listen() restart.
  function hold() {
    runRef.current++;
    srRef.current?.abort();
    rec.cancel();
    live.hold();
    setStatus('idle');
  }

  function switchLang(l) {
    if (!sidRef.current) return;
    interrupt();
    // Commit language and translated choices together in applyData. On failure
    // the previous screen stays coherent and Retry repeats this selection.
    quietRef.current = true;
    const id = sidRef.current;
    send(() => api.sendText(id, '', 'lang', l));
  }

  function startFresh() {
    const id = sidRef.current || store.get();
    interrupt();
    store.clear();
    sidRef.current = null;
    dataRef.current = null;
    redoRef.current = null;
    langRef.current = DEFAULT_LANG;
    setSessionId(null);
    setData(null);
    setLang(DEFAULT_LANG);
    setStatus('idle');
    setBanner(false);
    setMicError(null);
    setHeard(false);
    setGesture(null);
    if (id) api.deleteSession(id).catch(() => {});
  }

  return {
    data, sessionId, status, heard, banner, micError, lang, gesture, speech, level: rec.level,
    onMic,
    pauseForTyping,
    choose: (value) => sendText(value, 'text'),
    askPending,
    hold,
    sendText,
    silence: () => sendText('', 'silence'),
    retry: () => redoRef.current?.(),
    startSession,
    switchLang,
    startFresh,
    deleteData: startFresh,
  };
}
