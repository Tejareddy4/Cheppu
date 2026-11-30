import { useState, useRef, useEffect } from 'react';
import * as api from '../api';
import { useRecorder } from './useRecorder';

const KEY = 'cheppu_session_id';
const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
const SR_NO_SPEECH_MS = 8000;

const store = {
  get: () => { try { return localStorage.getItem(KEY); } catch { return null; } },
  set: (v) => { try { localStorage.setItem(KEY, v); } catch { /* private mode */ } },
  clear: () => { try { localStorage.removeItem(KEY); } catch { /* private mode */ } },
};

// Browser speech recognition (mock mode). Resolves { text } | { silence: true }.
function listenSR(srRef) {
  return new Promise((resolve, reject) => {
    const r = new SR();
    srRef.current = r;
    r.lang = 'te-IN';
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

export function useVoiceSession() {
  const [data, setData] = useState(null); // last TurnResponse
  const [sessionId, setSessionId] = useState(null);
  const [status, setStatus] = useState('idle'); // idle | listening | thinking | speaking | paused
  const [loading, setLoading] = useState(() => !!store.get());
  const [banner, setBanner] = useState(false); // network error
  const [micError, setMicError] = useState(null); // error name
  const [needsTap, setNeedsTap] = useState(false); // resumed session waiting for a user gesture

  const rec = useRecorder();
  // Everything async reads state through refs so closures from older renders stay correct.
  const runRef = useRef(0); // bumped to invalidate in-flight work
  const sidRef = useRef(null);
  const mockRef = useRef(false);
  const dataRef = useRef(null);
  const srRef = useRef(null);
  const stopPlayRef = useRef(null);
  const redoRef = useRef(null);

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
        stopPlayRef.current = null;
        resolve();
      };
      stopPlayRef.current = () => {
        audio?.pause();
        window.speechSynthesis?.cancel();
        finish();
      };

      const synth = () => {
        const ss = window.speechSynthesis;
        if (!ss || !resp.reply) return finish();
        const u = new SpeechSynthesisUtterance(resp.reply);
        u.lang = 'te-IN';
        const v = ss.getVoices().find((x) => x.lang.toLowerCase().startsWith('te'));
        if (v) u.voice = v;
        u.onend = finish;
        u.onerror = finish;
        ss.cancel();
        ss.speak(u);
        // some browsers never fire onend for long text
        guard = setTimeout(finish, 60000);
      };

      if (resp.audio) {
        audio = new Audio(`data:${resp.audio_mime || 'audio/wav'};base64,${resp.audio}`);
        audio.onended = finish;
        audio.onerror = () => { audio = null; synth(); };
        audio.play().catch(() => { audio = null; synth(); });
      } else {
        synth();
      }
    });
  }

  // ---- listening ---------------------------------------------------------
  function interrupt() {
    runRef.current++;
    stopPlayRef.current?.();
    srRef.current?.abort();
    rec.cancel();
  }

  async function listen() {
    const run = ++runRef.current;
    setMicError(null);
    try {
      let out;
      if (mockRef.current) {
        if (!SR) { setStatus('idle'); return; }
        setStatus('listening');
        out = await listenSR(srRef);
      } else {
        setStatus('listening');
        out = await rec.record();
      }
      if (run !== runRef.current || out.cancelled) return;
      const id = sidRef.current;
      if (out.text) send(() => api.sendText(id, out.text, 'text'));
      else if (out.blob) send(() => api.sendAudio(id, out.blob));
      else send(() => api.sendText(id, '', 'silence'));
    } catch (e) {
      if (run !== runRef.current) return;
      setStatus('idle');
      setMicError(e.name || 'Error');
    }
  }

  // ---- turn handling -----------------------------------------------------
  async function apply(resp, run) {
    mockRef.current = !!resp.mock;
    dataRef.current = resp;
    setData(resp);
    if (resp.deleted) {
      store.clear();
      sidRef.current = null;
      setSessionId(null);
      setNeedsTap(false);
    } else {
      store.set(resp.session_id);
      sidRef.current = resp.session_id;
      setSessionId(resp.session_id);
    }
    setStatus('speaking');
    await play(resp);
    if (run !== runRef.current) return;
    if (resp.deleted) return setStatus('idle');
    if (resp.paused) return setStatus('paused');
    setStatus('idle');
    if (resp.step !== 'DONE') listen();
  }

  async function send(make) {
    const run = ++runRef.current;
    redoRef.current = () => send(make);
    setStatus('thinking');
    setBanner(false);
    let resp;
    try {
      resp = await make();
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
    await apply(resp, run);
  }

  async function resume() {
    const id = store.get();
    if (!id) return setLoading(false);
    redoRef.current = resume;
    setBanner(false);
    try {
      const r = await api.getSession(id);
      redoRef.current = null;
      mockRef.current = !!r.mock;
      sidRef.current = r.session_id;
      dataRef.current = r;
      setSessionId(r.session_id);
      setData(r);
      setNeedsTap(true); // browsers need a gesture before audio can play
      setStatus(r.paused ? 'paused' : 'idle');
    } catch (e) {
      if (e.status === 404) { store.clear(); redoRef.current = null; } else setBanner(true);
    }
    setLoading(false);
  }

  useEffect(() => {
    resume();
    return () => interrupt();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // ---- public actions ----------------------------------------------------
  function onMic() {
    if (needsTap) {
      setNeedsTap(false);
      return apply(dataRef.current, ++runRef.current);
    }
    if (status === 'listening') return mockRef.current ? srRef.current?.stop() : rec.stop();
    if (status === 'speaking') return stopPlayRef.current?.(); // skip speech, continue loop
    if (status === 'idle' || status === 'paused') listen();
  }

  function sendText(text, event = 'text') {
    interrupt();
    setNeedsTap(false);
    const id = sidRef.current;
    send(() => api.sendText(id, text, event));
  }

  function startSession() {
    interrupt();
    store.clear();
    send(() => api.createSession());
  }

  async function deleteData() {
    const id = sidRef.current;
    interrupt();
    try { if (id) await api.deleteSession(id); } catch { /* local reset anyway */ }
    store.clear();
    sidRef.current = null;
    dataRef.current = null;
    setSessionId(null);
    setData(null);
    setStatus('idle');
  }

  return {
    data, sessionId, status, loading, banner, micError, needsTap,
    srMissing: !!data?.mock && !SR,
    onMic,
    choose: (value) => sendText(value, 'text'),
    sendText,
    silence: () => sendText('', 'silence'),
    retry: () => redoRef.current?.(),
    startSession,
    deleteData,
  };
}
