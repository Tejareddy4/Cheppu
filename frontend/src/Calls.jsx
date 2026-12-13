import { useEffect, useState } from 'react';
import { api, json, useTask, Status, DayBars, BarList, fmt, LANG_EN } from './Admin.jsx';
import { Empty, Pager, Tabs } from './AdminUi.jsx';

// Calls dashboard: inbound phone-agent calls, outbound campaign calls, and what citizens asked (web, phone) and whether Cheppu could answer.
const pct = (a, b) => (b ? `${Math.round((a / b) * 100)}%` : '–');
const secs = (s) => (s == null ? '–' : s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${s % 60}s`);

// The answer goes into the knowledge base (and the campaign FAQ it was asked in), so every agent answers it from now on.
// "Suggest" looks for it in the documents first; "call back" phones the citizen who asked on a campaign call.
function TeachAnswer({ question, canCallBack, onDone }) {
  const [text, setText] = useState('');
  const [callBack, setCallBack] = useState(canCallBack);
  const [note, setNote] = useState('');
  const t = useTask();
  const suggest = () => t.run('Searching documents…', async () => {
    const r = await api('/kb/search', json('POST', { query: question, lang: 'en-IN', answer: true }));
    const known = r.answer && !/do not (know|have)/i.test(r.answer);
    if (known) setText(r.answer);
    setNote(known ? `Found in: ${[...new Set(r.hits.map((h) => h.source))].slice(0, 3).join(', ')}. Check it before saving.` : 'Not found in the documents. Type the answer.');
  });
  const save = (e) => {
    e.preventDefault();
    t.run('Saving…', async () => {
      const r = await api('/questions/answer', json('POST', { question, answer: text, call_back: callBack }));
      onDone(r);
    });
  };
  return (
    <form className="adm-teach" onSubmit={save}>
      <div className="adm-row">
        <input value={text} onChange={(e) => setText(e.target.value)} placeholder="Type the correct answer" required aria-label={`Answer for: ${question}`} />
        <button type="button" onClick={suggest} disabled={!!t.busy}>Suggest from documents</button>
      </div>
      {note && <small className="adm-msg">{note}</small>}
      <div className="adm-row">
        {canCallBack && <label><input type="checkbox" checked={callBack} onChange={(e) => setCallBack(e.target.checked)} /> Call the citizen back with this answer</label>}
        <button className="adm-primary" disabled={!!t.busy}>Save answer</button>
        <Status {...t} />
      </div>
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
              <td>{q.question}{open === q.question && <TeachAnswer question={q.question} canCallBack={false} onDone={() => { setOpen(null); onTaught(); }} />}</td>
              <td>{fmt(q.count)}</td>
              <td><span className={`adm-pill st-${q.answered === q.count ? 'good' : q.answered ? 'warning' : 'critical'}`}>{pct(q.answered, q.count)}</span>{q.resolved > 0 && <small> · {q.resolved} answered later</small>}</td>
              <td>{q.channels.join(', ')}</td>
              <td>{q.answered + q.resolved < q.count && <button onClick={() => setOpen(open === q.question ? null : q.question)}>{open === q.question ? 'Cancel' : 'Teach answer'}</button>}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {!rows.length && <p className="adm-msg">No questions yet. Questions from the app and the phone line show here.</p>}
    </div>
  );
}

function Unanswered({ rows, onDone }) {
  const [open, setOpen] = useState(null);
  const [msg, setMsg] = useState('');
  const done = (r) => { setOpen(null); setMsg(`Saved. ${r.resolved} asking${r.resolved === 1 ? '' : 's'} resolved${r.called_back ? `, ${r.called_back} call-back${r.called_back > 1 ? 's' : ''} queued` : ''}.`); onDone(); };
  return (
    <div className="adm-card adm-scroll">
      <h3>Questions waiting for an answer</h3>
      <p className="adm-msg">Questions the agents could not answer, from the app, the help line and campaign calls. Answer once: every agent learns it.</p>
      {msg && <p className="adm-msg" role="status">{msg}</p>}
      <table className="adm-table">
        <thead><tr><th>When</th><th>Question</th><th>Channel</th><th>Language</th><th /></tr></thead>
        <tbody>
          {rows.map((u, i) => (
            <tr key={i}>
              <td>{new Date(u.at * 1000).toLocaleString()}</td>
              <td>{u.question}{open === i && <TeachAnswer question={u.question} canCallBack={!!u.call_id} onDone={done} />}</td>
              <td>{u.channel}</td>
              <td>{LANG_EN[u.lang] || u.lang || '–'}</td>
              <td><button onClick={() => setOpen(open === i ? null : i)}>{open === i ? 'Cancel' : 'Answer'}</button></td>
            </tr>
          ))}
        </tbody>
      </table>
      {!rows.length && <p className="adm-msg">Nothing waiting. Every question was answered.</p>}
    </div>
  );
}

const CHANNEL = { web: 'Website and kiosk', phone: 'Help line', outbound: 'Campaign call' };

// What was said, word by word, with phone and ID numbers taken out by the server.
function Conversations() {
  const [channel, setChannel] = useState('');
  const [page, setPage] = useState(1);
  const [d, setD] = useState(null);
  const t = useTask();
  useEffect(() => {
    let on = true; // a slow answer for the tab chosen before must not replace this one
    t.run('Loading…', async () => { const r = await api(`/conversations?${new URLSearchParams({ channel, page })}`); if (on) setD(r); });
    return () => { on = false; };
  }, [channel, page]);
  return (
    <>
      <Tabs label="Where it happened" items={[['', 'All'], ...Object.entries(CHANNEL)]} value={channel} onChange={(c) => { setChannel(c); setPage(1); }} />
      <p className="adm-msg">Phone and ID numbers are removed before anything is stored. WhatsApp chats are on the WhatsApp page. <Status {...t} /></p>
      {d?.items.map((c) => (
        <details key={c.id} className="adm-card">
          <summary><b>{c.title || 'No form chosen'}</b> · {CHANNEL[c.channel] || c.channel} · {LANG_EN[c.lang] || c.lang || '–'} · {new Date(c.updated * 1000).toLocaleString()} · {c.turns.length} messages</summary>
          {c.turns.map((x, i) => <p key={i} lang={c.lang || undefined}><b>{x.who === 'citizen' ? 'Citizen' : 'Cheppu'}:</b> {x.text}</p>)}
        </details>
      ))}
      {d && !d.items.length && <Empty title="No conversations yet">They appear here once someone talks to Cheppu on the website, the kiosk or the phone.</Empty>}
      {d && <Pager page={d.page} size={d.size} total={d.total} onPage={setPage} />}
    </>
  );
}

export default function Calls() {
  const [tab, setTab] = useState('numbers');
  return (
    <>
      <Tabs label="Calls" items={[['numbers', 'Calls and questions'], ['callbacks', 'Callback requests'], ['said', 'Conversations']]} value={tab} onChange={setTab} />
      {tab === 'said' ? <Conversations /> : tab === 'callbacks' ? <Callbacks /> : <Numbers />}
    </>
  );
}

const CALLBACK_STATUS = [['pending', 'Waiting for a call'], ['in_progress', 'In progress'], ['unreachable', 'Could not reach'], ['resolved', 'Resolved'], ['cancelled', 'Cancelled']];

function Callback({ item, onSaved }) {
  const [status, setStatus] = useState(item.status), [note, setNote] = useState(item.note);
  const task = useTask();
  const waiting = ['queued', 'calling'].includes(item.call?.status);
  const call = () => confirm(`Cheppu will phone ${item.name || 'this citizen'} on ${item.mobile} and read out the request above. Call now?`) && task.run('Adding to the call queue…', async () => {
    await api(`/callbacks/${item.id}/call`, { method: 'POST' });
    onSaved();
  });
  const save = (event) => {
    event.preventDefault();
    task.run('Saving…', async () => {
      await api(`/callbacks/${item.id}`, json('PUT', { status, note }));
      onSaved();
    });
  };
  return <article className="adm-card">
    <div className="adm-row"><h3>{item.name || 'Citizen'} · {item.reference}</h3><a href={`tel:+91${item.mobile}`}>Call +91 {item.mobile}</a></div>
    <p>{LANG_EN[item.lang] || item.lang} · Requested {new Date(item.created * 1000).toLocaleString()} · Consent to this callback recorded</p>
    <p style={{ whiteSpace: 'pre-wrap' }}>{item.issue}</p>
    <div className="adm-row">
      <button type="button" disabled={!!task.busy || waiting} onClick={call}>{item.call ? 'Call again' : 'Call now'}</button>
      {item.call && <span role="status">Cheppu call: {item.call.status.replace('_', ' ')}{item.call.outcome && `, ${item.call.outcome.replaceAll('_', ' ')}`}</span>}
    </div>
    <form onSubmit={save}>
      <div className="adm-row"><label className="adm-field">Status<select value={status} onChange={(event) => setStatus(event.target.value)}>{CALLBACK_STATUS.map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label>
        <label className="adm-field adm-grow">Follow-up or resolution note<textarea rows={2} maxLength={1000} value={note} onChange={(event) => setNote(event.target.value)} /></label></div>
      <div className="adm-row"><button className="adm-primary" disabled={!!task.busy}>Save callback update</button><Status {...task} /></div>
    </form>
    {item.by_email && <small>{item.by_email === 'automatic' ? 'Queued for a call automatically' : `Last updated by ${item.by_email}`}</small>}
  </article>;
}

function Callbacks() {
  const [status, setStatus] = useState('pending'), [page, setPage] = useState(1), [data, setData] = useState(null);
  const [version, setVersion] = useState(0);
  const [error, setError] = useState('');
  useEffect(() => {
    let active = true;
    setData(null); setError('');
    api(`/callbacks?${new URLSearchParams({ ...(status ? { status } : {}), page, size: 20 })}`)
      .then((result) => { if (active) setData(result); })
      .catch((failure) => { if (active) setError(failure.message); });
    return () => { active = false; };
  }, [status, page, version]);
  return <>
    <div className="adm-toolbar"><h2>Callback requests</h2><label>Status <select value={status} onChange={(event) => { setStatus(event.target.value); setPage(1); }}><option value="">All</option>{CALLBACK_STATUS.map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label><button onClick={() => setVersion((value) => value + 1)}>Refresh</button></div>
    <p className="adm-msg">Citizens asked the support team to call about these issues. Each new request is queued for a call the moment it arrives, and Cheppu phones them between 9 am and 8 pm, ahead of the campaign calls. A request left under Waiting for a call was not queued, because calling is not set up or the person asked not to be called: press Call now, or use the number to call yourself. Record what happened.</p>
    <Status busy={!data && !error ? 'Loading callback requests…' : ''} err={error} />
    {data?.items.map((item) => <Callback key={`${item.id}-${item.updated}`} item={item} onSaved={() => setVersion((value) => value + 1)} />)}
    {data && !data.items.length && <Empty title="No callback requests here">New website requests are queued at once and appear under In progress.</Empty>}
    {data && <Pager page={page} size={data.size} total={data.total} onPage={setPage} />}
  </>;
}

function Numbers() {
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
    ['Waiting for answer', fmt(s.unanswered.length), 'answer below'],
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
      <Unanswered rows={s.unanswered} onDone={load} />
    </>
  );
}
