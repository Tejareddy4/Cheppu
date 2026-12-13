import { useEffect, useRef, useState } from 'react';
import { api, json, Status, useTask } from './Admin.jsx';
import { Empty, PageHead, Search, Tabs, useUnsavedGuard } from './AdminUi.jsx';
import { ask } from './components/Confirm.jsx';
import './services.css';
import { useLocation } from './router.js';

/* ---------- services: the built-in services, who can apply and what they ask ---------- */

const FIELD_KINDS = { free: 'Any answer', name: 'Name', number: 'Number', phone: 'Phone' }; // backend service_forms.KINDS
const wide = () => matchMedia('(min-width: 761px)').matches; // below this the list sits above the detail

const limitsOf = (s) => Object.fromEntries(s.limits.map((l) => [l.key, String(l.value)]));
const ids = (fields) => fields.map((f) => ({ ...f, id: f.key })); // a stable row id while its text is edited
const asked = (fields) => fields.map(({ key, label, question, kind, example }) => ({ key, label, question, kind, example }));
const seed = (form) => ({ fields: ids(form.fields), office: form.office, documents: form.documents.join('\n') });
const lines = (text) => text.split('\n').filter((x) => x.trim());

// One Save per tab, with a plain note while the tab has edits that are not saved.
const SaveBar = ({ dirty, task, said, label, children }) => (
  <div className="adm-row svc-save">
    <button className="adm-primary" disabled={!dirty || !!task.busy}>{label}</button>
    {children}
    {dirty ? <span className="svc-dirty" role="status">Not saved yet</span> : said && <span className="adm-msg" role="status">{said}</span>}
    <Status {...task} />
  </div>
);

// s is what the server last said; v (limits) and d (questions, office, documents) are the edits. A tab is dirty when they differ.
function Detail({ s, saved, reload, onDirty, focus, navigationKey }) {
  const [tab, setTab] = useState(focus === 'service-documents' ? 'office' : 'who');
  useEffect(() => { if (focus) setTab(focus === 'service-documents' ? 'office' : 'who'); }, [focus, navigationKey]);
  const [said, setSaid] = useState('');
  const [v, setV] = useState(() => limitsOf(s));
  const [d, setD] = useState(() => seed(s.form));
  const task = useTask();
  const limitsDirty = JSON.stringify(v) !== JSON.stringify(limitsOf(s));
  const fieldsDirty = JSON.stringify(asked(d.fields)) !== JSON.stringify(asked(s.form.fields));
  const officeDirty = d.office !== s.form.office || d.documents !== s.form.documents.join('\n');
  const dirty = limitsDirty || fieldsDirty || officeDirty;
  useEffect(() => { onDirty(dirty); return () => onDirty(false); }, [dirty]); // eslint-disable-line react-hooks/exhaustive-deps

  const edit = (x) => { setSaid(''); setD((p) => ({ ...p, ...x })); };
  const set = (i, k) => (e) => edit({ fields: d.fields.map((f, j) => (j === i ? { ...f, [k]: e.target.value } : f)) });
  const move = (i, by) => { const fields = [...d.fields]; fields.splice(i + by, 0, fields.splice(i, 1)[0]); edit({ fields }); };

  const saveLimits = (e) => {
    e.preventDefault();
    task.run('Saving…', async () => {
      const { limits } = await api(`/services/${s.key}/limits`, json('PUT', { limits: Object.fromEntries(Object.entries(v).map(([k, x]) => [k, Number(x)])) }));
      await reload(); // the plain-words summary above follows the new limits
      setV(Object.fromEntries(Object.entries(limits).map(([k, x]) => [k, String(x)])));
      setSaid('Saved. The website, phone and WhatsApp use the new limits now. People who could not apply before and can now are put in a draft campaign under Campaigns.');
    });
  };
  // The server takes questions, office and documents together: send this tab's edits over the last saved version of the others.
  const saveForm = (part, keep) => (e) => {
    e.preventDefault();
    task.run('Saving and translating…', async () => {
      const f = s.form;
      const form = await api(`/services/${s.key}/form`, json('PUT', { office: f.office, documents: f.documents, fields: asked(f.fields), ...part() }));
      saved(s.key, { form });
      setD((p) => ({ ...p, ...Object.fromEntries(keep.map((k) => [k, seed(form)[k]])) }));
      setSaid('Saved. The website, phone and WhatsApp use it now.');
    });
  };
  const reset = async () => {
    if (!(await ask({ title: 'Original questions', message: `Put back the original questions, office and documents of "${s.title}"? Your changes to them are lost.`, confirmLabel: 'Put back' }))) return;
    task.run('Putting back…', async () => {
      const form = await api(`/services/${s.key}/form`, { method: 'DELETE' });
      saved(s.key, { form }); setD(seed(form)); setSaid('Original questions are back.');
    });
  };

  const mark = (on) => (on ? ' (not saved)' : '');
  return (
    <section className="adm-card svc-detail" aria-label={s.title} data-service-key={s.key}>
      <div className="adm-row"><h3 className="adm-grow">{s.title}</h3><a href={`/services/${s.key}`} target="_blank" rel="noreferrer">Public page</a></div>
      <Tabs label="Settings of this service" value={tab} onChange={(t) => { setTab(t); setSaid(''); }}
        items={[['who', `Who can apply${mark(limitsDirty)}`], ['ask', `Questions on the form${mark(fieldsDirty)}`, d.fields.length], ['office', `Office and documents${mark(officeDirty)}`]]} />

      {tab === 'who' && (
        <div className="adm-stack" id="service-eligibility" tabIndex={-1}>
          {s.about && <p className="adm-msg">{s.about}</p>}
          {s.limits.length ? (
            <form className="adm-stack" onSubmit={saveLimits}>
              <p className="adm-msg">Cheppu checks these limits before anyone applies, on the website, the phone line and WhatsApp. When the government changes one, change it here: it applies at once.</p>
              <div className="adm-limits">
                {s.limits.map((l) => <label key={l.key} className="adm-field">{l.label}<input type="number" step="any" min="0" required value={v[l.key]} onChange={(e) => { setSaid(''); setV({ ...v, [l.key]: e.target.value }); }} /></label>)}
              </div>
              <SaveBar dirty={limitsDirty} task={task} said={said} label="Save limits" />
            </form>
          ) : <p className="adm-msg">{s.questions.length ? 'This service has no limits to set.' : 'Anyone can apply: this service has no eligibility questions.'}</p>}
          {!!s.questions.length && <details><summary>Questions asked before applying ({s.questions.length})</summary><ol>{s.questions.map((q) => <li key={q}>{q}</li>)}</ol></details>}
          <details id="service-sources" tabIndex={-1} open={focus === 'service-sources' || undefined}><summary>Where the rules come from{s.verified_on && `, checked ${s.verified_on}`}</summary><ul>{s.sources.map((x) => <li key={x.url}><a href={x.url} target="_blank" rel="noreferrer">{x.title}</a></li>)}</ul>{!s.sources.length && <p>No source is listed for this service.</p>}</details>
        </div>
      )}

      {tab === 'ask' && (
        <form className="adm-stack" onSubmit={saveForm(() => ({ fields: asked(d.fields) }), ['fields'])}>
          <p className="adm-msg">Cheppu asks these in this order, on the website, the phone line and WhatsApp. New wording is translated into every language.</p>
          <div className="svc-questions">
            {d.fields.map((f, i) => (
              <div className="svc-question" key={f.id}>
                <div className="svc-question-head">
                  <strong>Question {i + 1}</strong>
                  <div className="adm-order">
                    <button type="button" disabled={i < 2} aria-label={`Ask ${f.label || 'this question'} earlier`} onClick={() => move(i, -1)}>↑</button>
                    <button type="button" disabled={!i || i === d.fields.length - 1} aria-label={`Ask ${f.label || 'this question'} later`} onClick={() => move(i, 1)}>↓</button>
                  </div>
                  {f.fixed ? <small className="adm-msg">Required by the letter</small> : <button type="button" className="adm-x" aria-label={`Remove ${f.label || `field ${i + 1}`}`} onClick={() => edit({ fields: d.fields.filter((_, j) => j !== i) })}>Remove</button>}
                </div>
                <div className="svc-question-fields">
                  <label className="adm-field">Field label<input type="text" value={f.label} onChange={set(i, 'label')} maxLength={120} required /></label>
                  <label className="adm-field">Question asked<textarea rows={2} value={f.question} onChange={set(i, 'question')} maxLength={300} required /></label>
                  <label className="adm-field">Answer type<select value={f.kind} disabled={f.fixed} onChange={set(i, 'kind')}>{f.kind === 'place' && <option value="place">Place</option>}{Object.entries(FIELD_KINDS).map(([k, n]) => <option key={k} value={k}>{n}</option>)}</select></label>
                  <label className="adm-field">Example answer<input type="text" value={f.example} onChange={set(i, 'example')} maxLength={200} /></label>
                </div>
              </div>))}
          </div>
          <div className="adm-row"><button type="button" onClick={() => edit({ fields: [...d.fields, { id: crypto.randomUUID(), key: '', label: '', question: '', kind: 'free', example: '' }] })}>Add a question</button></div>
          <SaveBar dirty={fieldsDirty} task={task} said={said} label="Save questions">
            {s.form.changed && <button type="button" disabled={!!task.busy} onClick={reset}>Put back the original</button>}
          </SaveBar>
        </form>
      )}

      {tab === 'office' && (
        <form className="adm-stack" id="service-documents" tabIndex={-1} onSubmit={saveForm(() => ({ office: d.office, documents: lines(d.documents) }), ['office', 'documents'])}>
          <label className="adm-field">Office the letter goes to<input type="text" value={d.office} onChange={(e) => edit({ office: e.target.value })} required /></label>
          <label className="adm-field">Documents to bring, one per line<textarea rows={5} value={d.documents} onChange={(e) => edit({ documents: e.target.value })} /></label>
          <small className="adm-msg">"(SAMPLE - verify before use)" marks a line nobody has confirmed. Delete those words once your office confirms it. New wording is translated into every language.</small>
          <SaveBar dirty={officeDirty} task={task} said={said} label="Save office and documents" />
        </form>
      )}
    </section>
  );
}

export function Services() {
  const route = useLocation();
  const focus = location.hash.slice(1);
  const [list, setList] = useState(null);
  const [find, setFind] = useState('');
  const [sel, setSel] = useState(() => new URLSearchParams(location.search).get('s')); // ?s=key keeps the service across a reload
  useEffect(() => { setSel(new URLSearchParams(location.search).get('s')); }, [route]);
  const [dirty, setDirty] = useState(false);
  const box = useRef(null);
  const task = useTask();
  const load = async () => setList((await api('/services')).services);
  useEffect(() => { task.run('Loading…', load); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const cur = list?.find((s) => s.key === sel) || (wide() ? list?.[0] : null);
  useUnsavedGuard(dirty, cur?.title || 'this service');
  const q = find.trim().toLowerCase();
  const shown = list?.filter((s) => !q || `${s.title} ${s.office} ${s.key}`.toLowerCase().includes(q)) || [];
  const pick = async (key) => {
    if (key === cur?.key) return;
    if (dirty && !(await ask({ title: 'Not saved yet', message: `"${cur.title}" has changes you have not saved. Leave without saving?`, confirmLabel: 'Leave without saving' }))) return;
    setSel(key);
    history.replaceState(null, '', `${location.pathname}?s=${encodeURIComponent(key)}`);
    if (!wide()) box.current?.scrollIntoView({ behavior: 'smooth' });
  };
  const saved = (key, part) => setList((l) => l.map((s) => (s.key === key ? { ...s, ...part } : s)));

  return (
    <>
      <PageHead title="Services" sub={<>Services are the built-in services Cheppu comes with. <a href="/admin/forms">Forms</a> are your office's own PDF forms.</>}><Status {...task} /></PageHead>
      {!list && !task.busy && <div className="adm-row"><button type="button" onClick={() => task.run('Loading…', load)}>Try again</button></div>}
      {list && !list.length && <Empty title="No services">The server did not list any built-in service.</Empty>}
      {!!list?.length && (
        <div className="svc">
          <section className="svc-list" aria-label="Services">
            <Search value={find} onChange={setFind} placeholder="Search services" />
            <ul className="svc-items">{shown.map((s) => (
              <li key={s.key}><button type="button" className="svc-item" aria-current={s.key === cur?.key} onClick={() => pick(s.key)}>
                <span>{s.title}</span><small>{s.office}</small>{s.form.changed && <span className="adm-pill st-warning">Questions edited</span>}
              </button></li>))}</ul>
            {!shown.length && <Empty title="No service matches">Try a shorter word.</Empty>}
          </section>
          <div ref={box}>{cur ? <Detail key={cur.key} s={cur} saved={saved} reload={load} onDirty={setDirty} focus={focus} navigationKey={route} /> : <Empty title="Choose a service">Pick one from the list to see who can apply and what it asks.</Empty>}</div>
        </div>
      )}
    </>
  );
}

/* ---------- new limits that a notice or an uploaded document states ---------- */

// body: FormData with `file` or `text`. The document is already saved, so a failed check is only told, never thrown.
export async function findLimits(body) {
  try {
    const r = await api('/services/limits/from-document', { method: 'POST', body });
    return { changes: r.changes, note: r.ai ? '' : ' No AI model is set, so the text was not checked for new limits.' };
  } catch (e) {
    return { changes: [], note: ` It could not be checked for new limits: ${e.message}` };
  }
}

export function LimitChanges({ changes, setChanges }) {
  const task = useTask();
  if (!changes.length) return null;
  const drop = (x) => setChanges((l) => l.filter((y) => y !== x));
  const apply = (x) => task.run('Saving the limit…', async () => { await api(`/services/${x.service}/limits`, json('PUT', { limits: { [x.limit]: x.value } })); drop(x); });
  return (
    <section className="adm-card adm-warn" aria-label="New limits found">
      <h3>This document changes who can apply</h3>
      <p className="adm-msg">Check each one against the document. Applying it changes the limit everywhere at once. People who were turned away by the old limit and can apply now go into a draft campaign.</p>
      {changes.map((x) => (
        <div key={`${x.service}:${x.limit}:${x.value}`} className="adm-elig">
          <b>{x.title}</b>: {x.label}, {x.now.toLocaleString('en-IN')} now, <b>{x.value.toLocaleString('en-IN')}</b> in the document
          <p className="adm-msg">“{x.quote}”</p>
          <div className="adm-row"><button type="button" className="adm-primary" disabled={!!task.busy} onClick={() => apply(x)}>Apply</button><button type="button" disabled={!!task.busy} onClick={() => drop(x)}>Ignore</button></div>
        </div>
      ))}
      <Status {...task} />
    </section>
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
  const [changes, setChanges] = useState([]);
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
      return true;
    }).then((ok) => ok && task.run('Checking for new limits…', async () => {
      const body = new FormData();
      body.set('text', [f.title, f.body, f.body_te].filter(Boolean).join('\n'));
      const found = await findLimits(body);
      setChanges(found.changes);
      setSaid((s) => s + found.note);
    }));
  };
  const remove = async (n) => {
    if (!(await ask({ title: 'Remove notice', message: `Remove "${n.title}" from the website and the knowledge base?`, confirmLabel: 'Remove' }))) return;
    task.run('Removing…', async () => { await api(`/notices/${n.id}`, { method: 'DELETE' }); if (editId === n.id) reset(); await load(); });
  };
  if (!d) return <Status {...task} />;
  return (
    <>
      <div className="adm-toolbar"><h2>Notices and orders</h2><Status {...task} /></div>
      <LimitChanges changes={changes} setChanges={setChanges} />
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
