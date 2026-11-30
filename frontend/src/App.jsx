import { useVoiceSession } from './hooks/useVoiceSession';
import { letterUrl } from './api';
import { LANGS, tr } from './languages';
import MicButton from './components/MicButton';
import Avatar from './components/Avatar';
import Captions from './components/Captions';
import ProgressBar from './components/ProgressBar';
import FieldSummary from './components/FieldSummary';
import Transcript from './components/Transcript';
import ChoiceButtons from './components/ChoiceButtons';
import DoneActions from './components/DoneActions';
import DebugPanel from './components/DebugPanel';

const debug = new URLSearchParams(window.location.search).get('debug') === '1';

export default function App() {
  const s = useVoiceSession();
  const { data, sessionId, status } = s;
  const busy = status === 'thinking';
  const lang = s.lang;
  const lbl = (k) => { const [n, e] = tr(lang, k); return n === e ? e : `${n} / ${e}`; };

  let body;
  if (s.loading) {
    body = <p className="status">…</p>;
  } else if (!sessionId) {
    body = (
      <>
        {data?.deleted && <Captions reply={data.reply} lang={lang} />}
        <div className="lang-grid" role="group" aria-label="Language">
          {LANGS.map((l) => (
            <button
              key={l.code}
              type="button"
              className={`lang-btn${l.code === lang ? ' last' : ''}`}
              onClick={() => s.startSession(l.code)}
              disabled={busy}
              aria-label={`${l.name} / ${l.en}`}
            >
              <span className="lang-native" lang={l.code.slice(0, 2).replace('od', 'or')}>{l.name}</span>
              <span className="lang-en">{l.en}</span>
            </button>
          ))}
        </div>
      </>
    );
  } else {
    const done = data?.step === 'DONE';
    body = (
      <>
        <select className="lang-switch" value={lang} onChange={(e) => s.switchLang(e.target.value)} disabled={busy} aria-label="Language">
          {LANGS.map((l) => <option key={l.code} value={l.code}>{l.name} / {l.en}</option>)}
        </select>
        <ProgressBar value={data?.progress} />
        <Avatar status={status} gesture={s.gesture} speech={s.speech} happy={done} />
        <Captions reply={s.heard ? '…' : data?.reply} transcript={data?.transcript} lang={lang} />
        {data?.error && <p className="notice" role="alert">{data.error}</p>}
        {s.micError && (
          <p className="notice" role="alert" lang="te">
            {s.micError === 'NotAllowedError'
              ? 'మైక్ అనుమతి ఇవ్వండి / Please allow microphone'
              : 'మైక్ అందుబాటులో లేదు / Microphone unavailable'}
          </p>
        )}
        {s.srMissing && (
          <p className="notice" role="alert">
            ఈ బ్రౌజర్‌లో వాయిస్ గుర్తింపు లేదు, బటన్లు వాడండి / Speech recognition is not supported here, use the buttons
          </p>
        )}
        <MicButton status={status} lang={lang} onClick={s.onMic} />
        <ChoiceButtons choices={data?.choices} onChoose={s.choose} disabled={busy} lang={lang} />
        <FieldSummary fields={data?.fields} lang={lang} />
        <Transcript sessionId={sessionId} data={data} lang={lang} />
        {done && (
          <DoneActions
            sessionId={sessionId}
            url={data.letter_ready ? data.letter_url || letterUrl(sessionId) : null}
            checklist={data.checklist}
            office={data.office}
            lang={lang}
          />
        )}
      </>
    );
  }

  return (
    <main className="app">
      <header>
        <h1><span lang="te">చెప్పు</span> / Cheppu</h1>
      </header>

      {s.banner && (
        <div className="banner" role="alert">
          <span lang="te">నెట్‌వర్క్ సమస్య, మళ్ళీ ప్రయత్నించండి</span>
          <button type="button" onClick={s.retry} aria-label="మళ్ళీ ప్రయత్నించండి / Retry">
            Retry
          </button>
        </div>
      )}

      {body}

      {sessionId && (
        <button type="button" className="link" onClick={s.deleteData} aria-label={lbl('deleteData')}>
          {lbl('deleteData')}
        </button>
      )}

      {debug && (
        <DebugPanel
          data={data}
          sessionId={sessionId}
          onSend={(t) => s.sendText(t, 'text')}
          onSilence={s.silence}
          onNew={() => s.startSession(lang)}
        />
      )}
    </main>
  );
}
