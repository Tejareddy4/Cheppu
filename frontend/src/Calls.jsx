import { useEffect, useState } from 'react';
import { api, useTask, Status, DayBars, BarList, fmt, LANG_EN } from './Admin.jsx';

// Calls dashboard: inbound phone-agent calls, outbound campaign calls, and what citizens asked (web, phone) and whether Cheppu could answer.
const pct = (a, b) => (b ? `${Math.round((a / b) * 100)}%` : '–');
const secs = (s) => (s == null ? '–' : s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${s % 60}s`);

// An answer typed here goes into the knowledge base, so the agent can answer the same question next time.
function TeachAnswer({ question, onDone }) {
  const [text, setText] = useState('');
  const t = useTask();
  const save = (e) => {
    e.preventDefault();
    const body = new FormData();
    body.set('name', `faq: ${question.slice(0, 80)}`);
    body.set('text', `Question: ${question}\n\nAnswer: ${text.trim()}`);
    t.run('Adding to knowledge base…', async () => { await api('/kb', { method: 'POST', body }); onDone(); });
  };
  return (
    <form className="adm-row" onSubmit={save}>
      <input value={text} onChange={(e) => setText(e.target.value)} placeholder="Type the correct answer" required aria-label={`Answer for: ${question}`} />
      <button className="adm-primary" disabled={!!t.busy}>Add to knowledge base</button>
      <Status {...t} />
    </form>
  );
}

function Questions({ rows, onTaught }) {
  const [open, setOpen] = useState(null);
  return (
    <div className="adm-card adm-scroll">
      <h3>Frequently asked questions</h3>
      <table className="adm-table">
        <thead><tr><th>Question (latest wording)</th><th>Asked</th><th>Answered</th><th>Channels</th><th /></tr></thead>
        <tbody>
          {rows.map((q) => (
            <tr key={q.question}>
              <td>{q.question}{open === q.question && <TeachAnswer question={q.question} onDone={() => { setOpen(null); onTaught(); }} />}</td>
              <td>{fmt(q.count)}</td>
              <td><span className={`adm-pill st-${q.answered === q.count ? 'good' : q.answered ? 'warning' : 'critical'}`}>{pct(q.answered, q.count)}</span></td>
              <td>{q.channels.join(', ')}</td>
              <td>{q.answered < q.count && <button onClick={() => setOpen(open === q.question ? null : q.question)}>{open === q.question ? 'Cancel' : 'Teach answer'}</button>}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {!rows.length && <p className="adm-msg">No questions yet. Questions from the app and the phone line show here.</p>}
    </div>
  );
}

export default function Calls() {
  const [days, setDays] = useState(30);
  const [s, setS] = useState(null);
  const t = useTask();
  const load = () => { t.run('', async () => setS(await api(`/calls?days=${days}`))); };
  useEffect(load, [days]);
  if (!s) return <Status busy={t.busy || 'Loading…'} err={t.err} />;
  const T = s.totals;
  const tiles = [
    ['Inbound calls', fmt(T.inbound), `${fmt(T.inbound_submitted)} filed a request`],
    ['Avg call length', secs(T.avg_duration), `${fmt(T.handoff)} handed to office`],
    ['Outbound calls', fmt(T.outbound), `${fmt(T.outbound_reached)} reached`],
    ['Questions asked', fmt(T.questions), `${pct(T.answered, T.questions)} answered`],
    ['Not answered', fmt(T.questions - T.answered), 'teach answers below'],
  ];
  return (
    <>
      <div className="adm-toolbar">
        <h2>Calls</h2>
        <div className="adm-seg" role="group" aria-label="Date range">
          {[7, 30, 90].map((d) => <button key={d} className={d === days ? 'on' : ''} aria-pressed={d === days} onClick={() => setDays(d)}>{d} days</button>)}
        </div>
        <Status {...t} />
      </div>
      <div className="adm-tiles">
        {tiles.map(([label, value, sub]) => <div key={label} className="adm-tile"><span>{label}</span><b>{value}</b><small>{sub}</small></div>)}
      </div>
      <div className="adm-grid3">
        <div className="adm-card"><DayBars data={s.per_day} k="inbound" title="Inbound calls per day" unit="calls" /></div>
        <div className="adm-card"><DayBars data={s.per_day} k="outbound" title="Outbound calls per day" unit="calls" /></div>
        <div className="adm-card"><DayBars data={s.per_day} k="questions" title="Questions per day" unit="questions" /></div>
      </div>
      <div className="adm-grid3">
        <div className="adm-card"><BarList title="Inbound: how calls ended" rows={s.inbound_outcomes} /></div>
        <div className="adm-card"><BarList title="Inbound: services asked" rows={s.inbound_requests} /></div>
        <div className="adm-card"><BarList title="Inbound: language" rows={s.inbound_langs.map((r) => ({ ...r, name: LANG_EN[r.name] || r.name }))} /></div>
        <div className="adm-card"><BarList title="Outbound: call status" rows={s.outbound_status} /></div>
        <div className="adm-card"><BarList title="Outbound: result" rows={s.outbound_outcomes} /></div>
      </div>
      <Questions rows={s.top_questions} onTaught={load} />
      <div className="adm-card adm-scroll">
        <h3>Recent questions Cheppu could not answer</h3>
        <table className="adm-table">
          <thead><tr><th>When</th><th>Question</th><th>Channel</th><th>Language</th></tr></thead>
          <tbody>
            {s.unanswered.map((u, i) => (
              <tr key={i}><td>{new Date(u.at * 1000).toLocaleString()}</td><td>{u.question}</td><td>{u.channel}</td><td>{LANG_EN[u.lang] || u.lang}</td></tr>
            ))}
          </tbody>
        </table>
        {!s.unanswered.length && <p className="adm-msg">Every question was answered.</p>}
      </div>
    </>
  );
}
