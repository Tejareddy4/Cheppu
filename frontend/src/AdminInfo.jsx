import { useEffect, useState } from 'react';
import { api, json, Status, useTask } from './Admin.jsx';
import { ask } from './components/Confirm.jsx';

/* ---------- services: who can apply ---------- */

const FIELD_KINDS = { free: 'Any answer', name: 'Name', number: 'Number', phone: 'Phone' }; // backend service_forms.KINDS

// The questions a service asks, in order, with its office and documents. Web, phone and WhatsApp ask the same ones.
function FormSetup({ s }) {
  const ids = (form) => ({ ...form, fields: form.fields.map((f) => ({ ...f, id: f.key })), documents: form.documents.join('\n') });
  const [d, setD] = useState(() => ids(s.form));
  const [said, setSaid] = useState('');
  const task = useTask();
  const put = (x) => { setSaid(''); setD({ ...d, ...x }); };
  const take = (form, words) => { Object.assign(s, { form }); setD(ids(form)); setSaid(words); }; // s keeps it for the next time this opens
  const set = (i, k) => (e) => put({ fields: d.fields.map((f, j) => (j === i ? { ...f, [k]: e.target.value } : f)) });
  const move = (i, by) => { const fields = [...d.fields]; fields.splice(i + by, 0, fields.splice(i, 1)[0]); put({ fields }); };
  const save = (e) => {
    e.preventDefault();
    const body = { office: d.office, documents: d.documents.split('\n').filter((x) => x.trim()), fields: d.fields.map(({ key, label, question, kind, example }) => ({ key, label, question, kind, example })) };
    task.run('Saving and translating…', async () => take(await api(`/services/${s.key}/form`, json('PUT', body)), 'Saved. The website, phone and WhatsApp use it now.'));
  };
  const reset = async () => {
    if (!(await ask({ title: 'Original questions', message: `Put back the original questions, office and documents of "${s.title}"? Your changes are lost.`, confirmLabel: 'Put back' }))) return;
    task.run('Putting back…', async () => take(await api(`/services/${s.key}/form`, { method: 'DELETE' }), 'Original questions are back.'));
  };
  return (
    <form className="adm-stack" onSubmit={save}>
      <div className="adm-scroll"><table className="adm-table adm-fields">
        <thead><tr><th>Order</th><th>Field</th><th>Question asked</th><th>Answer</th><th>Example</th><th /></tr></thead>
        <tbody>{d.fields.map((f, i) => (
          <tr key={f.id}>
            <td><div className="adm-order"><button type="button" disabled={i < 2} aria-label={`Ask ${f.label} earlier`} onClick={() => move(i, -1)}>↑</button><button type="button" disabled={!i || i === d.fields.length - 1} aria-label={`Ask ${f.label} later`} onClick={() => move(i, 1)}>↓</button></div></td>
            <td><input type="text" value={f.label} onChange={set(i, 'label')} maxLength={120} required aria-label="Field name" /></td>
            <td><textarea rows={2} value={f.question} onChange={set(i, 'question')} maxLength={300} required aria-label={`Question for ${f.label}`} /></td>
            <td><select value={f.kind} disabled={f.fixed} onChange={set(i, 'kind')} aria-label={`Answer kind of ${f.label}`}>{f.kind === 'place' && <option value="place">Place</option>}{Object.entries(FIELD_KINDS).map(([k, n]) => <option key={k} value={k}>{n}</option>)}</select></td>
            <td><input type="text" value={f.example} onChange={set(i, 'example')} maxLength={200} aria-label={`Example for ${f.label}`} /></td>
            <td>{f.fixed ? <small className="adm-msg">In the letter</small> : <button type="button" className="adm-x" aria-label={`Remove ${f.label || 'field'}`} onClick={() => put({ fields: d.fields.filter((_, j) => j !== i) })}>✕</button>}</td>
          </tr>))}</tbody>
      </table></div>
      <div className="adm-row"><button type="button" onClick={() => put({ fields: [...d.fields, { id: crypto.randomUUID(), key: '', label: '', question: '', kind: 'free', example: '' }] })}>Add a question</button></div>
      <label className="adm-field">Office the letter goes to<input type="text" value={d.office} onChange={(e) => put({ office: e.target.value })} required /></label>
      <label className="adm-field">Documents to bring, one per line<textarea rows={4} value={d.documents} onChange={(e) => put({ documents: e.target.value })} /></label>
      <small className="adm-msg">“(SAMPLE - verify before use)” marks a line nobody has confirmed. Delete those words once your office confirms it. New wording is translated into every language.</small>
      <div className="adm-row"><button className="adm-primary" disabled={!!task.busy}>Save form</button>{d.changed && <button type="button" disabled={!!task.busy} onClick={reset}>Put back the original</button>}
        {said && <span className="adm-msg" role="status">{said}</span>}<Status {...task} /></div>
    </form>
  );
}

function ServiceCard({ s }) {
  const [setup, setSetup] = useState(false);
  const start = Object.fromEntries(s.limits.map((l) => [l.key, String(l.value)]));
  const [v, setV] = useState(start);
  const [saved, setSaved] = useState(start);
  const task = useTask();
  const save = (e) => {
    e.preventDefault();
    task.run('Saving…', async () => {
      const { limits } = await api(`/services/${s.key}/limits`, json('PUT', { limits: Object.fromEntries(Object.entries(v).map(([k, x]) => [k, Number(x)])) }));
      const now = Object.fromEntries(Object.entries(limits).map(([k, x]) => [k, String(x)]));
      setV(now); setSaved(now);
    });
  };
  return (
    <div className="adm-card"><form className="adm-stack" onSubmit={save}>
      <div className="adm-row"><h3 className="adm-grow">{s.title}</h3><a href={`/services/${s.key}`} target="_blank" rel="noreferrer">Public page</a></div>
      <p className="adm-msg">{s.about}</p>
      {!s.limits.length && !s.questions.length && <p className="adm-msg">Anyone can apply: no eligibility questions.</p>}
      {!!s.limits.length && (
        <>
          <div className="adm-limits">
            {s.limits.map((l) => <label key={l.key} className="adm-field">{l.label}<input type="number" step="any" min="0" required value={v[l.key]} onChange={(e) => setV({ ...v, [l.key]: e.target.value })} /></label>)}
          </div>
          <div className="adm-row"><button className="adm-primary" disabled={!!task.busy || JSON.stringify(v) === JSON.stringify(saved)}>Save limits</button><Status {...task} /></div>
        </>
      )}
      {!!s.questions.length && <details><summary>Questions asked before applying ({s.questions.length})</summary><ol>{s.questions.map((q) => <li key={q}>{q}</li>)}</ol></details>}
      {!!s.sources.length && <details><summary>Where the rules come from{s.verified_on && `, checked ${s.verified_on}`}</summary><ul>{s.sources.map((x) => <li key={x.url}><a href={x.url} target="_blank" rel="noreferrer">{x.title}</a></li>)}</ul></details>}
    </form>
      <details onToggle={(e) => setSetup(e.currentTarget.open)}><summary><b>Form: questions, office and documents</b></summary>{setup && <FormSetup s={s} />}</details>
    </div>
  );
}

export function Services() {
  const [list, setList] = useState(null);
  const task = useTask();
  useEffect(() => { task.run('Loading…', async () => setList((await api('/services')).services)); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <>
      <div className="adm-toolbar"><h2>Services</h2><Status {...task} /></div>
      <p className="adm-msg">Cheppu checks these limits before anyone applies, on the website, the phone line and WhatsApp. When the government changes an age or income limit, change it here: it applies at once. Open a form to change what Cheppu asks.</p>
      <div className="adm-stack">{list?.map((s) => <ServiceCard key={s.key} s={s} />)}</div>
    </>
  );
}

/* ---------- notices: notifications, orders, grievance routes ---------- */

const today = () => new Date().toLocaleDateString('en-CA'); // YYYY-MM-DD, local
const blank = () => ({ kind: 'notification', title: '', body: '', title_te: '', body_te: '', date: today(), source_url: '' });
const KIND = { notification: 'Notification', order: 'Government order', eligibility: 'Who can apply', grievance: 'Grievance', guide: 'Guide' };

export function Notices() {
  const [d, setD] = useState(null);
  const [f, setF] = useState(blank);
  const [editId, setEditId] = useState(null);
  const [said, setSaid] = useState('');
  const task = useTask();
  const load = async () => setD(await api('/notices'));
  useEffect(() => { task.run('Loading…', load); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });
  const reset = () => { setEditId(null); setF(blank()); };
  const edit = ({ id, ...n }) => { setEditId(id); setF({ ...blank(), ...n }); window.scrollTo({ top: 0, behavior: 'smooth' }); };
  const submit = (e) => {
    e.preventDefault();
    task.run('Saving…', async () => {
      const r = await api(editId ? `/notices/${editId}` : '/notices', json(editId ? 'PUT' : 'POST', f));
      setSaid(`Saved, ${r.kb}.`);
      reset();
      await load();
    });
  };
  const remove = async (n) => {
    if (!(await ask({ title: 'Remove notice', message: `Remove "${n.title}" from the website and the knowledge base?`, confirmLabel: 'Remove' }))) return;
    task.run('Removing…', async () => { await api(`/notices/${n.id}`, { method: 'DELETE' }); if (editId === n.id) reset(); await load(); });
  };
  if (!d) return <Status {...task} />;
  return (
    <>
      <div className="adm-toolbar"><h2>Notices and orders</h2><Status {...task} /></div>
      <form className="adm-card" onSubmit={submit}>
        <h3>{editId ? 'Edit notice' : 'Add a notice'}</h3>
        <div className="adm-row">
          <label>Kind <select value={f.kind} onChange={set('kind')}>{d.kinds.map((k) => <option key={k} value={k}>{KIND[k] || k}</option>)}</select></label>
          <label>Date <input type="date" value={f.date} onChange={set('date')} required /></label>
        </div>
        <div className="adm-grid2">
          <div className="adm-stack">
            <label className="adm-field">Title in English<input type="text" value={f.title} onChange={set('title')} maxLength={200} required /></label>
            <label className="adm-field">Text in English<textarea value={f.body} onChange={set('body')} rows={5} required /></label>
          </div>
          <div className="adm-stack">
            <label className="adm-field">Title in Telugu<input type="text" lang="te" value={f.title_te} onChange={set('title_te')} maxLength={200} /></label>
            <label className="adm-field">Text in Telugu<textarea lang="te" value={f.body_te} onChange={set('body_te')} rows={5} /></label>
          </div>
        </div>
        <label className="adm-field">Link to the order or government page<input type="url" value={f.source_url} onChange={set('source_url')} placeholder="https://" /></label>
        <div className="adm-row">
          <button className="adm-primary" disabled={!!task.busy}>{editId ? 'Save changes' : 'Publish notice'}</button>
          {editId && <button type="button" onClick={reset}>Cancel edit</button>}
          {said && <span className="adm-msg" role="status">{said}</span>}
        </div>
        <small className="adm-msg">A notice appears on the website at once. With the knowledge base on, people can also ask about it by voice.</small>
      </form>
      <div className="adm-card adm-scroll">
        <table className="adm-table">
          <thead><tr><th>Date</th><th>Kind</th><th>Title</th><th /></tr></thead>
          <tbody>{d.notices.map((n) => (
            <tr key={n.id}><td>{n.date}</td><td>{KIND[n.kind] || n.kind}</td><td><b>{n.title}</b>{n.title_te && <div lang="te">{n.title_te}</div>}</td>
              <td><div className="adm-row"><button onClick={() => edit(n)}>Edit</button><button className="adm-danger" onClick={() => remove(n)}>Remove</button></div></td></tr>
          ))}</tbody>
        </table>
        {!d.notices.length && <p className="adm-msg">No notices yet.</p>}
      </div>
    </>
  );
}
