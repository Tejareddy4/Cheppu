import { useRef } from 'react';
import { useGeminiVoice } from './useGeminiVoice';
import { createLiveKitVoice } from '../livekitVoice';

// Both transports feed the same serialized form/RAG handlers in useVoiceSession.
export function useLiveVoice(options) {
  const latest = useRef(options); latest.current = options;
  const gemini = useGeminiVoice(options);
  const kit = useRef(null);
  if (!kit.current) kit.current = createLiveKitVoice(() => latest.current);
  const selected = useRef(null);
  const close = () => { gemini.close(); kit.current.close(); selected.current = null; };
  return {
    start: (live, reply, sid) => {
      close();
      selected.current = live.transport === 'livekit' ? kit.current : gemini;
      return selected.current.start(live, reply, sid);
    },
    close,
    active: () => !!selected.current?.active(),
    say: (text) => selected.current?.say(text) || false,
    hold: () => selected.current?.hold(),
    resume: () => selected.current?.resume(),
    pause: () => selected.current?.pause(),
    interrupt: () => selected.current?.interrupt(),
  };
}
