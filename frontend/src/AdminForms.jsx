import { useEffect, useId, useState } from 'react';
import { LANGS } from './languages.js';
import { ask } from './components/Confirm.jsx';
import { Status, api, json, openPdf, useTask } from './Admin.jsx';
import { Drawer, Empty, PageHead, Pager, Search, Tabs, useUnsavedGuard } from './AdminUi.jsx';
import './services.css';

const KINDS = ['name', 'place', 'number', 'phone', 'free']; // backend templates.KINDS
const LANG_NAME = Object.fromEntries(LANGS.map((l) => [l.code, l.en]));
const PAGE = 15;

const seed = (t) => ({ title: t.title, description: t.description || '',office: t.office, service: t.service || '', form_lang: t.form_lang || 'en-IN', documents: t.documents.join('\n'), fields: t.fields });
const asked = (fields) => fields.filter((f) => f.key !== 'mobile'); // the mobile question is always added, so it does not count
const Pill = ({ live }) => <span className={`adm-pill ${live ? 'st-good' : 'st-neutral'}`}>{live ? 'Live' : 'Draft'}</span>;

// The editor is the drawer itself so its footer can save, publish and delete what is typed in it.
function TemplateEditor({ t, services, onSaved, onDeleted, onClose }) {
  const [d, setD] = useState(() => seed(t));
  const [said, setSaid] = useState('');
  const task = useTask();
  useEffect(() => setD(seed(t)), [t]);
  const dirty = JSON.stringify(d) !== JSON.stringify(seed(t));
  useUnsavedGuard(dirty, t.title);
  const busy = !!task.busy;
  const empty = !asked(d.fields).length;

  const edit = (x) => { setSaid(''); setD((p) => ({ ...p, ...x })); };
  const field = (i, k, v) => edit({ fields: d.fields.map((f, j) => (j === i ? { ...f, [k]: v } : f)) });
  const move = (i, by) => { const fields = [...d.fields]; fields.splice(i + by, 0, fields.splice(i, 1)[0]); edit({ fields }); };
  const close = async () => {
    if (dirty && !(await ask({ title: 'Not saved yet', message: `"${t.title}" has changes you have not saved. Close without saving?`, confirmLabel: 'Close without saving' }))) return;
    onClose();
  };
  const save = (active, words) => task.run('Saving and translating…', async () => {
    const body = { title: d.title, description: d.description, office: d.office, documents: d.documents.split('\n').map((x) => x.trim()).filter(Boolean), fields: d.fields, active, service: d.service, form_lang: d.form_lang };
    onSaved(await api(`/templates/${t.id}`, json('PUT', body)));
    setSaid(words);
  });
  const remove = async () => {
    if (!(await ask({ title: 'Delete form', message: `Delete "${t.title}"? Its questions and PDF are removed, and people can no longer choose it.`, confirmLabel: 'Delete' }))) return;
    task.run('Deleting…', async () => { await api(`/templates/${t.id}`, { method: 'DELETE' }); onDeleted(t.id); });
  };

  return (
    <Drawer title={<>{t.title} <Pill live={t.active} /></>} onClose={close} footer={<>
      <button type="button" className="adm-primary" disabled={busy || !d.title.trim()} onClick={() => save(t.active, 'Saved.')}>{t.active ? 'Save changes' : 'Save draft'}</button>
      {t.active
        ? <button type="button" disabled={busy || !d.title.trim()} onClick={() => save(false, 'Taken offline. It is a draft now.')}>Take offline</button>
        : <button type="button" disabled={busy || empty || !d.title.trim()} onClick={() => save(true, 'It is live now.')}>Make live</button>}
      {dirty ? <span className="svc-dirty" role="status">Not saved yet</span> : said && <span className="adm-msg" role="status">{said}</span>}
      <Status {...task} />
      <button type="button" className="adm-danger svc-end" disabled={busy} onClick={remove}>Delete</button>
    </>}>
      <div className={`svc-state ${t.active ? 'live' : 'draft'}`}>
        <Pill live={t.active} />
        <p>{t.active
          ? 'Live: people can choose this form when they ask for help. Changes you save apply at once. Take it offline to stop people using it.'
          : 'Draft: only the office sees it, so nobody can use it yet. Check the questions and the preview below, then make it live.'}</p>
      </div>

      <section className="svc-sec"><h4>Details</h4>
        <label className="adm-field">Form name<input type="text" value={d.title} onChange={(e) => edit({ title: e.target.value })} maxLength={200} required /></label>
        <label className="adm-field">What this form is for<textarea rows={2} value={d.description} onChange={(e) => edit({ description: e.target.value })} maxLength={500} placeholder="For widows who want to start a monthly pension" /></label>
        <small className="adm-msg">Cheppu reads this to pick the right form when someone describes a problem.</small>
        <div className="adm-limits">
          <label className="adm-field">Office<input type="text" value={d.office} onChange={(e) => edit({ office: e.target.value })} /></label>
          <label className="adm-field">Linked service<select value={d.service} onChange={(e) => edit({ service: e.target.value })}>
            <option value="">None</option>{services.map((s) => <option key={s.key} value={s.key}>{s.title}</option>)}</select></label>
          <label className="adm-field">Language the PDF is printed in<select value={d.form_lang} onChange={(e) => edit({ form_lang: e.target.value })}>
            {!LANG_NAME[d.form_lang] && <option value={d.form_lang}>{d.form_lang}</option>}{LANGS.map((l) => <option key={l.code} value={l.code}>{l.en}</option>)}</select></label>
        </div>
        <small className="adm-msg">A linked service makes the form ask that service's eligibility questions first.</small>
      </section>

      <section className="svc-sec"><h4>Documents to bring</h4>
        <label className="adm-field">One per line<textarea rows={4} value={d.documents} onChange={(e) => edit({ documents: e.target.value })} /></label>
      </section>

      <section className="svc-sec"><h4>Questions, in the order they are asked ({asked(d.fields).length})</h4>
        {empty && <p className="adm-warn svc-note" role="status">The AI found no fields to fill in this PDF, so the form has no questions and cannot go live. Open the original PDF below to check it. A scanned or unclear copy often fails: try uploading a clearer one.</p>}
        <div className="svc-questions">
          {d.fields.map((f, i) => (
            <div className="svc-question" key={f.key}>
              <div className="svc-question-head">
                <strong>Question {i + 1}</strong><code>{f.key}</code>
                <div className="adm-order">
                  <button type="button" disabled={i < 2} aria-label={`Ask ${f.label_en || f.key} earlier`} onClick={() => move(i, -1)}>↑</button>
                  <button type="button" disabled={!i || i === d.fields.length - 1} aria-label={`Ask ${f.label_en || f.key} later`} onClick={() => move(i, 1)}>↓</button>
                </div>
                {f.key === 'mobile' ? <small className="adm-msg">Always asked</small> : <button type="button" className="adm-x" aria-label={`Remove ${f.key}`} onClick={() => edit({ fields: d.fields.filter((_, j) => j !== i) })}>Remove</button>}
              </div>
              <div className="svc-question-fields">
                <label className="adm-field">Field label<input type="text" value={f.label_en} onChange={(e) => field(i, 'label_en', e.target.value)} /></label>
                <label className="adm-field">Question asked<input type="text" value={f.question_en} onChange={(e) => field(i, 'question_en', e.target.value)} /></label>
                <label className="adm-field">Answer type<select value={f.kind} onChange={(e) => field(i, 'kind', e.target.value)} disabled={f.key === 'mobile'}>{KINDS.map((k) => <option key={k}>{k}</option>)}</select></label>
                <label className="adm-field">Example answer<input type="text" value={f.example || ''} onChange={(e) => field(i, 'example', e.target.value)} /></label>
              </div>
              <label className="svc-check"><input type="checkbox" checked={!!f.personal} onChange={(e) => field(i, 'personal', e.target.checked)} /> Save this answer to the citizen profile</label>
            </div>
          ))}
        </div>
        <small className="adm-msg">The questions come from the blanks in the PDF, so you can reword, reorder or remove them, not add new blanks. "Saved to profile" keeps the answer for next time.</small>
      </section>

      <section className="svc-sec"><h4>PDF preview</h4>
        <p className="adm-msg">The preview fills the form with each question's example, from the last saved version. Save first to see your edits.</p>
        <div className="adm-row">
          <button type="button" disabled={busy} onClick={() => task.run('Filling preview…', () => openPdf(`/templates/${t.id}/preview`))}>Preview filled</button>
          <button type="button" disabled={busy} onClick={() => task.run('Opening…', () => openPdf(`/templates/${t.id}/pdf`))}>Original PDF</button>
        </div>
      </section>
    </Drawer>
  );
}

function AddForm({ onAdded, onClose }) {
  const task = useTask();
  const id = useId();
  const upload = (e) => {
    e.preventDefault();
    const form = e.target;
    task.run('The AI is reading the form. This takes a little while…', async () => onAdded(await api('/templates', { method: 'POST', body: new FormData(form) })));
  };
  return (
    <Drawer title="Add a PDF form" sub="Turn one of your office's PDF forms into questions people can answer by voice." onClose={task.busy ? () => {} : onClose}
      footer={<><button className="adm-primary" form={id} disabled={!!task.busy}>Upload and read the form</button><Status {...task} /></>}>
      <ol className="svc-steps">
        <li><b>Upload.</b> Choose the PDF. The AI reads it and finds the blanks people must fill in.</li>
        <li><b>Check the questions.</b> The form is saved as a draft that only the office sees. Reword anything that is wrong.</li>
        <li><b>Make it live.</b> When the preview looks right, make it live so people can use it.</li>
      </ol>
      <form id={id} className="adm-stack" onSubmit={upload}>
        <label className="adm-field">PDF file (up to 10 MB)<input name="file" type="file" accept="application/pdf" required /></label>
        <label className="adm-field">Form name (optional)<input name="title" type="text" maxLength={200} placeholder="Left empty, the AI picks a name from the PDF" /></label>
      </form>
    </Drawer>
  );
}

export function Forms() {
  const [list, setList] = useState(null);
  const [services, setServices] = useState([]);
  const [tab, setTab] = useState('all');
  const [find, setFind] = useState('');
  const [page, setPage] = useState(1);
  const [openId, setOpenId] = useState(null); // a form's id, or 'new' for the upload drawer
  const [said, setSaid] = useState('');
  const task = useTask();
  const load = () => task.run('Loading…', async () => { setServices((await api('/services')).services); setList(await api('/templates')); });
  useEffect(() => { load(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const rescan = () => task.run('Reading the service folders…', async () => {
    const r = await api('/api/forms/scan', { method: 'POST' });
    setSaid(r.error || `${r.indexed?.length ?? 0} new, ${r.cached?.length ?? 0} already known, ${r.failed?.length ?? 0} could not be read.`);
    setList(await api('/templates'));
  });

  const named = Object.fromEntries(services.map((s) => [s.key, s.title]));
  const q = find.trim().toLowerCase();
  const rows = (list || []).filter((t) => (tab === 'all' || (tab === 'live') === t.active) && (!q || `${t.title} ${t.office} ${named[t.service] || ''}`.toLowerCase().includes(q)));
  const pg = Math.min(page, Math.max(1, Math.ceil(rows.length / PAGE)));
  const count = (f) => (list || []).filter(f).length;
  const open = list?.find((t) => t.id === openId);

  return (
    <>
      <PageHead title="Forms" sub={<>Forms are your office's own PDF forms. The built-in services, with their own limits and questions, are on the <a href="/admin/services">Services</a> page.</>}>
        <Status {...task} />
        <button type="button" disabled={!!task.busy} onClick={rescan} title="Reads new PDFs placed in the service folders on the server (backend/app/data/services/<service>/forms)">Re-read service folders</button>
        <button type="button" className="adm-primary" onClick={() => setOpenId('new')}>Add a PDF form</button>
      </PageHead>
      {said && <p className="adm-msg" role="status">{said}</p>}
      {!list && !task.busy && <div className="adm-row"><button type="button" onClick={load}>Try again</button></div>}
      {list && (
        <>
          <div className="adm-row">
            <Tabs label="Show forms" value={tab} onChange={(t) => { setTab(t); setPage(1); }}
              items={[['all', 'All', list.length], ['live', 'Live', count((t) => t.active)], ['draft', 'Draft', count((t) => !t.active)]]} />
            <div className="adm-grow" />
            <Search value={find} onChange={(v) => { setFind(v); setPage(1); }} placeholder="Search forms" />
          </div>
          <div className="adm-card adm-scroll">
            {rows.length > 0 && (
              <table className="adm-table">
                <thead><tr><th>Form</th><th>Linked service</th><th>Office</th><th>Questions</th><th>Language</th><th>Status</th></tr></thead>
                <tbody>{rows.slice((pg - 1) * PAGE, pg * PAGE).map((t) => {
                  const n = asked(t.fields).length;
                  return (
                    <tr key={t.id} className="adm-click" onClick={() => setOpenId(t.id)}>
                      <td><button type="button" className="adm-link svc-name">{t.title}</button></td>{/* a real button for the keyboard: its click reaches the row */}
                      <td>{named[t.service] || (t.service ? t.service : 'None')}</td>
                      <td>{t.office || '–'}</td>
                      <td>{n || <span className="adm-pill st-warning">None found</span>}</td>
                      <td>{LANG_NAME[t.form_lang] || t.form_lang || '–'}</td>
                      <td><Pill live={t.active} /></td>
                    </tr>
                  );
                })}</tbody>
              </table>
            )}
            {!rows.length && (list.length
              ? <Empty title="No form matches">Try another word, or look under All.</Empty>
              : <Empty title="No forms yet">Add a PDF form: the AI finds its fields, you check them, then you make it live.</Empty>)}
          </div>
          <Pager page={pg} size={PAGE} total={rows.length} onPage={setPage} />
        </>
      )}
      {openId === 'new' && <AddForm onClose={() => setOpenId(null)} onAdded={(t) => { setList((l) => [t, ...(l || [])]); setTab('all'); setOpenId(t.id); }} />}
      {open && <TemplateEditor key={open.id} t={open} services={services} onClose={() => setOpenId(null)}
        onSaved={(n) => setList((l) => l.map((x) => (x.id === n.id ? n : x)))}
        onDeleted={(id) => { setList((l) => l.filter((x) => x.id !== id)); setOpenId(null); }} />}
    </>
  );
}
