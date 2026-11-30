const LABELS = {
  idle: ['మైక్ నొక్కండి', 'Tap the mic'],
  listening: ['వింటున్నాను', 'Listening'],
  thinking: ['ఆలోచిస్తున్నాను', 'Thinking'],
  speaking: ['మాట్లాడుతున్నాను', 'Speaking'],
  paused: ['ఆపబడింది', 'Paused'],
};

export default function MicButton({ status, onClick }) {
  const [te, en] = LABELS[status] || LABELS.idle;
  return (
    <div className="mic-wrap">
      <button
        type="button"
        className={`mic mic-${status}`}
        onClick={onClick}
        disabled={status === 'thinking'}
        aria-label={`${te} / ${en}`}
      >
        <svg viewBox="0 0 24 24" width="56" height="56" aria-hidden="true" fill="currentColor">
          <path d="M12 14a3 3 0 0 0 3-3V5a3 3 0 0 0-6 0v6a3 3 0 0 0 3 3zm5-3a5 5 0 0 1-10 0H5a7 7 0 0 0 6 6.92V21h2v-3.08A7 7 0 0 0 19 11h-2z" />
        </svg>
      </button>
      <p className="status" role="status">
        <span lang="te">{te}</span> / {en}
      </p>
    </div>
  );
}
