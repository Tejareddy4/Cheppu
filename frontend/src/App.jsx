import { useVoiceSession } from './hooks/useVoiceSession';
import { letterUrl } from './api';
import MicButton from './components/MicButton';
import Captions from './components/Captions';
import ProgressBar from './components/ProgressBar';
import FieldSummary from './components/FieldSummary';
import ChoiceButtons from './components/ChoiceButtons';
import DoneActions from './components/DoneActions';
import DebugPanel from './components/DebugPanel';

const debug = new URLSearchParams(window.location.search).get('debug') === '1';

export default function App() {
  const s = useVoiceSession();
  const { data, sessionId, status } = s;
  const busy = status === 'thinking';

  let body;
  if (s.loading) {
    body = <p className="status">…</p>;
  } else if (!sessionId) {
    body = (
      <>
        {data?.deleted && <Captions reply={data.reply} />}
        <button type="button" className="start" onClick={s.startSession} disabled={busy} aria-label="మొదలు పెట్టండి / Start">
          <span lang="te">మొదలు పెట్టండి</span> / Start
        </button>
      </>
    );
  } else {
    const done = data?.step === 'DONE';
    body = (
      <>
        <ProgressBar value={data?.progress} />
        <Captions reply={data?.reply} transcript={data?.transcript} />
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
        <MicButton status={status} onClick={s.onMic} />
        <ChoiceButtons choices={data?.choices} onChoose={s.choose} disabled={busy} />
        <FieldSummary fields={data?.fields} />
        {done && (data?.letter_ready || data?.checklist?.length > 0 || data?.office) && (
          <DoneActions
            url={data.letter_ready ? data.letter_url || letterUrl(sessionId) : null}
            checklist={data.checklist}
            office={data.office}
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
        <button type="button" className="link" onClick={s.deleteData} aria-label="నా డేటా తొలగించండి / Delete my data">
          నా డేటా తొలగించండి / Delete my data
        </button>
      )}

      {debug && (
        <DebugPanel
          data={data}
          sessionId={sessionId}
          onSend={(t) => s.sendText(t, 'text')}
          onSilence={s.silence}
          onNew={s.startSession}
        />
      )}
    </main>
  );
}
