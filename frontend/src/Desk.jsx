import { useEffect, useRef, useState } from 'react';
import { api, json, label, openPdf, REASONS, STANDING, Status, useTask } from './Admin.jsx';
import { Drawer, Empty, PageHead, Search, Tabs } from './AdminUi.jsx';
import Avatar from './components/Avatar.jsx';
import './desk.css';

// Front desk: run the day from one screen. Queue, walk-ins, spoken commands, alerts and citizen look-up (resolve -> read back -> yes).
const D = '/api/desk';
const TONE = { waiting: 'warning', called: 'good', served: 'neutral', no_show: 'critical' };
const LONG_WAIT = 30; // minutes; same limit as the backend's long-wait alert
const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
const wait = (m) => (m < 1 ? 'just now' : m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${m % 60} min`);
const EXAMPLES = ['call next', 'A-7 served', 'send A-7 to Tahsildar', 'find 9876543210'];
const TABS = { waiting: ['Waiting', ['waiting']], called: ['Called', ['called']], done: ['Done', ['served', 'no_show']], all: ['All', null] };
const squash = (s) => String(s || '').toLowerCase().replace(/[\s-]/g, '');
const NONE = { items: [], counts: {}, offices: [] };
// The number staff read out to the citizen, big enough to read across the counter.
const NewToken = ({ t }) => t && <p role="status" className="desk-new">Token <b>{t.token}</b> {t.name || t.mobile || ''}{t.office ? ` · ${t.office}` : ''}</p>;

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

  const ask = res?.nextAction;
  return (
    <section className="adm-card" aria-labelledby="desk-voice">
      <h3 id="desk-voice">Voice command</h3>
      <form className="adm-stack" onSubmit={(e) => { e.preventDefault(); if (text.trim()) heard(text.trim(), false); }}>
        <label className="adm-field">{ask === 'confirm' ? 'Your answer: yes or no' : ask === 'disambiguate' ? 'Which token? e.g. A-3' : 'Say or type a command'}
          <input value={text} onChange={(e) => setText(e.target.value)} placeholder='"call next", "A-7 served"' /></label>
        <div className="adm-row">
          {SR && <button type="button" className={listening ? 'adm-primary' : ''} onClick={listen} disabled={listening}>{listening ? 'Listening…' : 'Speak'}</button>}
          <button className="adm-primary">Run</button>
          <Status {...task} />
        </div>
      </form>
      <div aria-live="polite">{made ? <NewToken t={made} /> : done && <p className="adm-msg">{done}</p>}</div>
      {!res && !done && <div className="adm-row"><span className="adm-msg">Try:</span>{EXAMPLES.map((x) => <button key={x} type="button" onClick={() => setText(x)}>{x}</button>)}</div>}
      {ask === 'confirm' && (
        <div className="adm-row" role="alert">
          <b>{res.readBack.summary}?</b>
          <button className="adm-primary" onClick={() => confirm()}>Yes</button>
          <button onClick={() => setRes(null)}>No</button>
        </div>
      )}
      {ask === 'disambiguate' && (
        <div className="adm-row" role="alert">
          <b>{res.prompt}</b>
          {res.candidates.map((c) => <button key={c.id} onClick={() => confirm(c.id)}>{c.label}</button>)}
          <button onClick={() => setRes(null)}>Cancel</button>
        </div>
      )}
      {ask === 'reject' && (
        <div className="adm-row">
          <span className="adm-msg">Did not catch that. Try:</span>
          {res.suggestions.map((s) => <button key={s} onClick={() => { setText(s); resolve(s); }}>{s}</button>)}
        </div>
      )}
    </section>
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
  // The video element stays mounted (hidden) so a call can attach to it; until a call starts this is one short row.
  return (
    <section className="adm-card" aria-labelledby="desk-call">
      <div className="adm-row">
        <h3 id="desk-call" className="adm-grow">Talk to Cheppu</h3>
        {room ? <button onClick={() => room.disconnect()}>End call</button>
          : <button onClick={start} disabled={!!task.busy}>Start a call</button>}
      </div>
      <Status {...task} />
      <video ref={video} className="desk-video" autoPlay playsInline muted hidden={!face} aria-label="Cheppu assistant" />
      {room && !face && <div className="desk-face"><Avatar status={talking ? 'speaking' : 'listening'} speech={speech.current} /></div>}
      <div ref={sound} hidden />
      {room && <p className="adm-msg" aria-live="polite">{msg || 'Say "call next", "A-7 served" or "send A-7 to Tahsildar". Say yes to confirm.'}</p>}
    </section>
  );
}

// Hand a token to another office; the choice is the action, so there is no extra button.
function SendTo({ r, offices, act }) {
  return (
    <select aria-label={`Send ${r.token} to another office`} value="" onChange={(e) => e.target.value && act(r.token, 'handoff', { office: e.target.value }, `${r.token} sent to ${e.target.value}`)}>
      <option value="">Send to…</option>
      {offices.filter((o) => o !== r.office).map((o) => <option key={o}>{o}</option>)}
    </select>
  );
}

function NowServing({ cur, called, offices, waiting, act, callNext, open }) {
  return (
    <section className="adm-card desk-now" aria-labelledby="desk-now">
      <h3 id="desk-now">Now serving</h3>
      {cur ? (
        <div className="desk-now-body">
          <span className="desk-token" aria-label={`Token ${cur.token}`}>{cur.token}</span>
          <div className="desk-who">
            <b>{cur.name || cur.mobile || 'No name given'}</b>
            <span>{cur.title || 'No service chosen'}{cur.office ? ` · ${cur.office}` : ''}</span>
            <span className="adm-msg">{cur.waitMinutes < 1 ? 'Just arrived' : `Here for ${wait(cur.waitMinutes)}`}{called > 1 ? ` · ${called - 1} more called, see the Called tab` : ''}</span>
          </div>
          <div className="adm-row">
            <button onClick={() => act(cur.token, 'status', { status: 'served' }, `${cur.token} served`)}>Served</button>
            <button onClick={() => act(cur.token, 'status', { status: 'no_show' }, `${cur.token} did not show`)}>No show</button>
            <SendTo r={cur} offices={offices} act={act} />
            {cur.mobile && <button onClick={() => open(cur.mobile)}>Profile</button>}
          </div>
        </div>
      ) : <p className="adm-msg">Nobody is being served. Call the next person when the counter is free.</p>}
      <button className="adm-primary desk-next" onClick={callNext}>Call next{waiting ? ` (${waiting} waiting)` : ''}</button>
    </section>
  );
}

function Queue({ q, act, open }) {
  const [tab, setTab] = useState('waiting');
  const [find, setFind] = useState('');
  const [office, setOffice] = useState('');
  const n = (ss) => q.items.filter((r) => ss.includes(r.status)).length;
  const query = squash(find).replace(/^\+?91(?=\d{10}$)/, '');
  const hay = (r) => squash(`${r.token} a${+r.token.slice(2)} ${r.name} ${r.mobile}`);
  const rows = q.items.filter((r) => (!TABS[tab][1] || TABS[tab][1].includes(r.status)) && (!office || r.office === office) && (!query || hay(r).includes(query)));
  const filtered = !!(query || office);
  const showStatus = tab === 'done' || tab === 'all';
  return (
    <section className="adm-card adm-scroll" aria-labelledby="desk-queue">
      <h3 id="desk-queue">Queue</h3>
      <Tabs label="Queue status" value={tab} onChange={setTab}
        items={Object.entries(TABS).map(([id, [text, ss]]) => [id, text, ss ? n(ss) : q.items.length])} />
      <div className="desk-filters">
        <Search value={find} onChange={setFind} placeholder="Find by token, name or mobile" />
        <select aria-label="Office" value={office} onChange={(e) => setOffice(e.target.value)}>
          <option value="">All offices</option>
          {q.offices.map((o) => <option key={o}>{o}</option>)}
        </select>
      </div>
      {rows.length > 0 && (
        <table className="adm-table">
          <caption className="sr-only">{TABS[tab][0]} tokens</caption>
          <thead><tr><th>Token</th><th>Person</th><th>Service</th><th>Office</th><th>Wait</th><th>Actions</th></tr></thead>
          <tbody>
            {rows.map((r) => {
              const long = r.status === 'waiting' && r.waitMinutes >= LONG_WAIT;
              return (
                <tr key={r.token} className={long ? 'desk-long' : undefined}>
                  <td><b>{r.token}</b>{r.position && <small> #{r.position}</small>}
                    {showStatus && <><br /><span className={`adm-pill st-${TONE[r.status]}`}>{label(r.status)}</span></>}</td>
                  <td>{r.mobile ? <button type="button" className="desk-person" onClick={() => open(r.mobile)}>{r.name || r.mobile}</button> : (r.name || 'No name')}
                    {r.name && r.mobile && <><br /><small className="adm-msg">{r.mobile}</small></>}</td>
                  <td>{r.title || '–'}</td>
                  <td>{r.office || '–'}</td>
                  <td>{long ? <b>{wait(r.waitMinutes)}</b> : wait(r.waitMinutes)}{long && <><br /><span className="adm-pill st-critical">Long wait</span></>}</td>
                  <td><div className="desk-act">
                    {r.status === 'waiting' && <button onClick={() => act(r.token, 'status', { status: 'called' }, `${r.token} called`)} aria-label={`Call ${r.token}`}>Call</button>}
                    {['waiting', 'called'].includes(r.status) && <>
                      <button onClick={() => act(r.token, 'status', { status: 'served' }, `${r.token} served`)} aria-label={`${r.token} served`}>Served</button>
                      <button onClick={() => act(r.token, 'status', { status: 'no_show' }, `${r.token} did not show`)} aria-label={`${r.token} no show`}>No show</button>
                      <SendTo r={r} offices={q.offices} act={act} />
                    </>}
                    {r.status === 'no_show' && <button onClick={() => act(r.token, 'status', { status: 'waiting' }, `${r.token} back in the queue`)} aria-label={`Put ${r.token} back in the queue`}>Re-queue</button>}
                  </div></td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
      {!rows.length && (filtered ? <Empty title="No one matches">Clear the search or the office filter to see everyone.</Empty>
        : <Empty title={tab === 'waiting' ? 'Nobody is waiting' : tab === 'called' ? 'Nobody is called' : 'Nothing here yet'}>{q.items.length ? '' : 'No tokens have been given today.'}</Empty>)}
    </section>
  );
}

function WalkIn({ reload, say }) {
  const [f, setF] = useState({ name: '', mobile: '' });
  const [made, setMade] = useState(null);
  const task = useTask();
  const submit = (e) => {
    e.preventDefault();
    task.run('Adding…', async () => {
      const t = await api(`${D}/queue/walk-in`, json('POST', { name: f.name.trim() || null, mobile: f.mobile.trim() || null }));
      setMade(t); say(`Token ${t.token} given`); setF({ name: '', mobile: '' }); reload();
    });
  };
  return (
    <form className="adm-card" onSubmit={submit} aria-labelledby="desk-walk">
      <h3 id="desk-walk">Add a walk-in</h3>
      <label className="adm-field">Name<input value={f.name} maxLength={80} autoComplete="off" onChange={(e) => setF({ ...f, name: e.target.value })} /></label>
      <label className="adm-field">Mobile (10 digits)<input value={f.mobile} inputMode="tel" autoComplete="off" pattern="[6-9][0-9]{9}" title="10-digit mobile number starting with 6-9"
        onChange={(e) => setF({ ...f, mobile: e.target.value.replace(/\D/g, '').slice(-10) })} /></label>
      <div className="adm-row"><button className="adm-primary" disabled={!!task.busy}>Give token</button><Status {...task} /></div>
      <NewToken t={made} />
    </form>
  );
}

function Lookup({ open }) {
  const [m, setM] = useState('');
  return (
    <form className="adm-card" aria-labelledby="desk-find" onSubmit={(e) => { e.preventDefault(); open(m); }}>
      <h3 id="desk-find">Find a citizen</h3>
      <label className="adm-field">Mobile (10 digits)<input value={m} inputMode="tel" required pattern="[6-9][0-9]{9}" title="10-digit mobile number starting with 6-9"
        onChange={(e) => setM(e.target.value.replace(/\D/g, '').slice(-10))} /></label>
      <div className="adm-row"><button className="adm-primary">Open profile</button></div>
    </form>
  );
}

function Alerts({ items, open }) {
  return (
    <section className="adm-card" id="desk-alerts" tabIndex={-1} aria-labelledby="desk-alerts-h">
      <h3 id="desk-alerts-h">Alerts ({items.length})</h3>
      {items.map((a, i) => (
        <div key={i} className="desk-alert">
          <span className={`adm-pill st-${a.kind === 'long_wait' ? 'warning' : 'critical'}`}>{a.kind.replace('_', ' ')}</span>
          <span>{a.message}</span>
          {a.mobile && <button type="button" onClick={() => open(a.mobile)}>Open profile</button>}
        </div>
      ))}
      {!items.length && <p className="adm-msg">Nothing needs attention.</p>}
    </section>
  );
}

// A citizen's profile in the side panel: today's tokens, each person's eligibility per service, and their letters.
function Profile({ mobile, reload, say }) {
  const [c, setC] = useState(null);
  const [h, setH] = useState(null);
  const [made, setMade] = useState(null);
  const task = useTask();
  const fetchAll = async () => {
    const [desk, house] = await Promise.all([api(`${D}/citizens/${mobile}`), api(`/households/${mobile}`)]);
    setC(desk); setH(house);
  };
  useEffect(() => { task.run('Loading…', fetchAll); }, [mobile]); // eslint-disable-line react-hooks/exhaustive-deps
  const give = (body) => task.run('Adding…', async () => {
    const t = await api(`${D}/queue/walk-in`, json('POST', body));
    setMade(t); say(`Token ${t.token} given`); reload(); await fetchAll();
  });
  return (
    <>
      <Status {...task} />
      <NewToken t={made} />
      {c && <>
        <div className="adm-row">
          <b>Tokens today:</b>
          {c.tokens.map((t) => <span key={t.token} className={`adm-pill st-${TONE[t.status]}`}>{t.token} {label(t.status)}</span>)}
          {!c.tokens.length && <span className="adm-msg">none</span>}
          <button className="adm-primary" disabled={!!task.busy} onClick={() => give({ mobile, name: h?.members.length === 1 ? h.members[0].name : undefined })}>Give a new token</button>
        </div>
        <h4>People on this number</h4>
        {h?.members.map((m) => (
          <div key={m.id} className="adm-stack">
            <b>{m.name}</b>
            {!m.eligibility.length && <p className="adm-msg">No applications yet.</p>}
            {m.eligibility.map((e) => (
              <div key={e.request_type} className="adm-elig">
                <span className={`adm-pill st-${STANDING[e.standing]}`}>{e.standing}</span> <b>{e.title}</b>
                <small> · {e.tries} application{e.tries > 1 ? 's' : ''}, last {new Date(e.applied).toLocaleDateString()}</small>
                {e.standing === 'rejected' && <p className="adm-msg">{REASONS[e.reason] || 'No reason recorded'}{e.missing_docs.length > 0 && `: needs ${e.missing_docs.join(', ')}`}</p>}
              </div>
            ))}
          </div>
        ))}
        {!h?.members.length && <p className="adm-msg">Nobody saved on this number yet.</p>}
        <h4>Letters</h4>
        {c.submissions.length > 0 && (
          <table className="adm-table">
            <tbody>{c.submissions.map((s) => (
              <tr key={s.id}>
                <td>{new Date(s.created_at).toLocaleDateString()}</td><td>{s.title}</td><td>{s.office}</td>
                <td><div className="desk-act">
                  <button onClick={() => task.run('Opening…', () => openPdf(`/submissions/${encodeURIComponent(s.id)}/pdf`))} aria-label={`Open letter ${s.title}`}>Letter</button>
                  <button onClick={() => give({ submission_key: s.id })} aria-label={`Give a token for ${s.title}`}>Give token</button>
                </div></td>
              </tr>
            ))}</tbody>
          </table>
        )}
        {!c.submissions.length && <p className="adm-msg">No letters for this number.</p>}
      </>}
    </>
  );
}

export default function Desk() {
  const [q, setQ] = useState(null); // the last queue that loaded; kept when a refresh fails
  const [alerts, setAlerts] = useState([]);
  const [loadErr, setLoadErr] = useState('');
  const [at, setAt] = useState(null);
  const [serving, setServing] = useState(null);
  const [mobile, setMobile] = useState('');
  const [said, setSaid] = useState('');
  const task = useTask();
  const seq = useRef(0);

  // A slow answer must not overwrite a newer one, and a failure must not blank the screen.
  const load = async () => {
    const n = ++seq.current;
    try {
      const [queue, al] = await Promise.all([api(`${D}/queue`), api(`${D}/alerts`).catch(() => null)]);
      if (n !== seq.current) return;
      setQ(queue); if (al) setAlerts(al); setLoadErr(''); setAt(new Date());
    } catch (e) { if (n === seq.current) setLoadErr(e.message); }
  };
  useEffect(() => {
    load();
    const tick = () => { if (!document.hidden) load(); }; // other desks change the queue too; a hidden tab waits
    const id = setInterval(tick, 15000);
    document.addEventListener('visibilitychange', tick);
    return () => { clearInterval(id); document.removeEventListener('visibilitychange', tick); };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const act = (token, path, body, msg) => task.run('Saving…', async () => {
    await api(`${D}/queue/${token}/${path}`, json('POST', body));
    setSaid(msg); await load();
  });
  const callNext = () => task.run('Calling…', async () => {
    const r = await api(`${D}/queue/call-next`, json('POST', {}));
    setServing(r.token); setSaid(`Called ${r.token} ${r.name || r.mobile || ''}`); await load();
  });
  const navigate = (t) => {
    if (t.mobile) setMobile(t.mobile);
    else if (t.screen === 'alerts') { const el = document.getElementById('desk-alerts'); el?.scrollIntoView(); el?.focus(); }
  };

  const data = q || NONE;
  const called = data.items.filter((r) => r.status === 'called');
  const cur = called.find((r) => r.token === serving) || called[0];
  const longest = Math.max(-1, ...data.items.filter((r) => r.status === 'waiting').map((r) => r.waitMinutes));
  const day = new Date(`${data.day || new Date().toLocaleDateString('en-CA')}T00:00`).toLocaleDateString(undefined, { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' });
  const strip = [['Waiting', data.counts.waiting ?? 0], ['Being served', data.counts.called ?? 0], ['Done today', data.counts.served ?? 0],
    ['No show', data.counts.no_show ?? 0], ['Longest wait', longest < 0 ? '–' : wait(longest)]];

  return (
    <>
      <PageHead title="Front desk" sub={day}>
        {at && <span className="adm-msg">Updated {at.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}</span>}
        <button type="button" onClick={load}>Refresh</button>
        <Status {...task} />
      </PageHead>
      <p className="sr-only" aria-live="polite">{said}</p>
      {loadErr && <p className="desk-banner" role="alert">Could not refresh: {loadErr}. {at ? `Showing the list from ${at.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}.` : 'Nothing has loaded yet.'}</p>}
      <div className="desk-strip" role="group" aria-label="Today at a glance">
        {strip.map(([name, v]) => <div key={name} className="adm-tile"><span>{name}</span><b>{v}</b></div>)}
      </div>
      <div className="desk-grid">
        <div className="desk-main">
          <NowServing cur={cur} called={called.length} offices={data.offices} waiting={data.counts.waiting} act={act} callNext={callNext} open={setMobile} />
          {q ? <Queue q={q} act={act} open={setMobile} /> : <Empty title="Loading the queue…" />}
        </div>
        <aside className="desk-side" aria-label="Desk tools">
          <WalkIn reload={load} say={setSaid} />
          <VoiceBar selected={cur?.token} onNavigate={navigate} onChanged={load} />
          <Alerts items={alerts} open={setMobile} />
          <Lookup open={setMobile} />
          <AvatarCall onNavigate={navigate} onChanged={load} />
        </aside>
      </div>
      {mobile && <Drawer title={`Citizen ${mobile}`} onClose={() => setMobile('')}><Profile key={mobile} mobile={mobile} reload={load} say={setSaid} /></Drawer>}
    </>
  );
}
