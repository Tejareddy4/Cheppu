import { useEffect, useState } from 'react';
import { fillForm, listForms, listRecords, matchForm, recordPdfUrl, saveForm, scanForms } from './api.js';
import Toasts, { toast } from './components/Toasts.jsx';

// The 11 languages the letter flow supports; labels and the problem can use any of them.
const LANGS = [
  ['te-IN', 'తెలుగు · Telugu'],
  ['hi-IN', 'हिंदी · Hindi'],
  ['en-IN', 'English'],
  ['ta-IN', 'தமிழ் · Tamil'],
  ['kn-IN', 'ಕನ್ನಡ · Kannada'],
  ['ml-IN', 'മലയാളം · Malayalam'],
  ['mr-IN', 'मराठी · Marathi'],
  ['gu-IN', 'ગુજરાતી · Gujarati'],
  ['bn-IN', 'বাংলা · Bengali'],
  ['od-IN', 'ଓଡ଼ିଆ · Odia'],
  ['pa-IN', 'ਪੰਜਾਬੀ · Punjabi'],
];

const slug = (s) => (s || 'form').replace(/[^\w.-]+/g, '_').slice(0, 60);
const when = (s) => (s ? s.slice(0, 16) : '');

export default function Forms() {
  const [forms, setForms] = useState(null); // null = still loading
  const [lang, setLang] = useState('te-IN');
  const [problem, setProblem] = useState('');
  const [matching, setMatching] = useState(false);
  const [saving, setSaving] = useState(false);
  const [filling, setFilling] = useState(false);
  const [scanning, setScanning] = useState(false);
  const [error, setError] = useState('');
  const [scanMsg, setScanMsg] = useState('');
  const [matched, setMatched] = useState(null); // {form, labels, confidence, reason}
  const [values, setValues] = useState({});
  const [record, setRecord] = useState(null); // the saved JSON record the fill step reads back
  const [result, setResult] = useState(null); // {url, name, filled}
  const [records, setRecords] = useState([]);

  async function loadRecords() {
    try {
      const r = await listRecords();
      setRecords(r.records);
    } catch {
      /* history is a nicety; never block the flow on it */
    }
  }

  useEffect(() => {
    listForms().then((r) => setForms(r.forms)).catch((e) => { setForms([]); toast.push('Could not load the forms: ' + e.message); });
    loadRecords();
  }, []);

  async function rescan() {
    setScanning(true);
    setError('');
    try {
      const r = await scanForms();
      const n = r.indexed.length, c = r.cached.length, f = r.failed.length;
      setScanMsg(n || c
        ? `${n ? n + ' form' + (n > 1 ? 's' : '') + ' read' : ''}${n && c ? ', ' : ''}${c ? c + ' already known' : ''}${f ? `, ${f} failed` : ''}.`
        : r.error || (f ? `${f} could not be read (need a working Gemini key for new PDFs).` : 'No PDFs found in the folder.'));
      const fresh = await listForms();
      setForms(fresh.forms);
    } catch (e) {
      const msg = 'Could not scan the folder: ' + e.message;
      setError(msg); toast.push(msg);
    } finally {
      setScanning(false);
    }
  }

  async function find() {
    if (!problem.trim()) return;
    setMatching(true);
    setError('');
    setMatched(null);
    setRecord(null);
    setResult(null);
    try {
      const m = await matchForm(problem.trim(), lang);
      setMatched(m);
      setValues({});
    } catch (e) {
      const msg = e.status === 409
        ? 'No forms are indexed yet. Scan the forms folder first.'
        : 'Could not pick a form: ' + e.message;
      setError(msg); toast.push(msg);
    } finally {
      setMatching(false);
    }
  }

  // Step 1 of the finish: store the problem and the answers as a JSON record.
  async function save() {
    if (!matched) return;
    setSaving(true);
    setError('');
    try {
      const r = await saveForm({
        form_id: matched.form.id,
        values,
        lang,
        problem: problem.trim(),
        confidence: matched.confidence,
        reason: matched.reason,
      });
      setRecord(r);
      loadRecords();
    } catch (e) {
      const msg = e.status === 404 ? e.message : 'Could not save the answers: ' + e.message;
      setError(msg); toast.push(msg);
    } finally {
      setSaving(false);
    }
  }

  // Step 2: the agent reads the saved record and writes its answers into the formate PDF.
  async function download() {
    if (!matched) return;
    setFilling(true);
    setError('');
    try {
      // With a saved record the PDF is filled FROM the stored JSON; edits sent along update the
      // same record. Without one, the server saves the answers first, then fills from them.
      const body = record
        ? { record_id: record.id, values }
        : { form_id: matched.form.id, values, lang, problem: problem.trim() };
      const blob = await fillForm(body);
      if (result?.url) URL.revokeObjectURL(result.url);
      const url = URL.createObjectURL(blob);
      const name = slug(matched.form.title) + '.pdf';
      setResult({ url, name, filled: Object.values(values).filter((v) => v && v.trim()).length });
      const a = document.createElement('a');
      a.href = url;
      a.download = name;
      document.body.appendChild(a);
      a.click();
      a.remove();
      loadRecords();
    } catch (e) {
      const msg = e.status === 404 ? e.message : 'Could not fill the form: ' + e.message;
      setError(msg); toast.push(msg);
    } finally {
      setFilling(false);
    }
  }

  // Bring a saved record back into the editor: change answers, then fill again (same record).
  function loadRecord(r) {
    const form = (forms || []).find((f) => f.id === r.form_id) || matched?.form;
    if (!form) return;
    setMatched({ form, labels: r.labels || {}, confidence: r.confidence ?? 0.6, reason: r.reason || 'loaded from saved answers' });
    setProblem(r.problem || '');
    setValues(r.values || {});
    setRecord(r);
    setResult(null);
    setError('');
    window.scrollTo({ top: 0, behavior: 'smooth' });
  }

  function startOver() {
    if (result?.url) URL.revokeObjectURL(result.url);
    setMatched(null);
    setValues({});
    setRecord(null);
    setResult(null);
    setError('');
  }

  const empty = Array.isArray(forms) && forms.length === 0;
  const blankCount = matched ? matched.form.fields.length - Object.values(values).filter((v) => v && v.trim()).length : 0;

  return (
    <div className="forms">
      <Toasts />
      <div className="forms-inner">
        <header className="forms-card">
          <div className="forms-row" style={{ justifyContent: 'space-between' }}>
            <h1 className="forms-title">Form finder</h1>
            <div className="forms-row">
              {forms && <span className="forms-chip">{forms.length} form{forms.length === 1 ? '' : 's'} ready</span>}
              <button className="forms-btn secondary" onClick={rescan} disabled={scanning}>
                {scanning ? 'Reading…' : 'Re-scan folder'}
              </button>
              <a className="forms-btn secondary" href="/">Open Cheppu</a>
            </div>
          </div>
          <p className="forms-sub">
            Describe your problem in any language. The agent finds the right government form from the
            <code> formate </code> folder, saves your answers, and writes them into the PDF's blanks.
          </p>
          {scanMsg && <p className="forms-hint">{scanMsg}</p>}
        </header>

        <section className="forms-card">
          <label className="forms-label" htmlFor="forms-lang">Your language</label>
          <select id="forms-lang" className="forms-select" value={lang} onChange={(e) => setLang(e.target.value)}>
            {LANGS.map(([code, name]) => <option key={code} value={code}>{name}</option>)}
          </select>
          <label className="forms-label" htmlFor="forms-problem">What is the problem?</label>
          <textarea
            id="forms-problem"
            className="forms-area"
            placeholder="e.g. అమ్మకు రెండు నెలల నుంచి పెన్షన్ రావడం లేదు — or type in any language"
            value={problem}
            onChange={(e) => setProblem(e.target.value)}
          />
          <div className="forms-row">
            <button className="forms-btn" onClick={find} disabled={matching || !problem.trim() || empty}>
              {matching ? 'Looking…' : 'Find my form'}
            </button>
            {matched && <button className="forms-btn secondary" onClick={startOver}>Start over</button>}
          </div>
          {empty && (
            <p className="forms-hint">
              No forms indexed yet. Put government PDFs into <code>backend/formate/</code> and press “Re-scan folder”.
            </p>
          )}
          {error && <p className="forms-err">{error}</p>}
        </section>

        {matched && (
          <section className="forms-card">
            <div className="forms-row" style={{ justifyContent: 'space-between' }}>
              <h2 className="forms-h2">{matched.form.title}</h2>
              <span className="forms-chip">{Math.round((matched.confidence || 0) * 100)}% match</span>
            </div>
            <div className="forms-conf" aria-hidden="true"><i style={{ width: `${Math.round((matched.confidence || 0) * 100)}%` }} /></div>
            <p className="forms-hint">
              {matched.reason}
              {matched.form.office ? ` · Submit at: ${matched.form.office}` : ''}
              {matched.form.form_lang && matched.form.form_lang !== 'en-IN' ? ` · printed in ${matched.form.form_lang}` : ''}
            </p>
            {matched.form.documents?.length > 0 && (
              <p className="forms-hint">Attach: {matched.form.documents.join(', ')}</p>
            )}

            {matched.form.fields.map((f) => (
              <div className="forms-field" key={f.key}>
                <label htmlFor={'f-' + f.key}>
                  {matched.labels[f.key] || f.label_en}
                  <span className="en"> · {f.label_en}</span>
                </label>
                <input
                  id={'f-' + f.key}
                  className="forms-input"
                  placeholder={f.example || f.question_en}
                  value={values[f.key] || ''}
                  onChange={(e) => setValues((v) => ({ ...v, [f.key]: e.target.value }))}
                />
              </div>
            ))}
            <p className="forms-hint">Empty fields are left blank on the PDF — they can be filled by hand at the office.</p>

            <div className="forms-row">
              <button className="forms-btn secondary" onClick={save} disabled={saving || !!record && !Object.keys(values).length}>
                {saving ? 'Saving…' : record ? 'Saved ✓ (save again to update)' : 'Save answers'}
              </button>
              <button className="forms-btn" onClick={download} disabled={filling}>
                {filling ? 'Writing the PDF…' : 'Fill the PDF & download'}
              </button>
            </div>

            {record && (
              <p className="forms-ok">
                Answers saved as <code>{record.id}</code> — {Object.keys(record.values).length} value
                {Object.keys(record.values).length === 1 ? '' : 's'} stored{record.missing.length ? `, ${record.missing.length} field${record.missing.length === 1 ? '' : 's'} left blank` : ''}.
                The PDF is written from this saved record.
              </p>
            )}
            {result && (
              <p className="forms-ok">
                Wrote the answers into the form — the download should have started, and the filled PDF is previewed below.
              </p>
            )}
            {result && blankCount > 0 && <p className="forms-hint">{blankCount} field{blankCount === 1 ? ' stays' : 's stay'} blank for hand-filling.</p>}
          </section>
        )}

        {result && (
          <section className="forms-card">
            <object className="forms-frame" data={result.url} type="application/pdf" aria-label="Filled form preview">
              <iframe className="forms-frame" src={result.url} title="Filled form preview" />
            </object>
          </section>
        )}

        {records.length > 0 && (
          <section className="forms-card">
            <h2 className="forms-h2">Saved requests</h2>
            <p className="forms-hint">Every problem and its answers, stored as JSON. Open a filled PDF or load a request back into the form above.</p>
            <ul className="forms-list">
              {records.map((r) => (
                <li className="forms-item" key={r.id}>
                  <div className="forms-item-main">
                    <strong>{r.form_title || r.form_id}</strong>
                    <span className="forms-hint">{when(r.created_at)} · {r.problem ? (r.problem.length > 70 ? r.problem.slice(0, 70) + '…' : r.problem) : 'no problem text'}</span>
                  </div>
                  <span className={`forms-chip ${r.status === 'filled' ? 'ok' : ''}`}>{r.status}</span>
                  {r.status === 'filled' && (
                    <a className="forms-btn secondary" href={recordPdfUrl(r.id)} target="_blank" rel="noreferrer">PDF</a>
                  )}
                  <button className="forms-btn secondary" onClick={() => loadRecord(r)}>Load</button>
                </li>
              ))}
            </ul>
          </section>
        )}
      </div>
    </div>
  );
}
