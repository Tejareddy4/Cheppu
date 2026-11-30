export default function Captions({ reply, transcript, lang }) {
  return (
    <div className="captions" aria-live="polite">
      {reply && <p className="reply" lang={lang}>{reply}</p>}
      {transcript && (
        <p className="transcript" lang={lang}>
          మీరు / You: {transcript}
        </p>
      )}
    </div>
  );
}
