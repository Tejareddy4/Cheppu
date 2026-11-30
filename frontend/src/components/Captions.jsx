export default function Captions({ reply, transcript }) {
  return (
    <div className="captions" aria-live="polite">
      {reply && <p className="reply" lang="te">{reply}</p>}
      {transcript && (
        <p className="transcript" lang="te">
          మీరు / You: {transcript}
        </p>
      )}
    </div>
  );
}
