// One cancellable turn at a time: speech input -> role-scoped answer -> speech output.
// The microphone is released during playback so the assistant cannot hear its own reply.
export function createLiveConversation(io, onState, { sessionMs = 15 * 60_000, idleMs = 60_000 } = {}) {
  let current = null;
  const stop = () => {
    const session = current; current = null;
    if (session) { clearTimeout(session.timer); session.abort.abort(); }
    io().cancelListen(); io().cancelAnswer(); io().hush();
    onState('idle');
  };
  const start = () => {
    stop();
    const session = { abort: new AbortController(), lastSpeech: Date.now() };
    current = session;
    const valid = () => current === session;
    const pause = () => { if (valid()) { stop(); io().onIdle?.(); } };
    session.timer = setTimeout(pause, sessionMs);
    return (async () => {
      try {
        while (valid()) {
          onState('listening');
          const text = await io().listen();
          if (!valid()) return;
          if (text == null) { stop(); return; }
          if (text.trim().length < 2) {
            if (Date.now() - session.lastSpeech >= idleMs) { pause(); return; }
            await new Promise((resolve) => {
              const finish = () => { clearTimeout(timer); session.abort.signal.removeEventListener('abort', finish); resolve(); };
              const timer = setTimeout(finish, 500);
              session.abort.signal.addEventListener('abort', finish, { once: true });
            });
            continue;
          }
          onState('thinking');
          const reply = await io().answer(text.slice(0, 600), session.abort.signal);
          if (!valid()) return;
          if (!reply?.answer) { stop(); return; }
          onState('speaking');
          await io().speak(reply);
          if (valid()) session.lastSpeech = Date.now();
          // Give React the completed history before the next recognition attempt.
          await new Promise((resolve) => setTimeout(resolve, 0));
        }
      } catch (error) {
        if (valid()) { stop(); io().onError?.(error); }
      }
    })();
  };
  return { start, stop };
}
