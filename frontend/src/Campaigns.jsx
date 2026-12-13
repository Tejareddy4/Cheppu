import { useEffect, useState } from 'react';
import { api, json, useTask, Status } from './Admin.jsx';
import { LANGS } from './languages.js';

const CALL_LANGS = LANGS.filter((l) => ['te-IN', 'hi-IN', 'en-IN'].includes(l.code)); // what the calling agent speaks; the server refuses others

// Outbound call campaigns: describe it, pick who to call from the citizens Cheppu knows, start, and watch each number. Numbers arrive masked from the server.
const TONE = { draft: 'neutral', running: 'good', paused: 'warning', done: 'neutral', queued: 'neutral', calling: 'warning', completed: 'good', no_answer: 'warning', failed: 'critical', opted_out: 'neutral' };
const label = (s) => s.replace('_', ' ');
const Pill = ({ s }) => <span className={`adm-pill st-${TONE[s] || 'neutral'}`}>{label(s)}</span>;
const Counts = ({ counts }) => (
  <span className="adm-row">{Object.entries(counts || {}).map(([s, n]) => <span key={s}><Pill s={s} /> {n}</span>)}</span>
);

function Banners({ ready, test_mode }) {
  return (
    <>
      {ready === false && <p className="adm-card adm-warn" role="status">Sarvam keys are not set, so calls will not be placed. You can still prepare campaigns; set the SARVAM_* variables and APP_URL, then restart.</p>}
      {test_mode && <p className="adm-card adm-warn" role="status">Test mode is on (VOICE_CALL_TO_OVERRIDE): every call and WhatsApp message goes to one test number, not to the citizens listed.</p>}
    </>
  );
}

const KINDS = [['intent', 'What they came for'], ['service', 'What they applied for'], ['standing', 'How their application stands'], ['village', 'Village']]; // backend audience group kinds, after "all"
const NOBODY = { groups: [], citizens: [] };
const people = (n) => `${n} ${n === 1 ? 'person' : 'people'}`;
const sent = (who) => ({ groups: who.groups, citizens: who.citizens.map((c) => c.id) });

// Who to call: whole groups, what people came for, or citizens picked one by one. who = {groups: [key], citizens: [{id, name, mobile}]}
function Audience({ who, setWho, onCount }) {
  const [groups, setGroups] = useState(null);
  const [q, setQ] = useState('');
  const [found, setFound] = useState([]);
  const [n, setN] = useState(null);
  const task = useTask();
  useEffect(() => { task.run('Loading groups…', async () => setGroups((await api('/audience')).groups)); }, []);
  useEffect(() => {
    if (!q.trim()) { setFound([]); return undefined; }
    let on = true; // a slow answer for an older search must not replace this one
    const t = setTimeout(() => api(`/citizens?${new URLSearchParams({ q: q.trim(), size: 8 })}`).then((r) => on && setFound(r.items)).catch(() => {}), 250);
    return () => { on = false; clearTimeout(t); };
  }, [q]);
  useEffect(() => {
    setN(null); onCount(0);
    if (!who.groups.length && !who.citizens.length) return undefined;
    let on = true;
    const t = setTimeout(() => api('/audience/count', json('POST', sent(who))).then((r) => { if (on) { setN(r); onCount(r.count); } }).catch(() => {}), 200);
    return () => { on = false; clearTimeout(t); };
  }, [who]);
  const toggle = (key) => setWho({ ...who, groups: who.groups.includes(key) ? who.groups.filter((k) => k !== key) : [...who.groups, key] });
  const box = (g) => <label key={g.key} className="cmp-pick"><input type="checkbox" checked={who.groups.includes(g.key)} onChange={() => toggle(g.key)} /> {g.label} <small>{g.count}</small></label>;
  const all = groups?.find((g) => g.key === 'all');
  return (
    <section className="adm-stack" aria-label="Who to call">
      <h4>Who to call</h4>
      <p className="adm-msg">Choose any mix. Each number is called once, and people who asked not to be called are left out.</p>
      <Status {...task} />
      {groups && !groups.length && <p className="adm-msg">Nobody with a mobile number is recorded yet. People appear here once they talk to Cheppu or apply.</p>}
      {all && box(all)}
      <div className="adm-grid2">
        {KINDS.map(([kind, title]) => {
          const list = groups?.filter((g) => g.kind === kind) || [];
          return list.length > 0 && <fieldset key={kind} className="cmp-group"><legend>{title}</legend>{list.map(box)}</fieldset>;
        })}
      </div>
      <label className="adm-field">Or pick citizens one by one
        <input type="search" value={q} onChange={(e) => setQ(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && e.preventDefault()} placeholder="Search by name, mobile or village" />
      </label>
      {found.length > 0 && (
        <div className="cmp-group">{found.map((c) => (
          <label key={c.id} className="cmp-pick">
            <input type="checkbox" disabled={!c.mobile} checked={who.citizens.some((x) => x.id === c.id)}
              onChange={(e) => setWho({ ...who, citizens: e.target.checked ? [...who.citizens, c] : who.citizens.filter((x) => x.id !== c.id) })} />
            {c.name || 'Name not recorded'} <small>{[c.mobile || 'no number', c.village].filter(Boolean).join(', ')}</small>
          </label>
        ))}</div>
      )}
      {who.citizens.length > 0 && (
        <div className="adm-row">{who.citizens.map((c) => (
          <button key={c.id} type="button" aria-label={`Remove ${c.name || c.mobile}`} onClick={() => setWho({ ...who, citizens: who.citizens.filter((x) => x.id !== c.id) })}>{c.name || c.mobile} ×</button>
        ))}</div>
      )}
      {n && <p role="status"><b>{people(n.count)}</b> will be called{n.opted_out > 0 && `, ${n.opted_out} left out because they asked not to be called`}.</p>}
    </section>
  );
}

const DETAILS = [ // backend campaigns.DETAIL_KEYS
  ['about', 'What is it about', 'Gram Sabha on the new road and pension list'],
  ['who', 'Who is coming', 'MPDO, Sarpanch, ward members'],
  ['when', 'Date and time', 'Friday 20 December, 10 am'],
  ['where', 'Place / location', 'Panchayat office hall, near the temple'],
  ['duration', 'How long it takes', 'About 2 hours'],
  ['bring', 'What to bring', 'Aadhaar card, ration card'],
  ['contact', 'Contact for details', 'Panchayat secretary, 98480 00000'],
];

// What the agent answers when a citizen asks back on the call ("what time?", "where?"). Saved FAQ also goes into the knowledge base.
function EventFaq({ c, onSaved }) {
  const [d, setD] = useState(c.details || {});
  const [faq, setFaq] = useState(c.faq || []);
  const task = useTask();
  const draft = () => task.run('Drafting…', async () => {
    const r = await api(`/campaigns/${c.id}/faq/draft`, json('POST', { details: d }));
    const asked = new Set(r.faq.map((x) => x.q));
    setFaq([...r.faq, ...faq.filter((x) => !asked.has(x.q))]); // keep questions the admin added by hand
  });
  const save = () => task.run('Saving…', async () => onSaved(await api(`/campaigns/${c.id}/faq`, json('PUT', { details: d, faq }))));
  const [missing, setMissing] = useState([]);
  const fromDoc = (e) => {
    const file = e.target.files[0];
    e.target.value = '';
    if (!file) return;
    const body = new FormData();
    body.set('file', file);
    task.run('Reading the document…', async () => {
      const r = await api(`/campaigns/${c.id}/faq/from-document`, { method: 'POST', body });
      setD({ ...d, ...Object.fromEntries(Object.entries(r.details).filter(([, v]) => v)) });
      const asked = new Set(r.faq.map((x) => x.q));
      setFaq([...r.faq, ...faq.filter((x) => !asked.has(x.q))]);
      setMissing(r.missing.filter((k) => !d[k]));
    });
  };
  const row = (i, k) => (e) => setFaq(faq.map((x, j) => (j === i ? { ...x, [k]: e.target.value } : x)));
  return (
    <div className="adm-card">
      <h3>Event details and FAQ</h3>
      <p className="adm-msg">Citizens may ask questions back during the call. Fill in the details, draft the FAQ, check it, then save. The draft also adds what Cheppu knows about the service or meeting. The agent answers from this FAQ first, then looks it up in Cheppu.</p>
      <label className="adm-field">Upload the meeting notice or minutes (.pdf, .txt): the details and FAQ fill in from it
        <input type="file" accept=".pdf,.txt,.md,application/pdf,text/plain" onChange={fromDoc} disabled={!!task.busy} />
      </label>
      {missing.length > 0 && <p className="adm-card adm-warn" role="status">The document does not say: {missing.map((k) => DETAILS.find((x) => x[0] === k)[1].toLowerCase()).join(', ')}. Citizens often ask this. Fill in the highlighted boxes, then draft the FAQ again.</p>}
      <div className="adm-grid2">
        {DETAILS.map(([k, label, ph]) => (
          <label key={k} className={`adm-field ${missing.includes(k) && !d[k] ? 'adm-missing' : ''}`}>{label}<input value={d[k] || ''} onChange={(e) => setD({ ...d, [k]: e.target.value })} placeholder={ph} maxLength={500} /></label>
        ))}
      </div>
      <div className="adm-row"><button onClick={draft} disabled={!!task.busy}>Draft FAQ</button></div>
      {faq.map((x, i) => (
        <div key={i} className="adm-row">
          <input value={x.q} onChange={row(i, 'q')} placeholder="Question" aria-label={`Question ${i + 1}`} maxLength={300} />
          <input value={x.a} onChange={row(i, 'a')} placeholder="Answer" aria-label={`Answer ${i + 1}`} maxLength={1000} />
          <button className="adm-danger" onClick={() => setFaq(faq.filter((_, j) => j !== i))} aria-label={`Remove question ${i + 1}`}>×</button>
        </div>
      ))}
      <div className="adm-row">
        <button onClick={() => setFaq([...faq, { q: '', a: '' }])}>Add question</button>
        <button className="adm-primary" onClick={save} disabled={!!task.busy}>Save FAQ</button>
        <Status {...task} />
      </div>
    </div>
  );
}

const Auto = () => <span className="adm-pill st-warning" title="Cheppu found people who could not apply before and can now">Found by Cheppu</span>;

function Detail({ id, back }) {
  const [c, setC] = useState(null);
  const [who, setWho] = useState(NOBODY);
  const [count, setCount] = useState(0);
  const [said, setSaid] = useState('');
  const [meta, setMeta] = useState({});
  const task = useTask();
  const take = (d) => { setC(d); if ('ready' in d) setMeta({ ready: d.ready, test_mode: d.test_mode, max_calls: d.max_calls, whatsapp: d.whatsapp }); };
  const load = () => api(`/campaigns/${id}`).then(take).catch(() => {});
  useEffect(() => { task.run('Loading…', async () => take(await api(`/campaigns/${id}`))); }, [id]);
  useEffect(() => { // watch calls come in while it runs
    if (c?.status !== 'running') return undefined;
    const t = setInterval(load, 8000);
    return () => clearInterval(t);
  }, [c?.status]);
  const act = (what) => task.run('Working…', async () => take(await api(`/campaigns/${id}/${what}`, { method: 'POST' })));
  const add = (e) => {
    e.preventDefault();
    task.run('Adding…', async () => {
      const r = await api(`/campaigns/${id}/people`, json('POST', sent(who)));
      take(r); setWho(NOBODY);
      setSaid(r.added ? `${people(r.added)} added.` : 'Everyone you chose was already in this campaign.');
    });
  };
  if (!c) return <><div className="adm-toolbar"><button onClick={back}>← Campaigns</button></div><Status {...task} /></>;
  const queued = c.counts.queued || 0;
  const messages = c.calls.filter((r) => r.whatsapp === 'queued').length;
  const again = (c.counts.failed || 0) + (c.counts.no_answer || 0);
  return (
    <>
      <div className="adm-toolbar">
        <button onClick={back}>← Campaigns</button>
        <h2>{c.name}</h2>
        {c.auto && <Auto />}
        <Pill s={c.status} />
        {(c.status === 'draft' || c.status === 'paused') && <button className="adm-primary" disabled={!!task.busy || !(queued || (messages && meta.whatsapp))} onClick={() => confirm(`Start calling ${queued} number${queued === 1 ? '' : 's'}${messages && meta.whatsapp ? ` and sending ${messages} WhatsApp message${messages > 1 ? 's' : ''}` : ''}?`) && act('start')}>{c.status === 'draft' ? 'Start' : 'Resume'}</button>}
        {c.status === 'running' && <button disabled={!!task.busy} onClick={() => act('pause')}>Pause</button>}
        {again > 0 && <button disabled={!!task.busy} onClick={() => confirm(`Call ${people(again)} again?`) && act('retry')}>Call failed and unanswered again ({again})</button>}
        <Status {...task} />
      </div>
      <Banners {...meta} />
      <div className="adm-card">
        <p className="adm-msg">{LANGS.find((l) => l.code === c.lang)?.en || c.lang} · calls go out 9 am to 8 pm India time, no answer is tried twice.{meta.max_calls && ` At most ${meta.max_calls} calls run at a time across all campaigns; the rest wait in the queue.`}</p>
        <p style={{ margin: 0 }}>{c.purpose}</p>
        <Counts counts={c.counts} />
        {Object.keys(c.outcomes || {}).length > 0 && <p style={{ margin: 0 }}>Answers: {Object.entries(c.outcomes).map(([k, n]) => `${label(k)} ${n}`).join(', ')}</p>}
        {c.auto && c.status === 'draft' && <p className="adm-msg">These people could not finish this form before and can apply now. Check the list and the message for each person, then start. Each person gets a call and a WhatsApp message in their language. Nothing goes out until you start.</p>}
        {messages > 0 && meta.whatsapp === false && <p className="adm-card adm-warn" role="status">WhatsApp is not set up, so only the calls go out. Set it up in Settings before you start to send the {messages} WhatsApp message{messages > 1 ? 's' : ''} too.</p>}
      </div>
      <EventFaq key={c.id} c={c} onSaved={take} />
      <div className="adm-card adm-scroll">
        <table className="adm-table">
          <thead><tr><th>Name</th><th>Mobile</th><th>Status</th><th>Tries</th><th>Outcome</th><th>WhatsApp</th></tr></thead>
          <tbody>
            {c.calls.map((r) => <tr key={r.id}><td>{r.name || '–'}{r.followup && <small className="cmp-note">{r.followup}</small>}</td><td>{r.mobile}</td><td><Pill s={r.status} /></td><td>{r.attempts}</td><td>{r.outcome || '–'}</td><td>{r.whatsapp ? <details><summary>{label(r.whatsapp)}</summary><small className="cmp-note" style={{ whiteSpace: 'pre-wrap' }}>{r.whatsapp_text}</small></details> : '–'}</td></tr>)}
          </tbody>
        </table>
        {!c.calls.length && <p className="adm-msg">Nobody in this campaign yet. Choose who to call below.</p>}
      </div>
      {c.status !== 'done' && (
        <form className="adm-card" onSubmit={add}>
          <h3>Add people</h3>
          <Audience who={who} setWho={setWho} onCount={setCount} />
          <div className="adm-row"><button className="adm-primary" disabled={!!task.busy || !count}>Add to campaign</button>{said && <span className="adm-msg" role="status">{said}</span>}</div>
        </form>
      )}
    </>
  );
}

function Create({ onCreated }) {
  const [about, setAbout] = useState('');
  const [more, setMore] = useState(false); // the event details are unfolded
  const [f, setF] = useState({ name: '', purpose: '', lang: 'te-IN', details: {} });
  const [who, setWho] = useState(NOBODY);
  const [count, setCount] = useState(0);
  const [note, setNote] = useState('');
  const task = useTask();
  const fill = () => task.run('Filling the form…', async () => {
    const { groups, ai, ...form } = await api('/campaigns/draft', json('POST', { description: about }));
    setF(form);
    setMore(Object.values(form.details).some(Boolean));
    setWho({ ...who, groups });
    setNote(ai ? `Filled in below. Check every box before you create it${groups.length ? '' : ', and choose who to call'}.` : 'No AI model is set, so your text was used as the message. Fill in the rest below.');
  });
  const submit = (e) => {
    e.preventDefault();
    task.run('Creating…', async () => onCreated((await api('/campaigns', json('POST', { ...f, ...sent(who) }))).id));
  };
  return (
    <form className="adm-card" onSubmit={submit}>
      <h3>New campaign</h3>
      <label className="adm-field">Describe it in a few words
        <textarea rows={3} value={about} onChange={(e) => setAbout(e.target.value)} maxLength={4000} placeholder="Tell everyone in Ramapuram that the Gram Sabha is on Friday 20 December at 10 am in the Panchayat office. Bring the ration card." />
      </label>
      <div className="adm-row"><button type="button" onClick={fill} disabled={!!task.busy || !about.trim()}>Fill the form for me</button>{note && <span className="adm-msg" role="status">{note}</span>}</div>
      <label className="adm-field">Name<input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} required maxLength={80} placeholder="Pension letters, December" /></label>
      <label className="adm-field">What the caller should say
        <textarea rows={3} value={f.purpose} onChange={(e) => setF({ ...f, purpose: e.target.value })} required maxLength={1000} placeholder="Your pension letter is ready. Please collect it from the mandal office with your Aadhaar." />
      </label>
      <label className="adm-field">Language
        <select value={f.lang} onChange={(e) => setF({ ...f, lang: e.target.value })}>{CALL_LANGS.map((l) => <option key={l.code} value={l.code}>{l.en}</option>)}</select>
      </label>
      <details open={more} onToggle={(e) => setMore(e.currentTarget.open)}>
        <summary>Details citizens may ask about (time, place, what to bring)</summary>
        <div className="adm-grid2">
          {DETAILS.map(([k, name, ph]) => <label key={k} className="adm-field">{name}<input value={f.details[k] || ''} onChange={(e) => setF({ ...f, details: { ...f.details, [k]: e.target.value } })} placeholder={ph} maxLength={500} /></label>)}
        </div>
      </details>
      <Audience who={who} setWho={setWho} onCount={setCount} />
      <div className="adm-row">
        <button className="adm-primary" disabled={!!task.busy}>{count ? `Create campaign for ${people(count)}` : 'Create campaign, choose people later'}</button>
        <Status {...task} />
      </div>
    </form>
  );
}

export default function Campaigns() {
  const [list, setList] = useState(null);
  const [open, setOpen] = useState(null); // a campaign id
  const [adding, setAdding] = useState(false);
  const [said, setSaid] = useState('');
  const task = useTask();
  const load = () => task.run('Loading…', async () => setList(await api('/campaigns')));
  useEffect(() => { if (!open) load(); }, [open]);
  const findPeople = () => task.run('Looking for people who can apply now…', async () => {
    const r = await api('/campaigns/find-people', { method: 'POST' });
    setSaid(r.people ? `${people(r.people)} can apply now. They are in ${r.campaigns.length} draft campaign${r.campaigns.length === 1 ? '' : 's'} below.` : 'Nobody new can apply now.');
    setList(await api('/campaigns'));
  });
  if (open) return <Detail id={open} back={() => setOpen(null)} />;
  return (
    <>
      <div className="adm-toolbar">
        <h2>Campaigns</h2>
        <button className={adding ? '' : 'adm-primary'} onClick={() => setAdding(!adding)}>{adding ? 'Cancel' : 'New campaign'}</button>
        <button disabled={!!task.busy} onClick={findPeople} title="Cheppu also looks by itself every few hours and when a limit or a document list changes">Find people who can apply now</button>
        <Status {...task} />
      </div>
      {said && <p className="adm-msg" role="status">{said}</p>}
      {list && <Banners {...list} />}
      {adding && <Create onCreated={(id) => { setAdding(false); setOpen(id); }} />}
      <div className="adm-card adm-scroll">
        <table className="adm-table">
          <thead><tr><th>Campaign</th><th>Status</th><th>Numbers</th><th>Created</th></tr></thead>
          <tbody>
            {list?.campaigns.map((c) => (
              <tr key={c.id}>
                <td><button className="adm-link" onClick={() => setOpen(c.id)}>{c.name}</button> {c.auto && <Auto />}</td>
                <td><Pill s={c.status} /></td>
                <td><Counts counts={c.counts} /></td>
                <td>{new Date(c.created_at * 1000).toLocaleDateString()}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {list && !list.campaigns.length && <p className="adm-msg">No campaigns yet. A campaign phones a list of citizens with one message, for example "your pension letter is ready".</p>}
      </div>
    </>
  );
}
