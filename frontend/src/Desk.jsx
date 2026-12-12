import { useEffect, useRef, useState } from 'react';
import { api, json, openPdf, useTask, Status } from './Admin.jsx';
import Avatar from './components/Avatar.jsx';

// Front desk: today's token queue, citizen lookup, alerts, and spoken commands (resolve -> read back -> yes).
const D = '/api/desk';
const STATUS_TONE = { waiting: 'warning', called: 'good', served: 'neutral', no_show: 'critical' };
const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
const label = (s) => s.replace('_', '-');
const wait = (m) => (m < 1 ? 'just now' : m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${m % 60} min`);
const EXAMPLES = ['call next', 'A-7 served', 'A-7 no-show', 'send A-7 to Tahsildar', 'new token for Ramulu 9876543210', 'find 9876543210'];
// The number staff read out to the citizen, big enough to read across the counter.
const NewToken = ({ t }) => t && <p role="status" style={{ margin: 0, fontSize: 20 }}>Token <b style={{ fontSize: 32, color: 'var(--brand)' }}>{t.token}</b> {t.name || t.mobile || ''}{t.office ? ` · ${t.office}` : ''}</p>;

const YES = /^(yes|yeah|yep|ok|okay|confirm|sure|do it|haan|ha|avunu)$/;
const NO = /^(no|nope|cancel|stop|leave it|nahi|vaddu)$/;

function VoiceBar({ selected, onNavigate, onChanged }) {
  const [text, setText] = useState('');
  const [res, setResState] = useState(null);
  const [done, setDone] = useState('');
  const [made, setMade] = useState(null);
  const [listening, setListening] = useState(false);
  const key = useRef('');
  const pending = useRef(null); // the read-back awaiting an answer; a ref, so a speech callback from an older render sees it
  const task = useTask();
  const setRes = (r) => { pending.current = r; setResState(r); };

  const resolve = (transcript) => task.run('Understanding…', async () => {
    setDone(''); setMade(null);
    const r = await api(`${D}/voice/resolve`, json('POST', { transcript, context: selected ? { token: selected } : undefined }));
    key.current = crypto.randomUUID();
    if (r.nextAction === 'navigate') { onNavigate(r.target); setRes(null); } else setRes(r);
    setText(''); // the box is free for the answer ("yes", "A-3") or the next command
    return r;
  });
  const confirm = (pick) => task.run('Saving…', async () => {
    const out = await api(`${D}/voice/${pending.current.resolutionId}/confirm`, {
      ...json('POST', { selectedEntityId: pick ?? null }), headers: { 'Content-Type': 'application/json', 'Idempotency-Key': key.current },
    });
    setDone(out.message); setMade(out.intent === 'walk_in' ? out.result : null); setRes(null); setText(''); onChanged();
  });
  // An open read-back is answered by "yes" / "no", or by the token number when asked which one; anything else is a new command.
  const heard = async (said, byVoice) => {
    const p = pending.current;
    const t = said.toLowerCase().replace(/[.,!?]/g, '').trim();
    if (p?.nextAction === 'confirm' && YES.test(t)) return confirm();
    if (p && NO.test(t)) { setRes(null); setText(''); return; }
    const n = t.match(/(\d{1,4})$/)?.[1];
    const pick = n && p?.candidates?.find((c) => c.id === `A-${n.padStart(2, '0')}`);
    if (p?.nextAction === 'disambiguate' && pick) return confirm(pick.id);
    const r = await resolve(said);
    if (byVoice && ['confirm', 'disambiguate'].includes(r?.nextAction)) listen(); // hands-free: wait for the answer
  };
  function listen() {
    const rec = new SR();
    rec.lang = 'en-IN';
    rec.onresult = (e) => { const t = e.results[0][0].transcript; setText(t); heard(t, true); };
    rec.onend = () => setListening(false);
    rec.onerror = (e) => { if (e.error !== 'no-speech') task.run('', () => Promise.reject(new Error(`Microphone: ${e.error}`))); };
    setListening(true); rec.start();
  }

  return (
    <div className="adm-card">
      <form className="adm-row" onSubmit={(e) => { e.preventDefault(); if (text.trim()) heard(text.trim(), false); }}>
        {SR && <button type="button" className={listening ? 'adm-primary' : ''} onClick={listen} disabled={listening} aria-label="Speak a command">{listening ? 'Listening…' : '🎤 Speak'}</button>}
        <input className="adm-grow" value={text} onChange={(e) => setText(e.target.value)} placeholder={res?.nextAction === 'confirm' ? 'Say or type: yes / no' : res?.nextAction === 'disambiguate' ? 'Say or type the token, e.g. A-3' : 'Say or type: "call next", "A-7 served", "send A-7 to Tahsildar"'} aria-label="Desk command" />
        <button className="adm-primary">Go</button>
        <Status {...task} />
      </form>
      {made ? <NewToken t={made} /> : done && <p className="adm-msg" role="status">{done}</p>}
      {!res && !done && <div className="adm-row"><span className="adm-msg">Try:</span>{EXAMPLES.map((x) => <button key={x} type="button" onClick={() => setText(x)}>{x}</button>)}</div>}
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

// Live talking assistant (LiveKit + Simli face). The agent runs the same resolve -> confirm commands and
// tells this page over the "desk" data topic when to switch screens or reload the queue.
// No Simli keys: no video arrives, and the free drawn Avatar lip-syncs to the agent's voice instead.
function AvatarCall({ onNavigate, onChanged }) {
  const [room, setRoom] = useState(null);
  const [msg, setMsg] = useState('');
  const [face, setFace] = useState(false); // true once Simli's video arrives
  const [talking, setTalking] = useState(false);
  const video = useRef(null);
  const sound = useRef(null);
  const speech = useRef({ boundaryAt: 0, level: 0 });
  const task = useTask();
  useEffect(() => () => { room?.disconnect(); speech.current.ctx?.close(); }, [room]);
  const start = () => task.run('Connecting…', async () => {
    const [{ url, token }, { Room, RoomEvent, Track }] = await Promise.all([
      api(`${D}/avatar/token`, json('POST', {})), import('livekit-client')]); // SDK loads only when a call starts
    const r = new Room();
    r.on(RoomEvent.TrackSubscribed, (t) => {
      if (t.kind === Track.Kind.Video) { t.attach(video.current); setFace(true); }
      else {
        sound.current.appendChild(t.attach());
        const ctx = (speech.current.ctx ||= new AudioContext()); // analyser only reads the voice; the <audio> plays it
        const an = ctx.createAnalyser(); an.fftSize = 512;
        ctx.createMediaStreamSource(new MediaStream([t.mediaStreamTrack])).connect(an);
        speech.current.analyser = an;
      }
    });
    r.on(RoomEvent.ActiveSpeakersChanged, (who) => setTalking(who.some((p) => p !== r.localParticipant)));
    r.on(RoomEvent.TrackUnsubscribed, (t) => t.detach().forEach((el) => el !== video.current && el.remove()));
    r.on(RoomEvent.DataReceived, (data, _p, _k, topic) => {
      if (topic !== 'desk') return;
      const m = JSON.parse(new TextDecoder().decode(data));
      if (m.type === 'navigate') onNavigate(m.target); else { setMsg(m.message); onChanged(); }
    });
    r.on(RoomEvent.Disconnected, () => { setRoom(null); setFace(false); });
    await r.connect(url, token);
    await r.startAudio();
    await r.localParticipant.setMicrophoneEnabled(true);
    setRoom(r); setMsg('');
  });
  return (
    <div className="adm-card">
      <div className="adm-row">
        <h3>Talk to Cheppu</h3>
        {room ? <button onClick={() => room.disconnect()}>End call</button>
          : <button className="adm-primary" onClick={start} disabled={!!task.busy}>🎥 Start</button>}
        <Status {...task} />
      </div>
      <video ref={video} autoPlay playsInline muted hidden={!face} style={{ width: '100%', maxWidth: 360, borderRadius: 12, background: '#000' }} />
      {room && !face && <div style={{ height: 220 }}><Avatar status={talking ? 'speaking' : 'listening'} speech={speech.current} /></div>}
      <div ref={sound} hidden />
      {room && <p className="adm-msg">{msg || 'Say "call next", "A-7 served" or "send A-7 to Tahsildar". Say yes to confirm.'}</p>}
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
              <td>{wait(r.waitMinutes)}</td>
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
  const [made, setMade] = useState(null);
  const task = useTask();
  const submit = (e) => {
    e.preventDefault();
    task.run('Adding…', async () => {
      setMade(await api(`${D}/queue/walk-in`, json('POST', { name: f.name.trim() || null, mobile: f.mobile.trim() || null })));
      setF({ name: '', mobile: '' }); reload();
    });
  };
  return (
    <form className="adm-card" onSubmit={submit}>
      <div className="adm-row">
      <h3>Walk-in</h3>
      <input placeholder="Name" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} aria-label="Name" />
      <input placeholder="Mobile (10 digits)" value={f.mobile} onChange={(e) => setF({ ...f, mobile: e.target.value.replace(/\D/g, '').slice(-10) })} inputMode="tel" pattern="[6-9][0-9]{9}" title="10-digit mobile number starting with 6-9" aria-label="Mobile" />
      <button className="adm-primary">Give token</button>
      <Status {...task} />
      </div>
      <NewToken t={made} />
    </form>
  );
}

function Citizen({ mobile, setMobile, reload }) {
  const [c, setC] = useState(null);
  const task = useTask();
  const load = (m) => task.run('Loading…', async () => setC(await api(`${D}/citizens/${m}`)));
  useEffect(() => { if (mobile) load(mobile); }, [mobile]);
  const [made, setMade] = useState(null);
  const token = (key) => task.run('Adding…', async () => { setMade(await api(`${D}/queue/walk-in`, json('POST', { submission_key: key }))); reload(); load(mobile); });
  return (
    <div className="adm-card">
      <form className="adm-row" onSubmit={(e) => { e.preventDefault(); setMobile(e.target.m.value.trim()); }}>
        <h3>Citizen</h3>
        <input name="m" defaultValue={mobile} key={mobile} placeholder="10-digit mobile" inputMode="tel" aria-label="Citizen mobile" />
        <button className="adm-primary">Find</button>
        <Status {...task} />
      </form>
      <NewToken t={made} />
      {c && <>
        <p>Household: {c.members.map((m) => m.name).join(', ') || 'none saved'} · Tokens today: {c.tokens.map((t) => `${t.token} (${label(t.status)})`).join(', ') || 'none'}</p>
        <table className="adm-table">
          <tbody>
            {c.submissions.map((s) => (
              <tr key={s.id}>
                <td>{new Date(s.created_at).toLocaleString()}</td><td>{s.title}</td><td>{s.office}</td>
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
      <AvatarCall onNavigate={navigate} onChanged={reload} />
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
