import { Fragment, useEffect, useState } from 'react';
import { api, json, label, LANG_EN, openPdf, REASONS, Status, useTask, WA_STATUS } from './Admin.jsx';

/* ---------- grievances: every request as a case with a department, a due date and a history ---------- */

const STATUSES = ['received', 'in_progress', 'approved', 'rejected', 'closed']; // backend store.STATUSES
const STATUS_TONE = { received: 'neutral', in_progress: 'warning', approved: 'good', rejected: 'critical', closed: 'good' };
const isOpen = (r) => ['received', 'in_progress'].includes(r.status);
const day = (unix) => new Date(unix * 1000).toLocaleDateString('en-CA'); // YYYY-MM-DD, local
const path = (r) => `/submissions/${encodeURIComponent(r.id)}`;

// The status a citizen sees on /track, with a note ("Sent to MPDO", "Bring ration card"). With WhatsApp on they get it as a message.
// A rejection records why and which documents were missing: it goes into the person's profile, and Cheppu tells them
// what to bring when they apply again.
function Decision({ r, task, onSaved }) {
  const [v, setV] = useState({ status: r.status, note: r.status_note || '', reason: r.reason || '', missing_docs: r.missing_docs || [] });
  const rejected = v.status === 'rejected';
  const save = (e) => {
    e.preventDefault();
    task.run('Saving…', async () => { await api(`${path(r)}/status`, json('PUT', { ...v, reason: rejected ? v.reason || null : null })); await onSaved(); });
  };
  const toggle = (d) => setV({ ...v, missing_docs: v.missing_docs.includes(d) ? v.missing_docs.filter((x) => x !== d) : [...v.missing_docs, d] });
  return (
    <form className="adm-stack" onSubmit={save}>
      <h4>Decision</h4>
      <label className="adm-field">Status<select value={v.status} onChange={(e) => setV({ ...v, status: e.target.value })}>{STATUSES.map((s) => <option key={s} value={s}>{label(s)}</option>)}</select></label>
      {rejected && <label className="adm-field">Why it is rejected<select value={v.reason} required onChange={(e) => setV({ ...v, reason: e.target.value })}>
        <option value="">Choose a reason</option>{Object.entries(REASONS).map(([k, t]) => <option key={k} value={k}>{t}</option>)}</select></label>}
      {rejected && v.reason === 'missing_documents' && r.documents?.length > 0 && (
        <fieldset className="adm-docs"><legend>Missing documents</legend>
          {r.documents.map((d) => <label key={d}><input type="checkbox" checked={v.missing_docs.includes(d)} onChange={() => toggle(d)} /> {d}</label>)}
        </fieldset>
      )}
      <label className="adm-field">{v.status === 'closed' ? 'What was done (the citizen sees this)' : 'Note for the citizen'}<textarea rows={2} maxLength={300} required={v.status === 'closed'} value={v.note} onChange={(e) => setV({ ...v, note: e.target.value })} /></label>
      {rejected && <p className="adm-msg">When calling and WhatsApp are set up, the citizen gets a phone call and a message with the reason, the documents to bring, whom to contact and the form link.</p>}
      <div className="adm-row"><button className="adm-primary" disabled={!!task.busy}>Save decision</button></div>
    </form>
  );
}

function Handling({ r, deps, task, onSaved }) {
  const [v, setV] = useState({ department: r.department, assignee: r.assignee || '', priority: r.priority, due: day(r.due_at), office_ref: r.office_ref || '', note: '' });
  const set = (k) => (e) => setV({ ...v, [k]: e.target.value });
  const save = (e) => {
    e.preventDefault();
    const { due, ...body } = v;
    if (due !== day(r.due_at)) body.due_at = new Date(`${due}T18:00`).getTime() / 1000;
    task.run('Saving…', async () => { await api(`${path(r)}/case`, json('PUT', body)); setV({ ...v, note: '' }); await onSaved(); });
  };
  return (
    <form className="adm-stack" onSubmit={save}>
      <h4>Handling</h4>
      <label className="adm-field">Department<select value={v.department} onChange={set('department')}>{deps.map((d) => <option key={d.key} value={d.key}>{d.name}{d.officer && ` (${d.officer})`}</option>)}</select></label>
      <label className="adm-field">Officer handling it<input type="text" value={v.assignee} onChange={set('assignee')} maxLength={80} /></label>
      <div className="adm-limits">
        <label className="adm-field">Priority<select value={v.priority} onChange={set('priority')}><option value="normal">Normal</option><option value="urgent">Urgent</option></select></label>
        <label className="adm-field">Due<input type="date" value={v.due} onChange={set('due')} required /></label>
      </div>
      <label className="adm-field">Acknowledgement number from the office or portal (the citizen sees it)<input type="text" value={v.office_ref} onChange={set('office_ref')} maxLength={60} placeholder="e.g. PGRS-2026-118" /></label>
      <label className="adm-field">Office note (the citizen never sees it)<textarea rows={2} maxLength={500} value={v.note} onChange={set('note')} /></label>
      <div className="adm-row"><button className="adm-primary" disabled={!!task.busy}>Save handling</button></div>
    </form>
  );
}

const CALL = { queued: 'Cheppu will phone the citizen', completed: 'the citizen answered', no_answer: 'no answer', failed: 'not placed', opted_out: 'the citizen asked not to be called' };
const told = (e) => {
  const d = e.detail;
  if (e.kind === 'received' && d.danger) return `Received by ${d.channel}, sent to ${d.department}. The citizen reported immediate danger and was told to call 112`;
  if (e.kind === 'corrected') return 'The citizen corrected the letter: details and PDF were replaced';
  if (e.kind === 'received') return `Received by ${d.channel}, sent to ${d.department}`;
  if (e.kind === 'acknowledged') return `Acknowledged, number ${d.office_ref}${d.note ? `. ${d.note}` : ''}`;
  if (e.kind === 'call') return `Call about "${d.about}": ${CALL[d.status] || d.status}`;
  if (e.kind === 'citizen') return d.fixed ? 'The citizen says it is fixed' : 'The citizen says it is NOT fixed';
  if (e.kind === 'status') return [`Status: ${label(d.status)}`, d.reason && REASONS[d.reason], d.note].filter(Boolean).join('. ');
  return [d.department && `Forwarded to ${d.department}`, d.office_ref && `Acknowledgement number ${d.office_ref}`, d.assignee != null && `Officer: ${d.assignee || 'none'}`, d.priority && `Priority: ${d.priority}`, d.due_at && `Due ${day(d.due_at)}`, d.note].filter(Boolean).join('. ');
};

function Case({ r, deps, reload }) {
  const [events, setEvents] = useState([]);
  const task = useTask();
  const load = async () => setEvents((await api(`${path(r)}/events`)).events);
  useEffect(() => { task.run('', load); }, [r.id]); // eslint-disable-line react-hooks/exhaustive-deps
  const saved = async () => { await reload(); await load(); };
  return (
    <div className="adm-case">
      <div className="adm-stack">
        <h4>Checks</h4>
        <ul className="adm-checks">{r.checks.map((c) => <li key={c.text} className={c.ok ? 'ok' : 'no'}><span className="sr-only">{c.ok ? 'OK: ' : 'Problem: '}</span>{c.text}</li>)}</ul>
        <h4>What the citizen said</h4>
        <dl className="adm-dl">{Object.entries(r.fields || {}).map(([k, v]) => <div key={k}><dt>{label(k.replace(/^x_/, ''))}</dt><dd>{String(v)}</dd></div>)}
          {r.eligibility?.answers?.map((a) => <div key={a.label}><dt>{a.label}</dt><dd>{a.value}</dd></div>)}</dl>
        <div className="adm-row"><button onClick={() => task.run('Opening…', () => openPdf(`${path(r)}/pdf`))}>Open the letter</button>
          <span className="adm-msg">{LANG_EN[r.lang] || r.lang}, by {r.channel}</span>
          <span title={r.whatsapp_error || ''} className={`adm-pill st-${WA_STATUS[r.whatsapp_status] || 'neutral'}`}>WhatsApp {r.whatsapp_status || 'none'}</span></div>
      </div>
      <Handling key={`${r.department}${r.assignee}${r.priority}${r.due_at}${r.office_ref}`} r={r} deps={deps} task={task} onSaved={saved} />
      <Decision r={r} task={task} onSaved={saved} />
      <div className="adm-stack">
        <h4>History</h4>
        <ol className="adm-history">{events.map((e) => <li key={e.at}><small>{new Date(e.at * 1000).toLocaleString()}{e.by && `, ${e.by}`}</small>{told(e)}</li>)}</ol>
        {!events.length && <p className="adm-msg">Nothing recorded yet.</p>}
        <Status {...task} />
      </div>
    </div>
  );
}

const VIEWS = {
  open: ['Open', isOpen], overdue: ['Overdue', (r) => r.overdue], check: ['Needs a check', (r) => isOpen(r) && r.checks.some((c) => !c.ok)],
  urgent: ['Urgent', (r) => isOpen(r) && r.priority === 'urgent'], unfixed: ['Citizen says not fixed', (r) => r.citizen_fixed === 'no'], done: ['Decided', (r) => !isOpen(r)], all: ['All', () => true],
};

export function Cases() {
  const [rows, setRows] = useState(null);
  const [deps, setDeps] = useState([]);
  const [show, setShow] = useState('open');
  const [dep, setDep] = useState('');
  const [find, setFind] = useState('');
  const [open, setOpen] = useState(null);
  const task = useTask();
  const load = async () => setRows(await api('/submissions'));
  useEffect(() => { task.run('Loading…', async () => { setDeps((await api('/departments')).departments); await load(); }); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  if (!rows) return <Status {...task} />;
  const q = find.toLowerCase().replace(/[\s-]/g, '').replace(/^\+?(91|0)(?=\d{10}$)/, '');
  const inDep = rows.filter((r) => !dep || r.department === dep);
  const text = (r) => `${r.ref.replace('-', '')} ${r.mobile || ''} ${(r.fields?.applicant_name || '').replace(/\s/g, '')}`.toLowerCase();
  const list = inDep.filter((r) => (q ? text(r).includes(q) : r.id === open || VIEWS[show][1](r)))
    .sort((a, b) => (show === 'all' || show === 'done' || q ? 0 : (b.priority === 'urgent') - (a.priority === 'urgent') || a.due_at - b.due_at));
  return (
    <>
      <div className="adm-toolbar"><h2>Grievances and requests</h2><Status {...task} /></div>
      <div className="adm-row">
        <div className="adm-seg adm-wrap" role="group" aria-label="Show">{Object.entries(VIEWS).map(([k, [name, f]]) => <button key={k} className={show === k ? 'on' : ''} aria-pressed={show === k} onClick={() => { setShow(k); setOpen(null); }}>{name} {inDep.filter(f).length}</button>)}</div>
        <select value={dep} onChange={(e) => setDep(e.target.value)} aria-label="Department"><option value="">Every department</option>{deps.map((d) => <option key={d.key} value={d.key}>{d.name}</option>)}</select>
        <input type="text" value={find} onChange={(e) => setFind(e.target.value)} placeholder="Mobile, reference or name" aria-label="Find by mobile, reference or name" />
      </div>
      <div className="adm-card adm-scroll">
        <table className="adm-table">
          <thead><tr><th>Reference</th><th>Request</th><th>Citizen</th><th>Department</th><th>Due</th><th>Status</th><th /></tr></thead>
          <tbody>{list.map((r) => {
            const bad = r.checks.filter((c) => !c.ok).length;
            return (
              <Fragment key={r.id}>
                <tr>
                  <td><code>{r.ref}</code><br /><small className="adm-msg">{new Date(r.created_at).toLocaleDateString()}</small></td>
                  <td>{r.title}{r.fields?.description && <small className="adm-said">{r.fields.description}</small>}</td>
                  <td>{r.fields?.applicant_name}<br /><small className="adm-msg">{r.mobile || 'no number'}</small></td>
                  <td>{r.department_name}{r.assignee && <><br /><small className="adm-msg">{r.assignee}</small></>}</td>
                  <td>{isOpen(r) ? <>{new Date(r.due_at * 1000).toLocaleDateString()}{r.overdue && <><br /><span className="adm-pill st-critical">Overdue</span></>}</> : '–'}</td>
                  <td><span className={`adm-pill st-${STATUS_TONE[r.status]}`}>{label(r.status)}</span>{isOpen(r) && r.priority === 'urgent' && <> <span className="adm-pill st-critical">Urgent</span></>}{isOpen(r) && bad > 0 && <> <span className="adm-pill st-warning">{bad} to check</span></>}
                    {r.office_ref && <><br /><small className="adm-msg">Ack. {r.office_ref}</small></>}
                    {r.citizen_fixed && <> <span className={`adm-pill st-${r.citizen_fixed === 'yes' ? 'good' : 'critical'}`}>{r.citizen_fixed === 'yes' ? 'Citizen: fixed' : 'Citizen: not fixed'}</span></>}</td>
                  <td><button aria-expanded={open === r.id} aria-label={`${open === r.id ? 'Close' : 'Open'} ${r.ref}`} onClick={() => setOpen(open === r.id ? null : r.id)}>{open === r.id ? 'Close' : 'Open'}</button></td>
                </tr>
                {open === r.id && <tr className="adm-open"><td colSpan={7}><Case r={r} deps={deps} reload={load} /></td></tr>}
              </Fragment>
            );
          })}</tbody>
        </table>
        {!list.length && <p className="adm-msg">Nothing here.</p>}
      </div>
    </>
  );
}
