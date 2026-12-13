import { useEffect, useRef, useState } from 'react';
import { useMic, hush, primeAudio, speak } from '../voice.jsx';
import { createLiveConversation } from '../liveConversation.js';
import { liveCopy } from '../liveCopy.js';

export default function useLiveConversation({ open, lang, answer, cancelAnswer, onError, slow }) {
  const [stage, setStage] = useState('idle');
  const mic = useMic(lang, onError);
  const live = useRef(true), latest = useRef(null), loop = useRef(null);
  const copy = liveCopy(lang);
  latest.current = {
    listen: mic.listen, cancelListen: mic.cancel, cancelAnswer, hush,
    answer, speak: (reply) => speak(reply.answer, reply.lang || lang, slow ? 0.8 : 1),
    onIdle: () => onError(copy.paused), onError: () => onError(copy.failed),
  };
  if (!loop.current) loop.current = createLiveConversation(() => latest.current, (value) => { if (live.current) setStage(value); });
  useEffect(() => { live.current = true; return () => { live.current = false; loop.current.stop(); }; }, []);
  useEffect(() => { if (!open) loop.current.stop(); return () => loop.current.stop(); }, [open, lang]);
  useEffect(() => {
    const hidden = () => { if (document.hidden) loop.current.stop(); };
    document.addEventListener('visibilitychange', hidden);
    return () => document.removeEventListener('visibilitychange', hidden);
  }, []);
  return {
    active: stage !== 'idle', stage: mic.state === 'thinking' && stage === 'listening' ? 'thinking' : stage,
    start: () => { onError(''); primeAudio(); void loop.current.start(); }, stop: () => loop.current.stop(), copy,
  };
}
