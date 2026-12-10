import { useEffect, useRef, useState } from 'react';
import { api, json, openPdf, useTask, Status } from './Admin.jsx';

// Front desk: today's token queue, citizen lookup, alerts, and spoken commands (resolve -> read back -> yes).
const D = '/api/desk';
const STATUS_TONE = { waiting: 'warning', called: 'good', served: 'neutral', no_show: 'critical' };
const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
const label = (s) => s.replace('_', '-');

function VoiceBar({ selected, onNavigate, onChanged }) {
  const [text, setText] = useState('');
  const [res, setRes] = useState(null);
  const [done, setDone] = useState('');
  const [listening, setListening] = useState(false);
  const key = useRef('');
  const task = useTask();

  const resolve = (transcript) => task.run('Understanding…', async () => {
    setDone('');
    const r = await api(`${D}/voice/resolve`, json('POST', { transcript, context: selected ? { token: selected } : undefined }));
    key.current = crypto.randomUUID();
    if (r.nextAction === 'navigate') { onNavigate(r.target); setRes(null); setText(''); } else setRes(r);
  });
  const confirm = (pick) => task.run('Saving…', async () => {
    const out = await api(`${D}/voice/${res.resolutionId}/confirm`, {
      ...json('POST', { selectedEntityId: pick ?? null }), headers: { 'Content-Type': 'application/json', 'Idempotency-Key': key.current },
    });
    setDone(out.message); setRes(null); setText(''); onChanged();
  });
  const listen = () => {
    const rec = new SR();
    rec.lang = 'en-IN';
    rec.onresult = (e) => { const t = e.results[0][0].transcript; setText(t); resolve(t); };
    rec.onend = () => setListening(false);
    rec.onerror = (e) => task.run('', () => Promise.reject(new Error(`Microphone: ${e.error}`)));
    setListening(true); rec.start();
  };

  return (
    <div className="adm-card">
      <form className="adm-row" onSubmit={(e) => { e.preventDefault(); if (text.trim()) resolve(text.trim()); }}>
        {SR && <button type="button" className={listening ? 'adm-primary' : ''} onClick={listen} disabled={listening} aria-label="Speak a command">{listening ? 'Listening…' : '🎤 Speak'}</button>}
        <input className="adm-grow" value={text} onChange={(e) => setText(e.target.value)} placeholder={'Say or type: "call next", "A-7 served", "send A-7 to Tahsildar"'} aria-label="Desk command" />
        <button className="adm-primary">Go</button>
        <Status {...task} />
      </form>
      {done && <p className="adm-msg" role="status">{done}</p>}
      {res?.nextAction === 'confirm' && (
        <div className="adm-row" role="alert">
          <b>{res.readBack.summary}?</b>
          <button className="adm-primary" onClick={() => confirm()}>Yes</button>
          <button onClick={() => setRes(null)}>No</button>
        </div>
      )}
      {res?.nextAction === 'disambiguate' && (
        <div className="adm-row" role="alert">
          <b>{res.prompt}</b>
          {res.candidates.map((c) => <button key={c.id} onClick={() => confirm(c.id)}>{c.label}</button>)}
          <button onClick={() => setRes(null)}>Cancel</button>
        </div>
      )}
      {res?.nextAction === 'reject' && (
        <div className="adm-row">
          <span className="adm-msg">Didn't catch that. Try:</span>
          {res.suggestions.map((s) => <button key={s} onClick={() => { setText(s); resolve(s); }}>{s}</button>)}
        </div>
      )}
    </div>
  );
}

function Queue({ q, selected, setSelected, reload }) {
  const task = useTask();
  const act = (token, path, body) => task.run('Saving…', async () => { await api(`${D}/queue/${token}/${path}`, json('POST', body)); reload(); });
  return (
    <div className="adm-card adm-scroll">
      <div className="adm-row">
        <h3>Queue</h3>
        <button className="adm-primary" onClick={() => task.run('Calling…', async () => { await api(`${D}/queue/call-next`, json('POST', {})); reload(); })}>Call next</button>
        <Status {...task} />
      </div>
      <table className="adm-table">
        <thead><tr><th>Token</th><th>Citizen</th><th>Form</th><th>Office</th><th>Status</th><th>Wait</th><th /></tr></thead>
        <tbody>
          {q.items.map((r) => (
            <tr key={r.token} aria-selected={selected === r.token} onClick={() => setSelected(r.token)} style={selected === r.token ? { background: 'var(--brand-soft)' } : undefined}>
              <td><b>{r.token}</b>{r.position && <small> #{r.position}</small>}</td>
              <td>{r.name || '–'}<br /><small>{r.mobile}</small></td>
              <td>{r.title || '–'}</td>
              <td>{r.office || '–'}</td>
              <td><span className={`adm-pill st-${STATUS_TONE[r.status]}`}>{label(r.status)}</span></td>
              <td>{r.waitMinutes} min</td>
              <td className="adm-row" onClick={(e) => e.stopPropagation()}>
                {r.status === 'waiting' && <button onClick={() => act(r.token, 'status', { status: 'called' })}>Call</button>}
                {['waiting', 'called'].includes(r.status) && <>
                  <button onClick={() => act(r.token, 'status', { status: 'served' })}>Served</button>
                  <button onClick={() => act(r.token, 'status', { status: 'no_show' })}>No-show</button>
                  <select aria-label={`Send ${r.token} to office`} value="" onChange={(e) => act(r.token, 'handoff', { office: e.target.value })}>
                    <option value="">Send to…</option>
                    {q.offices.filter((o) => o !== r.office).map((o) => <option key={o}>{o}</option>)}
                  </select>
                </>}
                {r.status === 'no_show' && <button onClick={() => act(r.token, 'status', { status: 'waiting' })}>Re-queue</button>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {!q.items.length && <p className="adm-msg">No tokens yet today.</p>}
    </div>
  );
}

function WalkIn({ reload }) {
  const [f, setF] = useState({ name: '', mobile: '' });
  const task = useTask();
  const submit = (e) => {
    e.preventDefault();
    task.run('Adding…', async () => {
      await api(`${D}/queue/walk-in`, json('POST', { name: f.name.trim() || null, mobile: f.mobile.trim() || null }));
      setF({ name: '', mobile: '' }); reload();
    });
  };
  return (
    <form className="adm-card" onSubmit={submit}>
      <div className="adm-row">
      <h3>Walk-in</h3>
      <input placeholder="Name" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} aria-label="Name" />
      <input placeholder="Mobile" value={f.mobile} onChange={(e) => setF({ ...f, mobile: e.target.value })} inputMode="tel" pattern="[6-9][0-9]{9}" aria-label="Mobile" />
      <button className="adm-primary">Give token</button>
      <Status {...task} />
      </div>
    </form>
  );
}

function Citizen({ mobile, setMobile, reload }) {
  const [c, setC] = useState(null);
  const task = useTask();
  const load = (m) => task.run('Loading…', async () => setC(await api(`${D}/citizens/${m}`)));
  useEffect(() => { if (mobile) load(mobile); }, [mobile]);
  const token = (key) => task.run('Adding…', async () => { await api(`${D}/queue/walk-in`, json('POST', { submission_key: key })); reload(); load(mobile); });
  return (
    <div className="adm-card">
      <form className="adm-row" onSubmit={(e) => { e.preventDefault(); setMobile(e.target.m.value.trim()); }}>
        <h3>Citizen</h3>
        <input name="m" defaultValue={mobile} key={mobile} placeholder="10-digit mobile" inputMode="tel" aria-label="Citizen mobile" />
        <button className="adm-primary">Find</button>
        <Status {...task} />
      </form>
      {c && <>
        <p>Household: {c.members.map((m) => m.name).join(', ') || 'none saved'} · Tokens today: {c.tokens.map((t) => `${t.token} (${label(t.status)})`).join(', ') || 'none'}</p>
        <table className="adm-table">
          <tbody>
            {c.submissions.map((s) => (
              <tr key={s.id}>
                <td>{new Date(s.created_at).toLocaleString()}</td><td>{s.request_type}</td><td>{s.office}</td>
                <td className="adm-row">
                  <button onClick={() => task.run('Opening…', () => openPdf(`/submissions/${encodeURIComponent(s.id)}/pdf`))}>PDF</button>
                  <button onClick={() => token(s.id)}>Give token</button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {!c.submissions.length && <p className="adm-msg">No letters for this number.</p>}
      </>}
    </div>
  );
}

function Alerts({ tick }) {
  const [items, setItems] = useState([]);
  const task = useTask();
  useEffect(() => { task.run('', async () => setItems(await api(`${D}/alerts`))); }, [tick]);
  return (
    <div className="adm-card">
      <h3>Alerts</h3><Status {...task} />
      {items.map((a, i) => <p key={i}><span className={`adm-pill st-${a.kind === 'long_wait' ? 'warning' : 'critical'}`}>{a.kind.replace('_', ' ')}</span> {a.message}</p>)}
      {!items.length && <p className="adm-msg">Nothing needs attention.</p>}
    </div>
  );
}

export default function Desk() {
  const [q, setQ] = useState({ items: [], counts: {}, offices: [] });
  const [tick, setTick] = useState(0);
  const [view, setView] = useState('queue');
  const [selected, setSelected] = useState(null);
  const [mobile, setMobile] = useState('');
  const task = useTask();
  const reload = () => setTick((t) => t + 1);

  useEffect(() => { task.run('', async () => setQ(await api(`${D}/queue`))); }, [tick]);
  useEffect(() => { const id = setInterval(reload, 15000); return () => clearInterval(id); }, []); // other desks change the queue too

  const navigate = (t) => { setView(t.screen); if (t.mobile) setMobile(t.mobile); };
  const tiles = [['waiting', 'Waiting'], ['called', 'Called'], ['served', 'Served'], ['no_show', 'No-show']];
  // One wrapper: .adm-main is a flex column, and a card with overflow (the queue table) would shrink to nothing in it.
  return (
    <div className="adm-card" style={{ background: 'none', border: 0, padding: 0, gap: 14 }}>
      <div className="adm-toolbar"><h2>Front desk</h2><span className="adm-msg">{q.day}</span><Status {...task} /></div>
      <div className="adm-tiles">
        {tiles.map(([k, l]) => <div key={k} className="adm-tile"><span>{l}</span><b>{q.counts[k] ?? 0}</b></div>)}
      </div>
      <VoiceBar selected={selected} onNavigate={navigate} onChanged={reload} />
      <div className="adm-row" role="tablist">
        {[['queue', 'Queue'], ['citizen', 'Citizen'], ['alerts', 'Alerts']].map(([id, l]) => (
          <button key={id} role="tab" aria-selected={view === id} className={view === id ? 'adm-primary' : ''} onClick={() => setView(id)}>{l}</button>
        ))}
      </div>
      {view === 'queue' && <><WalkIn reload={reload} /><Queue q={q} selected={selected} setSelected={setSelected} reload={reload} /></>}
      {view === 'citizen' && <Citizen mobile={mobile} setMobile={setMobile} reload={reload} />}
      {view === 'alerts' && <Alerts tick={tick} />}
    </div>
  );
}
