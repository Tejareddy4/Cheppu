import { useEffect, useState } from 'react';
import { createAuthClient } from '@neon/neon-js/auth';
import { LANGS } from './languages.js';
import './admin.css';
import Desk from './Desk.jsx';
import Toasts, { toast } from './components/Toasts.jsx';
import Confirm, { ask } from './components/Confirm.jsx';
import Campaigns from './Campaigns.jsx';
import Calls from './Calls.jsx';
import { Notices, Services } from './AdminInfo.jsx';
import { navigate, usePath } from './router.js';
import { Dictate } from './voice.jsx';

const KINDS = ['name', 'place', 'number', 'phone', 'free']; // backend templates.KINDS
export const LANG_EN = Object.fromEntries(LANGS.map((l) => [l.code, l.en]));
const WA_STATUS = { sent: 'good', delivered: 'good', read: 'good', failed: 'critical', error: 'critical', pending: 'neutral', skipped: 'neutral' };
let client = null;

async function token() {
  const { data } = await client.getSession();
  return data?.session?.token;
}

export async function api(path, opts = {}) {
  const url = path.startsWith('/api/') ? path : `/api/admin${path}`; // other staff APIs (/api/desk) share the sign-in
  let res;
  try {
    res = await fetch(url, { ...opts, headers: { ...(opts.headers || {}), Authorization: `Bearer ${await token()}` } });
  } catch {
    throw new Error('Could not reach the server — is the backend running?');
  }
  if (!res.ok) {
    const { detail } = await res.json().catch(() => ({}));
    throw new Error((Array.isArray(detail) ? detail.map((d) => d.msg).join('; ') : detail) || `${res.status} ${res.statusText}`);
  }
  return res.headers.get('content-type')?.includes('json') ? res.json() : res.blob();
}
export const json = (method, body) => ({ method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
export const openPdf = async (path) => window.open(URL.createObjectURL(await api(path)), '_blank');
export const fmt = (n) => (n == null ? '–' : Number(n).toLocaleString());
const money = (n) => (n == null ? '–' : `$${n < 1 ? n.toFixed(4) : n.toFixed(2)}`);
const shortDay = (d) => new Date(`${d}T00:00:00Z`).toLocaleDateString(undefined, { month: 'short', day: 'numeric', timeZone: 'UTC' });

// The busy/error state every panel needs. A failure also shows a dismissible popup, so it is never missed.
export function useTask() {
  const [busy, setBusy] = useState('');
  const [err, setErr] = useState('');
  const run = async (label, fn) => {
    setBusy(label); setErr('');
    try { return await fn(); } catch (e) { setErr(e.message); toast.push(e.message); } finally { setBusy(''); }
  };
  return { busy, err, run };
}
export const Status = ({ busy, err }) => <>{busy && <span className="adm-msg">{busy}</span>}{err && <span className="adm-err" role="alert">{err}</span>}</>;

/* ---------- charts ---------- */

export function DayBars({ data, k, title, unit }) {
  const [hover, setHover] = useState(null);
  const W = 640, H = 150, L = 34, B = 20;
  const max = Math.max(1, ...data.map((d) => d[k]));
  const top = max <= 4 ? max : Math.ceil(max / 4) * 4;
  const bw = (W - L) / data.length;
  const gap = Math.min(2, bw * 0.3);
  const y = (v) => H - (v / top) * (H - 8);
  const bar = (x, v, w) => { // rounded top, square at the baseline
    const yy = y(v), r = Math.min(4, w / 2, H - yy);
    return `M${x},${H}V${yy + r}Q${x},${yy} ${x + r},${yy}H${x + w - r}Q${x + w},${yy} ${x + w},${yy + r}V${H}Z`;
  };
  const total = data.reduce((s, d) => s + d[k], 0);
  const ticks = [...new Set([0, Math.round(top / 2), top])];
  const labels = [...new Set([0, Math.floor((data.length - 1) / 2), data.length - 1])];
  return (
    <figure className="adm-chart">
      <figcaption><span>{title}</span><b>{fmt(total)}</b></figcaption>
      <div className="adm-plot" onMouseLeave={() => setHover(null)}>
        <svg viewBox={`0 0 ${W} ${H + B}`} role="img" aria-label={`${title}: ${total} ${unit} in ${data.length} days`}>
          {ticks.map((t) => (
            <g key={t}>
              <line x1={L} x2={W} y1={y(t)} y2={y(t)} className="adm-gridline" />
              <text x={L - 6} y={y(t) + 4} textAnchor="end" className="adm-axis">{t}</text>
            </g>
          ))}
          {data.map((d, i) => d[k] > 0 && <path key={d.day} d={bar(L + i * bw + gap / 2, d[k], bw - gap)} className={`adm-bar ${hover === i ? 'hot' : ''}`} />)}
          {labels.map((i) => <text key={i} x={L + (i + 0.5) * bw} y={H + 15} textAnchor="middle" className="adm-axis">{shortDay(data[i].day)}</text>)}
          {data.map((d, i) => <rect key={d.day} x={L + i * bw} y={0} width={bw} height={H} fill="transparent" onMouseEnter={() => setHover(i)} />)}
        </svg>
        {hover != null && (
          <div className="adm-tip" style={{ left: `${((L + (hover + 0.5) * bw) / W) * 100}%` }}>
            {shortDay(data[hover].day)}<b>{fmt(data[hover][k])} {unit}</b>
          </div>
        )}
      </div>
      <details className="adm-table-view"><summary>Table</summary>
        <table className="adm-table"><tbody>{data.filter((d) => d[k]).map((d) => <tr key={d.day}><td>{d.day}</td><td>{d[k]}</td></tr>)}</tbody></table>
      </details>
    </figure>
  );
}

export function BarList({ title, rows, status }) {
  const max = Math.max(1, ...rows.map((r) => r.count));
  const total = rows.reduce((s, r) => s + r.count, 0);
  return (
    <figure className="adm-chart">
      <figcaption><span>{title}</span></figcaption>
      {!rows.length && <p className="adm-msg">No data yet</p>}
      {rows.map((r) => (
        <div key={r.name} className="adm-bl" title={`${r.name}: ${r.count} (${Math.round((r.count / total) * 100)}%)`}>
          <span className="adm-bl-name">{r.name}</span>
          <span className="adm-bl-track"><i className={status ? `st-${WA_STATUS[r.name] || 'neutral'}` : ''} style={{ width: `${(r.count / max) * 100}%` }} /></span>
          <b>{fmt(r.count)}</b>
        </div>
      ))}
    </figure>
  );
}

/* ---------- overview ---------- */

function Overview({ go }) {
  const [days, setDays] = useState(30);
  const [s, setS] = useState(null);
  const t = useTask();
  useEffect(() => { t.run('', async () => setS(await api(`/stats?days=${days}`))); }, [days]);
  if (!s) return <Status busy={t.busy || 'Loading…'} err={t.err} />;
  const T = s.totals;
  const tiles = [
    ['Forms submitted', fmt(T.submissions), `${fmt(T.all_time)} all time`, 'submissions'],
    ['Households', fmt(T.households), `${fmt(T.people)} people saved`, 'citizens'],
    ['Live forms', fmt(T.forms_live), `${fmt(T.forms)} uploaded`, 'forms'],
    ['Knowledge base', fmt(T.kb_docs), 'documents', 'knowledge'],
    ['AI calls', fmt(T.ai_calls), `${fmt(T.ai_errors)} failed`, 'ai'],
    ['AI cost', money(T.ai_cost), T.ai_cost == null ? 'set prices in AI models' : `last ${days} days`, 'ai'],
  ];
  return (
    <>
      <div className="adm-toolbar">
        <h2>Overview</h2>
        <div className="adm-seg" role="group" aria-label="Date range">
          {[7, 30, 90].map((d) => <button key={d} className={d === days ? 'on' : ''} aria-pressed={d === days} onClick={() => setDays(d)}>{d} days</button>)}
        </div>
        <Status {...t} />
      </div>
      <div className="adm-tiles">
        {tiles.map(([label, value, sub, to]) => (
          <button key={label} className="adm-tile" onClick={() => go(to)}><span>{label}</span><b>{value}</b><small>{sub}</small></button>
        ))}
      </div>
      <div className="adm-grid2">
        <div className="adm-card"><DayBars data={s.per_day} k="submissions" title="Forms submitted per day" unit="forms" /></div>
        <div className="adm-card"><DayBars data={s.per_day} k="ai_calls" title="AI calls per day" unit="calls" /></div>
      </div>
      <div className="adm-grid3">
        <div className="adm-card"><BarList title="By form" rows={s.by_form} /></div>
        <div className="adm-card"><BarList title="By language" rows={s.by_lang.map((r) => ({ ...r, name: LANG_EN[r.name] || r.name }))} /></div>
        <div className="adm-card"><BarList title="By channel" rows={s.by_channel} /></div>
        <div className="adm-card"><BarList title="WhatsApp delivery" rows={s.whatsapp} status /></div>
        <div className="adm-card"><BarList title="Household size" rows={s.household_sizes} /></div>
      </div>
      <div className="adm-card"><h3>AI usage by model</h3><AiTable rows={s.ai_models} /></div>
    </>
  );
}

function AiTable({ rows }) {
  if (!rows.length) return <p className="adm-msg">No AI calls in this period.</p>;
  return (
    <div className="adm-scroll">
      <table className="adm-table num">
        <thead><tr><th>Model</th><th>Used for</th><th>Calls</th><th>Failed</th><th>Avg time</th><th>Tokens in</th><th>Tokens out</th><th>Cost</th></tr></thead>
        <tbody>
          {rows.map((m) => (
            <tr key={m.model}>
              <td><code>{m.model}</code></td><td>{m.jobs.join(', ')}</td><td>{fmt(m.calls)}</td>
              <td className={m.errors ? 'adm-err' : ''}>{fmt(m.errors)}</td><td>{fmt(m.avg_ms)} ms</td>
              <td>{fmt(m.tokens_in)}</td><td>{fmt(m.tokens_out)}</td><td>{money(m.cost)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/* ---------- forms ---------- */

function TemplateEditor({ t, services, onSaved, onDeleted }) {
  const [d, setD] = useState(t);
  const task = useTask();
  useEffect(() => setD(t), [t]);
  const field = (i, k, v) => setD({ ...d, fields: d.fields.map((f, j) => (j === i ? { ...f, [k]: v } : f)) });
  const save = (active = t.active) => task.run('Saving and translating…', async () => {
    const body = { title: d.title, office: d.office, documents: d.documents, form_lang: d.form_lang || 'en-IN', fields: d.fields, active, service: d.service || '' };
    onSaved(await api(`/templates/${t.id}`, json('PUT', body)));
  });
  const remove = async () => {
    if (!(await ask({ title: 'Delete form', message: `Delete "${d.title}"? Its questions and PDF are removed.`, confirmLabel: 'Delete' }))) return;
    task.run('Deleting…', async () => { await api(`/templates/${t.id}`, { method: 'DELETE' }); onDeleted(t.id); });
  };
  const busy = !!task.busy;

  return (
    <div className="adm-card">
      <div className="adm-row">
        <input className="adm-title adm-grow" value={d.title} onChange={(e) => setD({ ...d, title: e.target.value })} aria-label="Form name" />
        <span className={`adm-pill ${t.active ? 'st-good' : 'st-neutral'}`}>{t.active ? 'Live' : 'Draft'}</span>
      </div>
      <div className="adm-row">
        <label>Office <input value={d.office} onChange={(e) => setD({ ...d, office: e.target.value })} /></label>
        <label title="The form then asks this service's eligibility questions first">Service <select value={d.service || ''} onChange={(e) => setD({ ...d, service: e.target.value })}>
          <option value="">None</option>{services.map((s) => <option key={s.key} value={s.key}>{s.title}</option>)}
        </select></label>
        <label>Form language <input value={d.form_lang || 'en-IN'} onChange={(e) => setD({ ...d, form_lang: e.target.value })} size={6} /></label>
        <label className="adm-grow">Documents <input value={d.documents.join(', ')} onChange={(e) => setD({ ...d, documents: e.target.value.split(',').map((s) => s.trim()).filter(Boolean) })} /></label>
      </div>
      <div className="adm-scroll">
        <table className="adm-table">
          <thead><tr><th>Key</th><th>Label</th><th>Question asked</th><th>Kind</th><th>Example</th><th title="Saved to the person's profile for next time">Profile</th><th /></tr></thead>
          <tbody>
            {d.fields.map((f, i) => (
              <tr key={f.key}>
                <td><code>{f.key}</code></td>
                <td><input value={f.label_en} onChange={(e) => field(i, 'label_en', e.target.value)} aria-label={`${f.key} label`} /></td>
                <td><input value={f.question_en} onChange={(e) => field(i, 'question_en', e.target.value)} aria-label={`${f.key} question`} /></td>
                <td><select value={f.kind} onChange={(e) => field(i, 'kind', e.target.value)} disabled={f.key === 'mobile'} aria-label={`${f.key} kind`}>{KINDS.map((k) => <option key={k}>{k}</option>)}</select></td>
                <td><input value={f.example || ''} onChange={(e) => field(i, 'example', e.target.value)} aria-label={`${f.key} example`} /></td>
                <td><input type="checkbox" checked={!!f.personal} onChange={(e) => field(i, 'personal', e.target.checked)} aria-label={`${f.key} saved to profile`} /></td>
                <td>{f.key !== 'mobile' && <button className="adm-x" title="Remove field" aria-label={`Remove ${f.key}`} onClick={() => setD({ ...d, fields: d.fields.filter((_, j) => j !== i) })}>✕</button>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="adm-row">
        <button className="adm-primary" disabled={busy} onClick={() => save()}>Save</button>
        <button disabled={busy} onClick={() => save(!t.active)}>{t.active ? 'Turn off' : 'Save and go live'}</button>
        <button disabled={busy} onClick={() => task.run('Filling preview…', () => openPdf(`/templates/${t.id}/preview`))}>Preview filled</button>
        <button disabled={busy} onClick={() => task.run('Opening…', () => openPdf(`/templates/${t.id}/pdf`))}>Original PDF</button>
        <button className="adm-danger" disabled={busy} onClick={remove}>Delete</button>
        <Status {...task} />
      </div>
    </div>
  );
}

function Forms() {
  const [list, setList] = useState([]);
  const task = useTask();
  const [services, setServices] = useState([]);
  useEffect(() => { task.run('Loading…', async () => { setServices((await api('/services')).services); setList(await api('/templates')); }); }, []);
  const rescan = () => task.run('Reading the service folders…', () => api('/api/forms/scan', { method: 'POST' }));
  const upload = (e) => {
    e.preventDefault();
    const formEl = e.target;
    task.run('AI is reading the form…', async () => {
      const t = await api('/templates', { method: 'POST', body: new FormData(formEl) });
      setList((l) => [t, ...l]);
      formEl.reset();
    });
  };
  return (
    <>
      <div className="adm-toolbar"><h2>Forms</h2><button type="button" disabled={!!task.busy} onClick={rescan} title="Reads new PDFs placed in backend/app/data/services/<service>/forms">Re-read service folder PDFs</button></div>
      <form className="adm-card adm-row" onSubmit={upload}>
        <input name="file" type="file" accept="application/pdf" required aria-label="PDF form" />
        <input name="title" placeholder="Form name (optional)" className="adm-grow" aria-label="Form name" />
        <button className="adm-primary" disabled={!!task.busy}>Upload PDF form</button>
        <Status {...task} />
      </form>
      {list.map((t) => (
        <TemplateEditor key={t.id} t={t} services={services}
          onSaved={(n) => setList((l) => l.map((x) => (x.id === n.id ? n : x)))}
          onDeleted={(id) => setList((l) => l.filter((x) => x.id !== id))} />
      ))}
      {!list.length && !task.busy && <p className="adm-msg">No forms yet. Upload a PDF: the AI finds its fields, you check them, then go live.</p>}
    </>
  );
}

/* ---------- submissions & households ---------- */

const STATUSES = ['received', 'in_progress', 'approved', 'rejected', 'closed']; // backend store.STATUSES
const REASONS = { missing_documents: 'Missing documents', not_eligible: 'Not eligible', wrong_details: 'Wrong details', duplicate: 'Duplicate', other: 'Other' };
const STANDING = { eligible: 'good', rejected: 'critical', pending: 'warning', closed: 'neutral' };
const label = (s) => s.replace(/_/g, ' ');
const standing = (status) => ({ approved: 'eligible', rejected: 'rejected', closed: 'closed' })[status] || 'pending'; // backend profiles.STANDING

// The status a citizen sees on /track, with an optional note ("Sent to MPDO", "Bring ration card").
// A rejection records why and which documents were missing: it goes into the person's profile, and Cheppu tells them
// what to bring when they apply again.
function StatusEdit({ r, task }) {
  const init = { status: r.status, note: r.status_note || '', reason: r.reason || '', missing_docs: r.missing_docs || [] };
  const [v, setV] = useState(init);
  const [saved, setSaved] = useState(init);
  const rejected = v.status === 'rejected';
  const save = () => task.run('Saving…', async () => {
    await api(`/submissions/${encodeURIComponent(r.id)}/status`, json('PUT', { ...v, reason: rejected ? v.reason || null : null }));
    setSaved(v);
  });
  const toggle = (d) => setV({ ...v, missing_docs: v.missing_docs.includes(d) ? v.missing_docs.filter((x) => x !== d) : [...v.missing_docs, d] });
  return (
    <div className="adm-status-edit">
      <div className="adm-row">
        <select value={v.status} onChange={(e) => setV({ ...v, status: e.target.value })} aria-label={`Status of ${r.ref}`}>
          {STATUSES.map((s) => <option key={s} value={s}>{label(s)}</option>)}
        </select>
        {rejected && (
          <select value={v.reason} onChange={(e) => setV({ ...v, reason: e.target.value })} aria-label={`Rejection reason for ${r.ref}`}>
            <option value="">Reason…</option>
            {Object.entries(REASONS).map(([k, t]) => <option key={k} value={k}>{t}</option>)}
          </select>
        )}
        <input value={v.note} onChange={(e) => setV({ ...v, note: e.target.value })} placeholder="Note for citizen" maxLength={300} aria-label={`Note for ${r.ref}`} />
        {JSON.stringify(v) !== JSON.stringify(saved) && <button onClick={save}>Save</button>}
      </div>
      {rejected && v.reason === 'missing_documents' && r.documents?.length > 0 && (
        <fieldset className="adm-docs"><legend>Missing documents</legend>
          {r.documents.map((d) => <label key={d}><input type="checkbox" checked={v.missing_docs.includes(d)} onChange={() => toggle(d)} /> {d}</label>)}
        </fieldset>
      )}
    </div>
  );
}

// What the person answered before applying; "Applied anyway" means an answer did not match the rules.
const CHECKED = { eligible: ['good', 'Matches'], override: ['warning', 'Applied anyway'] };
function Eligibility({ e }) {
  if (!e?.answers?.length) return <span className="adm-msg">–</span>;
  const [tone, text] = CHECKED[e.result] || ['neutral', e.result || 'Asked'];
  return (
    <details><summary><span className={`adm-pill st-${tone}`}>{text}</span></summary>
      {e.reason && <p className="adm-msg">{e.reason}</p>}
      <dl className="adm-dl">{e.answers.map((a) => <div key={a.label}><dt>{a.label}</dt><dd>{a.value}</dd></div>)}</dl>
    </details>
  );
}

function Submissions() {
  const [mobile, setMobile] = useState('');
  const [rows, setRows] = useState([]);
  const task = useTask();
  const load = (e) => {
    e?.preventDefault();
    const m = mobile.trim();
    task.run('Loading…', async () => setRows(await api(`/submissions${m ? `?mobile=${encodeURIComponent(m)}` : ''}`)));
  };
  useEffect(() => { load(); }, []);
  return (
    <>
      <div className="adm-toolbar"><h2>Submissions</h2></div>
      <form className="adm-card adm-row" onSubmit={load}>
        <input placeholder="Filter by mobile number" value={mobile} onChange={(e) => setMobile(e.target.value)} inputMode="tel" aria-label="Mobile number" />
        <button className="adm-primary">Search</button>
        <Status {...task} />
      </form>
      <div className="adm-card adm-scroll">
        <table className="adm-table">
          <thead><tr><th>When</th><th>Ref</th><th>Form</th><th>Mobile</th><th>Language</th><th>Channel</th><th>WhatsApp</th><th>Eligibility</th><th>Status</th><th>Details</th><th /></tr></thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id}>
                <td>{new Date(r.created_at).toLocaleString()}</td>
                <td><code>{r.ref}</code></td>
                <td>{r.title}</td>
                <td>{r.mobile}</td>
                <td>{LANG_EN[r.lang] || r.lang}</td>
                <td>{r.channel}</td>
                <td title={r.whatsapp_error || ''}><span className={`adm-pill st-${WA_STATUS[r.whatsapp_status] || 'neutral'}`}>{r.whatsapp_status || '–'}</span></td>
                <td><Eligibility e={r.eligibility} /></td>
                <td><StatusEdit r={r} task={task} /></td>
                <td><details><summary>{Object.keys(r.fields || {}).length} fields</summary><pre>{JSON.stringify(r.fields, null, 1)}</pre></details></td>
                <td><button onClick={() => task.run('Opening…', () => openPdf(`/submissions/${encodeURIComponent(r.id)}/pdf`))}>PDF</button></td>
              </tr>
            ))}
          </tbody>
        </table>
        {!rows.length && !task.busy && <p className="adm-msg">No submissions.</p>}
      </div>
    </>
  );
}

function Households() {
  const [mobile, setMobile] = useState('');
  const [house, setHouse] = useState(null);
  const [subs, setSubs] = useState([]);
  const task = useTask();
  const load = (e) => {
    e.preventDefault();
    const m = mobile.trim();
    task.run('Loading…', async () => {
      setHouse(await api(`/households/${encodeURIComponent(m)}`));
      setSubs(await api(`/submissions?mobile=${encodeURIComponent(m)}`));
    });
  };
  return (
    <>
      <div className="adm-toolbar"><h2>Citizen profiles</h2></div>
      <form className="adm-card adm-row" onSubmit={load}>
        <input placeholder="Mobile number" value={mobile} onChange={(e) => setMobile(e.target.value)} inputMode="tel" required aria-label="Mobile number" />
        <button className="adm-primary">Open household</button>
        <Status {...task} />
      </form>
      {!house && <p className="adm-msg">Up to 4 people are saved per mobile number. Each profile shows their applications and eligibility per service; their details fill the next form automatically, and after a rejection Cheppu tells them what to bring next time.</p>}
      {house && (
        <>
          <p className="adm-msg">{house.mobile}: {house.members.length} of {house.max_members} people saved · {subs.length} forms submitted</p>
          <div className="adm-grid2">
            {house.members.map((m) => (
              <div key={m.id} className="adm-card">
                <h3>{m.name}</h3>
                <h4>Eligibility by service</h4>
                {!m.eligibility.length && <p className="adm-msg">No applications yet.</p>}
                {m.eligibility.map((e) => (
                  <div key={e.request_type} className="adm-elig">
                    <span className={`adm-pill st-${STANDING[e.standing]}`}>{e.standing}</span> <b>{e.title}</b>
                    <small> · {e.tries} application{e.tries > 1 ? 's' : ''}, last {new Date(e.applied).toLocaleDateString()} · {e.ref}</small>
                    {e.standing === 'rejected' && (
                      <p className="adm-msg">{REASONS[e.reason] || 'No reason recorded'}{e.missing_docs.length > 0 && `: needs ${e.missing_docs.join(', ')}`}{e.note && ` (${e.note})`}</p>
                    )}
                  </div>
                ))}
                <details><summary>Saved details (fill the next form automatically)</summary>
                  <dl className="adm-dl">{Object.entries(m.details).map(([k, v]) => <div key={k}><dt>{label(k)}</dt><dd>{String(v)}</dd></div>)}</dl>
                </details>
                <details><summary>All applications ({m.history.length})</summary>
                  <table className="adm-table"><tbody>{m.history.map((h) => (
                    <tr key={h.id}><td>{new Date(h.created_at).toLocaleDateString()}</td><td>{h.ref}</td><td>{h.request_type ? label(h.request_type) : ''}</td>
                      <td><span className={`adm-pill st-${STANDING[standing(h.status)]}`}>{label(h.status)}</span></td></tr>
                  ))}</tbody></table>
                </details>
              </div>
            ))}
            {!house.members.length && <p className="adm-msg">Nobody saved on this number yet.</p>}
          </div>
        </>
      )}
    </>
  );
}

/* ---------- meetings ---------- */

const emptyAgenda = () => ({ name: '', description: '' });
const prettyDate = (d) => { try { return new Date(`${d}T00:00:00`).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' }); } catch { return d; } };
const prettyTime = (t) => {
  const [h, m] = String(t || '').split(':').map(Number);
  if (!Number.isFinite(h)) return t;
  const ampm = h >= 12 ? 'PM' : 'AM';
  return `${h % 12 || 12}:${String(Number.isFinite(m) ? m : 0).padStart(2, '0')} ${ampm}`;
};

function Meetings() {
  const [ms, setMs] = useState(null);
  const [open, setOpen] = useState(null);
  const [editId, setEditId] = useState(null); // the meeting loaded into the form, or null to add a new one
  const [f, setF] = useState({ name: '', description: '', date: '', time: '', agenda: [emptyAgenda()] });
  const task = useTask();
  useEffect(() => { task.run('Loading…', async () => setMs(await api('/meetings'))); }, []);

  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });
  const setAg = (i, k) => (e) => setF({ ...f, agenda: f.agenda.map((a, n) => (n === i ? { ...a, [k]: e.target.value } : a)) });
  const addRow = () => setF({ ...f, agenda: [...f.agenda, emptyAgenda()] });
  const delRow = (i) => setF({ ...f, agenda: f.agenda.length > 1 ? f.agenda.filter((_, n) => n !== i) : [emptyAgenda()] });
  const blank = () => setF({ name: '', description: '', date: '', time: '', agenda: [emptyAgenda()] });

  const startEdit = (m) => {
    setEditId(m.id);
    setOpen(null);
    setF({ name: m.name, description: m.description, date: m.date, time: m.time,
           agenda: m.agenda.length ? m.agenda.map((a) => ({ name: a.name || '', description: a.description || '' })) : [emptyAgenda()] });
    window.scrollTo({ top: 0, behavior: 'smooth' }); // the form sits at the top of the page
  };
  const submit = (e) => {
    e.preventDefault();
    const body = { ...f, agenda: f.agenda.filter((a) => a.name.trim() || a.description.trim()) };
    task.run(editId ? 'Saving changes…' : 'Adding meeting…', async () => {
      await api(editId ? `/meetings/${editId}` : '/meetings', json(editId ? 'PUT' : 'POST', body));
      setEditId(null);
      blank();
      setMs(await api('/meetings'));
    });
  };
  const remove = async (m) => {
    if (!(await ask({ title: 'Remove meeting', message: `Remove "${m.name}" and its knowledge-base document?`, confirmLabel: 'Remove' }))) return;
    task.run('Removing…', async () => {
      await api(`/meetings/${m.id}`, { method: 'DELETE' });
      if (editId === m.id) { setEditId(null); blank(); } // the form was editing what is now gone
      setOpen((o) => (o?.id === m.id ? null : o));
      setMs(await api('/meetings'));
    });
  };

  if (!ms) return <Status {...task} />;
  return (
    <>
      <div className="adm-toolbar"><h2>Meetings</h2><Status {...task} /></div>
      {!ms.enabled && <p className="adm-msg">No Neon database or Gemini key: meetings are still saved, but citizens cannot ask about them by voice.</p>}
      <form className="adm-card" onSubmit={submit}>
        <h3>{editId ? `Edit meeting — ${f.name}` : 'Add a meeting'}</h3>
        <input value={f.name} onChange={set('name')} placeholder="Meeting name, e.g. Gram Sabha" required aria-label="Meeting name" />
        <div className="adm-row">
          <input type="date" value={f.date} onChange={set('date')} required aria-label="Meeting date" />
          <input type="time" value={f.time} onChange={set('time')} required aria-label="Meeting time" />
        </div>
        <textarea value={f.description} onChange={set('description')} rows={3} placeholder="What the meeting is about" aria-label="Meeting description" />
        <h3>Agenda</h3>
        {f.agenda.map((a, i) => (
          <div className="adm-row" key={i}>
            <span className="adm-msg">{i + 1}.</span>
            <input value={a.name} onChange={setAg(i, 'name')} placeholder="Item, e.g. Pension review" aria-label={`Agenda item ${i + 1}`} />
            <input value={a.description} onChange={setAg(i, 'description')} placeholder="Description" aria-label={`Agenda item ${i + 1} description`} />
            <button type="button" className="adm-x" onClick={() => delRow(i)} aria-label={`Remove agenda item ${i + 1}`}>✕</button>
          </div>
        ))}
        <div className="adm-row">
          <button type="button" onClick={addRow}>+ Agenda row</button>
          <button className="adm-primary" disabled={!!task.busy}>{editId ? 'Save changes' : 'Add meeting'}</button>
          {editId && <button type="button" onClick={() => { setEditId(null); blank(); }}>Cancel edit</button>}
        </div>
        <small className="adm-msg">{editId
          ? 'Saving updates the meeting and re-indexes its knowledge-base document (also when the name changed).'
          : 'Adding a meeting also indexes it into the knowledge base, so citizens can ask about it.'}</small>
      </form>
      <div className="adm-card adm-scroll">
        <table className="adm-table">
          <thead><tr><th>S.No</th><th>Name</th><th>Description</th><th>Date</th><th>Time</th><th /></tr></thead>
          <tbody>
            {/* The open meeting expands as a row of its own: the list never closes or jumps. */}
            {ms.meetings.flatMap((m, i) => [
              <tr key={m.id}>
                <td>{i + 1}</td>
                <td><b>{m.name}</b></td>
                <td title={m.description}>{m.description.length > 40 ? `${m.description.slice(0, 40)}…` : m.description}</td>
                <td>{prettyDate(m.date)}</td>
                <td>{prettyTime(m.time)}</td>
                <td><div className="adm-row"><button onClick={() => startEdit(m)}>Edit</button><button onClick={() => setOpen(open?.id === m.id ? null : m)}>{open?.id === m.id ? 'Hide' : 'View'}</button><button className="adm-danger" onClick={() => remove(m)}>Remove</button></div></td>
              </tr>,
              open?.id === m.id && (
                <tr key={`${m.id}-open`}>
                  <td colSpan={6} className="adm-opencell">
                    <p className="adm-msg">{prettyDate(open.date)} at {prettyTime(open.time)}</p>
                    {open.description && <p>{open.description}</p>}
                    {!!open.agenda.length && (
                      <table className="adm-table">
                        <thead><tr><th>S.No</th><th>Item</th><th>Description</th></tr></thead>
                        <tbody>
                          {open.agenda.map((a, i) => <tr key={i}><td>{i + 1}</td><td><b>{a.name}</b></td><td>{a.description}</td></tr>)}
                        </tbody>
                      </table>
                    )}
                  </td>
                </tr>
              ),
            ])}
          </tbody>
        </table>
        {!ms.meetings.length && <p className="adm-msg">No meetings yet.</p>}
      </div>
    </>
  );
}

/* ---------- knowledge base ---------- */

function KnowledgeBase() {
  const [kb, setKb] = useState(null);
  const [open, setOpen] = useState(null);
  const [q, setQ] = useState({ query: '', lang: 'en-IN', answer: true });
  const [res, setRes] = useState(null);
  const task = useTask();
  const search = useTask();
  const load = () => task.run('Loading…', async () => setKb(await api('/kb')));
  useEffect(() => { load(); }, []);

  const add = (e) => {
    e.preventDefault();
    const formEl = e.target;
    task.run('Reading and indexing…', async () => {
      await api('/kb', { method: 'POST', body: new FormData(formEl) });
      formEl.reset();
      setKb(await api('/kb'));
    });
  };
  const view = (source) => (open?.source === source ? setOpen(null) : task.run('Opening…', async () => setOpen(await api(`/kb/doc?source=${encodeURIComponent(source)}`))));
  const remove = async (source) => {
    if (!(await ask({ title: 'Remove document', message: `Remove "${source}" from the knowledge base? Citizens can no longer ask about it.`, confirmLabel: 'Remove' }))) return;
    task.run('Removing…', async () => {
      await api(`/kb?source=${encodeURIComponent(source)}`, { method: 'DELETE' });
      setOpen(null);
      setKb(await api('/kb'));
    });
  };
  const sync = () => task.run('Indexing built-in checklists…', async () => { await api('/kb/sync', { method: 'POST' }); setKb(await api('/kb')); });
  const testQuestion = (e) => { e.preventDefault(); search.run('Searching…', async () => setRes(await api('/kb/search', json('POST', q)))); };

  if (!kb) return <Status {...task} />;
  return (
    <>
      <div className="adm-toolbar"><h2>Knowledge base</h2><Status {...task} /></div>
      {!kb.enabled && <p className="adm-card adm-err">The knowledge base needs DATABASE_URL (Neon) and a Gemini key.</p>}
      <p className="adm-msg">Cheppu answers citizens' questions ("which documents do I need?") only from these documents, in the app and on the phone line.</p>
      <div className="adm-grid2">
        <form className="adm-card" onSubmit={add}>
          <h3>Add a document</h3>
          <input name="file" type="file" accept=".pdf,.md,.txt,application/pdf,text/plain,text/markdown" aria-label="Document file" />
          <input name="name" placeholder="Name (optional for files)" aria-label="Document name" />
          <textarea name="text" rows={5} placeholder="…or paste text: circulars, office timings, fees, document checklists" aria-label="Document text" />
          <div className="adm-row">
            <button className="adm-primary" disabled={!!task.busy || !kb.enabled}>Add to knowledge base</button>
            <button type="button" disabled={!!task.busy || !kb.enabled} onClick={sync}>Re-index built-in checklists</button>
          </div>
          <small className="adm-msg">The same name replaces the old version. Scanned PDFs need a text layer.</small>
        </form>
        <form className="adm-card" onSubmit={testQuestion}>
          <h3>Test a question</h3>
          <input value={q.query} onChange={(e) => setQ({ ...q, query: e.target.value })} placeholder="Which documents do I need for a pension?" required aria-label="Question" />
          <div className="adm-row">
            <select value={q.lang} onChange={(e) => setQ({ ...q, lang: e.target.value })} aria-label="Answer language">{LANGS.map((l) => <option key={l.code} value={l.code}>{l.en}</option>)}</select>
            <label><input type="checkbox" checked={q.answer} onChange={(e) => setQ({ ...q, answer: e.target.checked })} /> Spoken answer</label>
            <button className="adm-primary" disabled={!!search.busy || !kb.enabled}>Ask</button>
            <Status {...search} />
          </div>
          {res && (
            <>
              {res.answer && <blockquote className="adm-answer">{res.answer}</blockquote>}
              {res.hits.map((h, i) => (
                <details key={i} className="adm-hit"><summary><span className="adm-score">{Math.round(h.score * 100)}% match</span> {h.source}</summary><p>{h.text}</p></details>
              ))}
            </>
          )}
        </form>
      </div>
      <div className="adm-card adm-scroll">
        <table className="adm-table">
          <thead><tr><th>Document</th><th>Pieces</th><th>Size</th><th /></tr></thead>
          <tbody>
            {/* The open document expands as a row of its own: the list stays put. */}
            {kb.docs.flatMap((d) => [
              <tr key={d.source}>
                <td>{d.source}</td><td>{d.chunks}</td><td>{fmt(Math.max(1, Math.round(d.chars / 1000)))}k chars</td>
                <td><div className="adm-row"><button onClick={() => view(d.source)}>{open?.source === d.source ? 'Hide' : 'View'}</button><button className="adm-danger" onClick={() => remove(d.source)}>Remove</button></div></td>
              </tr>,
              open?.source === d.source && (
                <tr key={`${d.source}-open`}>
                  <td colSpan={4} className="adm-opencell">
                    {open.chunks.map((c, i) => <pre key={i} className="adm-chunk">{c}</pre>)}
                  </td>
                </tr>
              ),
            ])}
          </tbody>
        </table>
        {!kb.docs.length && <p className="adm-msg">No documents yet.</p>}
      </div>
    </>
  );
}

/* ---------- AI models ---------- */

function AiModels() {
  const [v, setV] = useState(null);
  const [models, setModels] = useState({});
  const [keys, setKeys] = useState({});
  const [prices, setPrices] = useState([]);
  const [newKey, setNewKey] = useState('');
  const task = useTask();
  const take = (x) => {
    setV(x);
    setModels(Object.fromEntries(Object.entries(x.models).map(([j, m]) => [j, m.custom ? m.value : ''])));
    setKeys({});
    setPrices(Object.entries(x.prices).map(([model, p]) => ({ model, ...p })));
  };
  useEffect(() => { task.run('Loading…', async () => take(await api('/ai'))); }, []);
  const save = (extraKeys = {}) => task.run('Saving…', async () => {
    const body = { models, keys: { ...keys, ...extraKeys }, prices: Object.fromEntries(prices.filter((p) => p.model.trim()).map((p) => [p.model.trim(), { in: +p.in || 0, out: +p.out || 0 }])) };
    take(await api('/ai', json('PUT', body)));
  });
  const makeKey = async () => {
    if (!(await ask({ title: 'New API key', message: 'Make a new API key? The old key stops working immediately.', confirmLabel: 'Make key', danger: false }))) return;
    task.run('Creating…', async () => {
      setNewKey((await api('/ai/kb-key', { method: 'POST' })).key);
      take(await api('/ai'));
    });
  };
  const setPrice = (i, k, val) => setPrices(prices.map((x, j) => (j === i ? { ...x, [k]: val } : x)));
  if (!v) return <Status {...task} />;
  const S = v.status;
  const usedModels = [...new Set(Object.entries(v.models).filter(([j]) => j !== 'voice').flatMap(([, m]) => m.value.split(',').map((s) => s.trim())).filter(Boolean))];

  return (
    <>
      <div className="adm-toolbar">
        <h2>AI models</h2>
        <span className={`adm-pill ${S.llm === 'none' ? 'st-critical' : 'st-good'}`}>Language: {S.llm}</span>
        <span className="adm-pill st-neutral">Speech: {S.speech}</span>
        {S.mock && <span className="adm-pill st-warning">Mock mode: no AI keys</span>}
        <Status {...task} />
      </div>
      <div className="adm-card">
        <h3>Model for each job</h3>
        <p className="adm-msg">Empty uses the .env default. A comma-separated list is a fallback chain: the next model is tried when one is busy. Changes apply at once.</p>
        <div className="adm-scroll">
          <table className="adm-table">
            <thead><tr><th>Job</th><th>Model</th><th>Now using</th></tr></thead>
            <tbody>
              {Object.entries(v.models).map(([job, m]) => (
                <tr key={job}>
                  <td>{m.label}{m.chain && <small className="adm-msg"> · chain</small>}</td>
                  <td><input value={models[job] || ''} placeholder={m.default} onChange={(e) => setModels({ ...models, [job]: e.target.value })} aria-label={`${m.label} model`} /></td>
                  <td><code>{m.value}</code></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
      <div className="adm-grid2">
        <div className="adm-card">
          <h3>API keys</h3>
          <p className="adm-msg">Stored in the database, never shown again. Empty keeps the current key.</p>
          {Object.entries(v.keys).map(([k, x]) => (
            <div key={k} className="adm-keyrow">
              <span>{x.label}<small className="adm-msg">{x.masked ? `${x.masked} · from ${x.source}` : 'not set'}</small></span>
              <input type="password" autoComplete="off" placeholder="New key" value={keys[k] || ''} onChange={(e) => setKeys({ ...keys, [k]: e.target.value })} aria-label={`${x.label} key`} />
              {x.source === 'admin' && <button type="button" title="Go back to the .env key" onClick={() => save({ [k]: null })}>Reset</button>}
            </div>
          ))}
        </div>
        <div className="adm-card">
          <h3>Prices (USD per 1M tokens)</h3>
          <p className="adm-msg">Used for the cost on the Overview. Copy them from the provider's price page.</p>
          {!!prices.length && (
            <table className="adm-table">
              <thead><tr><th>Model</th><th>Input</th><th>Output</th><th /></tr></thead>
              <tbody>
                {prices.map((p, i) => (
                  <tr key={i}>
                    <td><input list="adm-models" value={p.model} onChange={(e) => setPrice(i, 'model', e.target.value)} aria-label="Model" /></td>
                    <td><input type="number" step="any" min="0" value={p.in} onChange={(e) => setPrice(i, 'in', e.target.value)} aria-label="Input price" /></td>
                    <td><input type="number" step="any" min="0" value={p.out} onChange={(e) => setPrice(i, 'out', e.target.value)} aria-label="Output price" /></td>
                    <td><button className="adm-x" aria-label="Remove price" onClick={() => setPrices(prices.filter((_, j) => j !== i))}>✕</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <datalist id="adm-models">{usedModels.map((m) => <option key={m} value={m} />)}</datalist>
          <div><button type="button" onClick={() => setPrices([...prices, { model: '', in: '', out: '' }])}>Add price</button></div>
        </div>
      </div>
      <div className="adm-row"><button className="adm-primary" disabled={!!task.busy} onClick={() => save()}>Save AI settings</button></div>

      <div className="adm-card">
        <h3>Knowledge base API for AI models and agents</h3>
        <p className="adm-msg">Other AI models and agents can search Cheppu's knowledge base with a key. {v.kb_key ? 'A key is active.' : 'No key yet.'}</p>
        <div><button onClick={makeKey}>{v.kb_key ? 'Replace API key' : 'Create API key'}</button></div>
        {newKey && <p className="adm-newkey">Copy this key now. It is shown only once: <code>{newKey}</code></p>}
        <pre className="adm-code">{`curl -X POST ${location.origin}/api/agent/kb/search \\
  -H "X-API-Key: ${newKey || '<your key>'}" -H "Content-Type: application/json" \\
  -d '{"query": "documents for old age pension", "k": 4, "answer": true, "lang": "en-IN"}'

# {"hits": [{"source": "...", "text": "...", "score": 0.82}], "answer": "..."}`}</pre>
      </div>
    </>
  );
}

function WhatsApp() {
  const [connection, setConnection] = useState(null);
  const { busy, err, run } = useTask();
  const refresh = () => run('Checking connection...', async () => {
    setConnection(await api('/api/whatsapp/connection'));
  });
  const link = () => run('Getting QR code...', async () => {
    setConnection(await api('/api/whatsapp/connection/link', { method: 'POST' }));
  });
  useEffect(() => { refresh(); }, []);
  useEffect(() => {
    if (connection?.state !== 'connecting') return;
    let stopped = false;
    let timer;
    const poll = async () => {
      const next = await run('Refreshing connection...', () => api('/api/whatsapp/connection'));
      if (!stopped) {
        setConnection(next || null);
        timer = setTimeout(poll, 10000);
      }
    };
    timer = setTimeout(poll, 10000);
    return () => { stopped = true; clearTimeout(timer); };
  }, [connection?.state]);
  return <section className="adm-card">
    <h1>WhatsApp connection</h1>
    <p role="status">{connection?.state === 'open' ? 'Connected' : `State: ${connection?.state || 'checking'}`}</p>
    <p>On your phone, open WhatsApp, then Linked devices, then Link a device. Scan the QR code below. The code and connection status refresh automatically.</p>
    <button disabled={!!busy} onClick={refresh}>Refresh status</button>
    {connection?.state !== 'open' && <button disabled={!!busy} onClick={link}>Show QR code</button>}
    <Status busy={busy} err={err} />
    {connection?.qr && <img src={connection.qr} alt="WhatsApp device linking QR code" width="280" height="280" style={{ maxWidth: '100%', height: 'auto' }} />}
    {connection?.pairing_code && <p>Pairing code: <strong>{connection.pairing_code}</strong></p>}
    {connection && connection.state !== 'open' && !connection.qr && !busy && <p>If the QR code has not appeared or has expired, select Show QR code again.</p>}
  </section>;
}

/* ---------- sign-in and shell ---------- */

function SignIn({ onDone }) {
  const [mode, setMode] = useState('in');
  const [f, setF] = useState({ name: '', email: '', password: '', otp: '' });
  const [msg, setMsg] = useState('');
  const [busy, setBusy] = useState(false);
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });

  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    setMsg('');
    try {
      const r = mode === 'up' ? await client.signUp.email({ name: f.name, email: f.email, password: f.password })
        : mode === 'otp' ? await client.emailOtp.verifyEmail({ email: f.email, otp: f.otp })
        : await client.signIn.email({ email: f.email, password: f.password });
      if (r.error) {
        if (mode === 'in' && (r.error.status === 403 || /verif/i.test(r.error.message || ''))) {
          await client.emailOtp.sendVerificationOtp?.({ email: f.email, type: 'email-verification' });
          setMode('otp'); setMsg('Email not verified. Enter the code sent to your email.'); return;
        }
        // The specific reason plus a generic hint, so the user always knows what to do next.
        const why = r.error.message || `Request failed (${r.error.status || 'network error'})`;
        setMsg(`${why} — please check your details and try again, or contact the office admin.`);
        return;
      }
      if (mode === 'up') { setMode('otp'); setMsg('Enter the code sent to your email.'); return; }
      if (mode === 'otp') { setMode('in'); setMsg('Email verified. Sign in.'); return; }
      onDone();
    } catch (err) {
      // Network/server failures used to fail with no message at all; always show something.
      setMsg(`Could not reach the sign-in service (${err.message || 'network error'}). Check your connection and try again.`);
    } finally {
      setBusy(false);
    }
  };

  return (
    <form className="adm-card adm-login" onSubmit={submit}>
      <h1>Cheppu admin</h1>
      {mode === 'up' && <input placeholder="Name" value={f.name} onChange={set('name')} required aria-label="Name" />}
      <input type="email" placeholder="Email" value={f.email} onChange={set('email')} required autoComplete="email" aria-label="Email" />
      {mode === 'otp'
        ? <input placeholder="Code" value={f.otp} onChange={set('otp')} required inputMode="numeric" autoComplete="one-time-code" aria-label="Code" />
        : <input type="password" placeholder="Password" value={f.password} onChange={set('password')} required minLength={8} autoComplete={mode === 'up' ? 'new-password' : 'current-password'} aria-label="Password" />}
      <button className="adm-primary" disabled={busy}>{busy ? 'Signing in…' : mode === 'up' ? 'Create account' : mode === 'otp' ? 'Verify' : 'Sign in'}</button>
      {msg && <p className="adm-err" role="alert">{msg}</p>}
      {mode !== 'otp' && <button type="button" className="adm-link" onClick={() => setMode(mode === 'in' ? 'up' : 'in')}>{mode === 'in' ? 'New admin? Create account' : 'Have an account? Sign in'}</button>}
    </form>
  );
}

const NAV = [
  ['Every day', ['overview', 'Overview'], ['desk', 'Front desk'], ['submissions', 'Submissions'], ['citizens', 'Citizen profiles']],
  ['What people are told', ['services', 'Services'], ['forms', 'Forms'], ['notices', 'Notices and orders'], ['meetings', 'Meetings'], ['knowledge', 'Knowledge base']],
  ['Phone and AI', ['whatsapp', 'WhatsApp'], ['calls', 'Calls'], ['campaigns', 'Campaigns'], ['ai', 'AI models']],
];
const PAGES = { overview: Overview, desk: Desk, services: Services, notices: Notices, meetings: Meetings, calls: Calls, campaigns: Campaigns, forms: Forms, submissions: Submissions, citizens: Households, knowledge: KnowledgeBase, ai: AiModels, whatsapp: WhatsApp };
const OLD = { subs: 'submissions', house: 'citizens', kb: 'knowledge' }; // bookmarks from when pages were /admin#subs

export default function Admin() {
  const [state, setState] = useState('loading');
  const [me, setMe] = useState(null);
  const [err, setErr] = useState('');
  const section = usePath().split('/')[2] || 'overview';
  const tab = PAGES[section] ? section : 'overview';
  const go = (t) => navigate(`/admin/${t}`);
  const title = NAV.flatMap((g) => g.slice(1)).find(([id]) => id === tab)[1];
  useEffect(() => {
    const old = location.hash.slice(1);
    if (PAGES[OLD[old] || old]) history.replaceState(null, '', `/admin/${OLD[old] || old}`), navigate(location.href);
  }, []);
  useEffect(() => { document.title = `${title} · Cheppu admin`; }, [title]);

  const check = async () => {
    const { data } = await client.getSession();
    if (!data?.session) return setState('signin');
    try { setMe(await api('/me')); setState('in'); } catch (e) { setErr(e.message); toast.push(e.message); setState('denied'); }
  };

  useEffect(() => {
    fetch('/api/admin/config').then((r) => r.json()).then(({ auth_url }) => {
      if (!auth_url) { setState('off'); return; }
      client = createAuthClient(auth_url);
      check();
    }).catch((e) => { setErr(e.message); toast.push(e.message); setState('off'); });
  }, []);

  const out = async () => { await client.signOut(); setMe(null); setState('signin'); };
  const Page = PAGES[tab];

  if (state !== 'in') {
    return (
      <div className="adm adm-center">
        <Toasts />
        {state === 'loading' && <p className="adm-msg">Loading…</p>}
        {state === 'off' && <p className="adm-card">Admin login is not set up. Set NEON_AUTH_URL and ADMIN_EMAILS in .env. {err}</p>}
        {state === 'signin' && <SignIn onDone={check} />}
        {state === 'denied' && <div className="adm-card"><p>This account cannot use admin: {err}</p><button onClick={out}>Sign out</button></div>}
      </div>
    );
  }
  return (
    <div className="adm adm-shell">
      <Toasts />
      <Confirm />
      <nav className="adm-side" aria-label="Admin">
        <a className="adm-brand" href="/">Cheppu <small>admin</small></a>
        {NAV.map(([group, ...items]) => (
          <div key={group} className="adm-group"><small>{group}</small>
            {items.map(([id, name]) => <a key={id} href={`/admin/${id}`} aria-current={tab === id ? 'page' : undefined}>{name}</a>)}
          </div>
        ))}
        <div className="adm-me"><small title={me?.email}>{me?.email}</small><button onClick={out}>Sign out</button></div>
      </nav>
      <main className="adm-main" key={tab}><Page go={go} /><Dictate /></main>
    </div>
  );
}
