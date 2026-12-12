import { useEffect, useState } from 'react';
import { api, json, useTask, Status } from './Admin.jsx';
import { LANGS } from './languages.js';

// Outbound call campaigns: paste or upload "name,mobile" lines, start, and watch each number. Numbers arrive masked from the server.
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
      {test_mode && <p className="adm-card adm-warn" role="status">Test mode is on (VOICE_CALL_TO_OVERRIDE): every call goes to one test number, not to the citizens listed.</p>}
    </>
  );
}

// "name,mobile" lines from a textarea and/or a CSV file read in the browser.
function NumberInput({ text, setText }) {
  const load = async (e) => {
    const f = e.target.files[0];
    const body = f ? await f.text() : '';
    e.target.value = '';
    if (body) setText((t) => (t ? `${t.replace(/\n*$/, '\n')}` : '') + body);
  };
  return (
    <>
      <label className="adm-field">Citizens, one per line as name,mobile
        <textarea rows={6} value={text} onChange={(e) => setText(e.target.value)} placeholder={'Ramulu, 98480 12345\nLakshmi, 9000011111'} />
      </label>
      <label className="adm-field">Or upload a CSV file
        <input type="file" accept=".csv,.txt,text/csv,text/plain" onChange={load} />
      </label>
    </>
  );
}

const Rejected = ({ list }) => list?.length > 0 && (
  <p className="adm-err" role="alert">{list.length} line{list.length > 1 ? 's' : ''} skipped: {list.map((r) => `line ${r.line} (${r.reason})`).join(', ')}</p>
);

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
      <p className="adm-msg">Citizens may ask questions back during the call. Fill in the details, draft the FAQ, edit it, then save. The agent answers only from this FAQ.</p>
      <label className="adm-field">Upload the meeting notice or minutes (.pdf, .txt): the details and FAQ fill in from it
        <input type="file" accept=".pdf,.txt,.md,application/pdf,text/plain" onChange={fromDoc} disabled={!!task.busy} />
      </label>
      {missing.length > 0 && <p className="adm-card adm-warn" role="status">The document does not say: {missing.map((k) => DETAILS.find((x) => x[0] === k)[1].toLowerCase()).join(', ')}. Citizens often ask this. Fill in the highlighted boxes, then draft the FAQ again.</p>}
      <div className="adm-grid2">
        {DETAILS.map(([k, label, ph]) => (
          <label key={k} className={`adm-field ${missing.includes(k) && !d[k] ? 'adm-missing' : ''}`}>{label}<input value={d[k] || ''} onChange={(e) => setD({ ...d, [k]: e.target.value })} placeholder={ph} maxLength={500} /></label>
        ))}
      </div>
      <div className="adm-row"><button onClick={draft} disabled={!!task.busy}>Draft FAQ from details</button></div>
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

function Detail({ id, back, skipped }) {
  const [c, setC] = useState(null);
  const [text, setText] = useState('');
  const [rejected, setRejected] = useState(skipped || []);
  const [meta, setMeta] = useState({});
  const task = useTask();
  const take = ({ rejected: rj, added, ...d }) => { setC(d); setMeta({ ready: d.ready, test_mode: d.test_mode }); if (rj) setRejected(rj); };
  const load = () => api(`/campaigns/${id}`).then(take).catch(() => {});
  useEffect(() => { task.run('Loading…', async () => take(await api(`/campaigns/${id}`))); }, [id]);
  useEffect(() => { // watch calls come in while it runs
    if (c?.status !== 'running') return undefined;
    const t = setInterval(load, 8000);
    return () => clearInterval(t);
  }, [c?.status]);
  const act = (what) => task.run('Working…', async () => take(await api(`/campaigns/${id}/${what}`, { method: 'POST' })));
  const add = (e) => { e.preventDefault(); task.run('Adding…', async () => { take(await api(`/campaigns/${id}/numbers`, json('POST', { text }))); setText(''); }); };
  if (!c) return <><div className="adm-toolbar"><button onClick={back}>← Campaigns</button></div><Status {...task} /></>;
  const queued = c.counts.queued || 0;
  return (
    <>
      <div className="adm-toolbar">
        <button onClick={back}>← Campaigns</button>
        <h2>{c.name}</h2>
        <Pill s={c.status} />
        {(c.status === 'draft' || c.status === 'paused') && <button className="adm-primary" disabled={!!task.busy || !queued} onClick={() => confirm(`Start calling ${queued} number${queued > 1 ? 's' : ''}?`) && act('start')}>{c.status === 'draft' ? 'Start' : 'Resume'}</button>}
        {c.status === 'running' && <button disabled={!!task.busy} onClick={() => act('pause')}>Pause</button>}
        <Status {...task} />
      </div>
      <Banners {...meta} />
      <div className="adm-card">
        <p className="adm-msg">{LANGS.find((l) => l.code === c.lang)?.en || c.lang} · calls go out 9 am to 8 pm India time, no answer is tried twice.</p>
        <p style={{ margin: 0 }}>{c.purpose}</p>
        <Counts counts={c.counts} />
      </div>
      <EventFaq key={c.id} c={c} onSaved={take} />
      <div className="adm-card adm-scroll">
        <table className="adm-table">
          <thead><tr><th>Name</th><th>Mobile</th><th>Status</th><th>Tries</th><th>Outcome</th></tr></thead>
          <tbody>
            {c.calls.map((r) => <tr key={r.id}><td>{r.name || '–'}</td><td>{r.mobile}</td><td><Pill s={r.status} /></td><td>{r.attempts}</td><td>{r.outcome || '–'}</td></tr>)}
          </tbody>
        </table>
        {!c.calls.length && <p className="adm-msg">No numbers yet.</p>}
      </div>
      {c.status !== 'done' && (
        <form className="adm-card" onSubmit={add}>
          <h3>Add numbers</h3>
          <NumberInput text={text} setText={setText} />
          <Rejected list={rejected} />
          <div className="adm-row"><button className="adm-primary" disabled={!!task.busy || !text.trim()}>Add</button></div>
        </form>
      )}
    </>
  );
}

function Create({ onCreated }) {
  const [f, setF] = useState({ name: '', purpose: '', lang: 'te-IN' });
  const [text, setText] = useState('');
  const task = useTask();
  const submit = (e) => {
    e.preventDefault();
    task.run('Creating…', async () => {
      const r = await api('/campaigns', json('POST', { ...f, text }));
      onCreated(r.id, r.rejected);
    });
  };
  return (
    <form className="adm-card" onSubmit={submit}>
      <h3>New campaign</h3>
      <label className="adm-field">Name<input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} required maxLength={80} placeholder="Pension letters, December" /></label>
      <label className="adm-field">What the caller should say
        <textarea rows={3} value={f.purpose} onChange={(e) => setF({ ...f, purpose: e.target.value })} required maxLength={1000} placeholder="Your pension letter is ready. Please collect it from the mandal office with your Aadhaar." />
      </label>
      <label className="adm-field">Language
        <select value={f.lang} onChange={(e) => setF({ ...f, lang: e.target.value })}>{LANGS.map((l) => <option key={l.code} value={l.code}>{l.en}</option>)}</select>
      </label>
      <NumberInput text={text} setText={setText} />
      <div className="adm-row">
        <button className="adm-primary" disabled={!!task.busy}>Create campaign</button>
        <Status {...task} />
      </div>
    </form>
  );
}

export default function Campaigns() {
  const [list, setList] = useState(null);
  const [open, setOpen] = useState(null); // { id, skipped }
  const [adding, setAdding] = useState(false);
  const task = useTask();
  const load = () => task.run('Loading…', async () => setList(await api('/campaigns')));
  useEffect(() => { if (!open) load(); }, [open]);
  if (open) return <Detail id={open.id} skipped={open.skipped} back={() => setOpen(null)} />;
  return (
    <>
      <div className="adm-toolbar">
        <h2>Campaigns</h2>
        <button className={adding ? '' : 'adm-primary'} onClick={() => setAdding(!adding)}>{adding ? 'Cancel' : 'New campaign'}</button>
        <Status {...task} />
      </div>
      {list && <Banners {...list} />}
      {adding && <Create onCreated={(id, skipped) => { setAdding(false); setOpen({ id, skipped }); }} />}
      <div className="adm-card adm-scroll">
        <table className="adm-table">
          <thead><tr><th>Campaign</th><th>Status</th><th>Numbers</th><th>Created</th></tr></thead>
          <tbody>
            {list?.campaigns.map((c) => (
              <tr key={c.id}>
                <td><button className="adm-link" onClick={() => setOpen({ id: c.id })}>{c.name}</button></td>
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
