import { tr } from '../languages';

const KEYS = { idle: 'tapMic', listening: 'listening', thinking: 'thinking', speaking: 'speaking', paused: 'paused' };

export default function MicButton({ status, lang, onClick }) {
  const [te, en] = tr(lang, KEYS[status] || 'tapMic');
  return (
    <div className="mic-wrap">
      <button
        type="button"
        className={`mic mic-${status}`}
        onClick={onClick}
        disabled={status === 'thinking'}
        aria-label={te === en ? en : `${te} / ${en}`}
      >
        <svg viewBox="0 0 24 24" width="56" height="56" aria-hidden="true" fill="currentColor">
          <path d="M12 14a3 3 0 0 0 3-3V5a3 3 0 0 0-6 0v6a3 3 0 0 0 3 3zm5-3a5 5 0 0 1-10 0H5a7 7 0 0 0 6 6.92V21h2v-3.08A7 7 0 0 0 19 11h-2z" />
        </svg>
      </button>
      <p className="status" role="status">
        {te === en ? en : <><span lang={lang}>{te}</span> / {en}</>}
      </p>
    </div>
  );
}
