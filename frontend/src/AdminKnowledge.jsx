import { useEffect, useState } from 'react';
import { LANGS } from './languages.js';
import { ask } from './components/Confirm.jsx';
import { api, fmt, json, label, Status, useTask } from './Admin.jsx';
import { Drawer, Empty, PageHead, Pager, Search, Tabs } from './AdminUi.jsx';
import { findLimits, LimitChanges } from './AdminInfo.jsx';
import './knowledge.css';

/* ---------- knowledge base: the documents Cheppu answers from ---------- */

const SIZE = 20;
// The type of a document is the start of its source name (backend rag.builtin_sources, notices, meetings, faq, campaigns).
const TYPES = { checklist: ['Built-in', /^checklist:/], notice: ['Notice', /^Notice: /], meeting: ['Meeting', /^Meeting: /], faq: ['FAQ', /^faq: /], campaign: ['Campaign', /^campaign( document)?: /] };
const typeOf = (source) => Object.keys(TYPES).find((k) => TYPES[k][1].test(source)) || 'uploaded';
const typeName = (type) => TYPES[type]?.[0] || 'Uploaded';
const nameOf = (source, title) => {
  const type = typeOf(source);
  const rest = type === 'uploaded' ? source : source.replace(TYPES[type][1], '');
  return title || (type === 'checklist' ? label(rest).replace(/^./, (c) => c.toUpperCase()) : rest);
};
const size = (chars) => (chars < 1000 ? `${chars} letters` : `${(chars / 1000).toFixed(1)}k letters`);
const count = (n, word) => `${fmt(n)} ${word}${n === 1 ? '' : 's'}`;
const FOUND = { meaning: 'Found by meaning', words: 'Found by words', both: 'Found by meaning and words' };

function TestQuestion({ enabled, titles }) {
  const [q, setQ] = useState({ query: '', lang: 'te-IN', answer: true });
  const [res, setRes] = useState(null);
  const task = useTask();
  const submit = (e) => {
    e.preventDefault();
    setRes(null);
    task.run('Searching…', async () => setRes(await api('/kb/search', json('POST', q))));
  };
  return (
    <section className="adm-card kb-test" aria-label="Test a question">
      <form className="adm-stack" onSubmit={submit}>
        <h3>Test a question</h3>
        <label className="adm-field">Question<textarea rows={2} required maxLength={500} value={q.query} onChange={(e) => setQ({ ...q, query: e.target.value })} placeholder="Which documents do I need for a pension?" /></label>
        <label className="adm-field">Answer in<select value={q.lang} onChange={(e) => setQ({ ...q, lang: e.target.value })}>{LANGS.map((l) => <option key={l.code} value={l.code}>{l.en}</option>)}</select></label>
        <label className="kb-check"><input type="checkbox" checked={q.answer} onChange={(e) => setQ({ ...q, answer: e.target.checked })} /> Write the spoken answer too</label>
        <div className="adm-row"><button className="adm-primary" disabled={!!task.busy || !enabled || !q.query.trim()}>Ask</button><Status {...task} /></div>
      </form>
      <div className="adm-stack" aria-live="polite">
        {!res && !task.busy && <p className="adm-msg">See what a caller would hear, and which documents it comes from. Nothing is saved.</p>}
        {res?.answer && <><h4>Spoken answer</h4><blockquote className="adm-answer">{res.answer}</blockquote></>}
        {res && <h4>Sources</h4>}
        {res && !res.hits.length && <p className="adm-msg">No document matched.</p>}
        {res?.hits.length > 0 && !res.hits.some((h) => h.used) && <p className="adm-msg">No document is close enough to the question, so Cheppu says it does not know. Add a document that covers it.</p>}
        {res?.hits.map((h, i) => (
          <details key={i} className={`adm-hit kb-hit${h.used ? '' : ' weak'}`}>
            <summary><b>{nameOf(h.source, titles[h.source])}</b><small><span className="adm-score">{Math.round(h.score * 100)}% match</span>{FOUND[h.by]}{!h.used && '. Too far from the question, not used'}</small></summary>
            <p>{h.text}</p>
          </details>
        ))}
      </div>
    </section>
  );
}

function AddDocument({ onClose, onAdded }) {
  const [from, setFrom] = useState('file');
  const task = useTask();
  const submit = (e) => {
    e.preventDefault();
    const body = new FormData(e.target);
    task.run('Reading, indexing and checking for new limits…', async () => {
      const r = await api('/kb', { method: 'POST', body });
      onAdded(r, await findLimits(body));
    });
  };
  return (
    <Drawer title="Add a document" sub="Circulars, office timings, fees, lists of papers" onClose={onClose}
      footer={<><button className="adm-primary" form="kb-add" disabled={!!task.busy}>Add to knowledge base</button><Status {...task} /></>}>
      <Tabs label="Add from" value={from} onChange={setFrom} items={[['file', 'File'], ['text', 'Pasted text']]} />
      <form id="kb-add" className="adm-stack" onSubmit={submit}>
        {from === 'file'
          ? <label className="adm-field">File (PDF, .txt or .md, up to 10 MB)<input name="file" type="file" required accept=".pdf,.md,.txt,application/pdf,text/plain,text/markdown" /></label>
          : <label className="adm-field">Text<textarea name="text" rows={12} required /></label>}
        <label className="adm-field">{from === 'file' ? 'Name (leave empty to use the file name)' : 'Name'}<input name="name" type="text" maxLength={120} required={from === 'text'} /></label>
        <p className="adm-msg">A document with the same name is replaced. A scanned PDF has no text to read: paste its text instead.</p>
      </form>
    </Drawer>
  );
}

function Document({ doc, onClose, onRemoved }) {
  const [chunks, setChunks] = useState(null);
  const task = useTask();
  const name = nameOf(doc.source, doc.title);
  const type = typeOf(doc.source);
  const url = `source=${encodeURIComponent(doc.source)}`;
  useEffect(() => { task.run('Loading…', async () => setChunks((await api(`/kb/doc?${url}`)).chunks)); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const remove = async () => {
    if (!(await ask({ title: 'Remove document', message: `Remove "${name}" from the knowledge base? Cheppu will no longer answer from it.`, confirmLabel: 'Remove' }))) return;
    task.run('Removing…', async () => { await api(`/kb?${url}`, { method: 'DELETE' }); await onRemoved(); });
  };
  return (
    <Drawer title={name} sub={`${typeName(type)}, ${count(doc.chunks, 'piece')}, ${size(doc.chars)}`} onClose={onClose}
      footer={<><button className="adm-danger" disabled={!!task.busy} onClick={remove}>Remove</button><Status {...task} /></>}>
      <p className="adm-msg">Cheppu searches these pieces. In a long document each piece repeats the end of the one before, so no sentence loses its meaning.</p>
      {chunks?.map((c, i) => <section key={i} className="kb-piece"><h4>Piece {i + 1}</h4><pre>{c}</pre></section>)}
      {chunks && !chunks.length && <Empty title="This document is empty or was removed" />}
    </Drawer>
  );
}

export function KnowledgeBase() {
  const [kb, setKb] = useState(null);
  const [find, setFind] = useState('');
  const [type, setType] = useState('all');
  const [page, setPage] = useState(1);
  const [open, setOpen] = useState(null); // a document, or 'add'
  const [note, setNote] = useState('');
  const [changes, setChanges] = useState([]); // new eligibility limits the last added document states
  const task = useTask();
  const load = async () => setKb(await api('/kb'));
  const first = () => task.run('Loading…', load);
  useEffect(() => { first(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  if (!kb) return <><PageHead title="Knowledge base" /><div className="adm-row"><Status {...task} />{task.err && <button onClick={first}>Try again</button>}</div></>;

  const reindex = async () => {
    if (!(await ask({ title: 'Re-index all documents', message: 'Cut and index every document again? It can take a minute. Cheppu keeps answering meanwhile. Built-in documents you removed come back.', confirmLabel: 'Re-index all', danger: false }))) return;
    setNote('');
    task.run('Indexing every document…', async () => {
      const r = await api('/kb/sync', { method: 'POST' });
      setNote(`${count(Object.keys(r.synced).length, 'document')} indexed again.${r.failed.length ? ` Not done, try again: ${r.failed.map((s) => nameOf(s)).join(', ')}.` : ''}`);
      await load();
    });
  };
  const docs = kb.docs.map((d) => ({ ...d, type: typeOf(d.source), name: nameOf(d.source, d.title) }));
  const q = find.trim().toLowerCase();
  const matched = docs.filter((d) => `${d.name} ${d.source}`.toLowerCase().includes(q));
  const list = matched.filter((d) => type === 'all' || d.type === type);
  const now = Math.min(page, Math.max(1, Math.ceil(list.length / SIZE))); // the last page can vanish after a removal
  const tabs = [['all', 'All', matched.length], ...[...Object.keys(TYPES), 'uploaded'].map((t) => [t, typeName(t), matched.filter((d) => d.type === t).length])];
  return (
    <>
      <PageHead title="Knowledge base" sub="Cheppu answers free questions only from these documents, in the app and on the phone line.">
        <button disabled={!!task.busy || !kb.enabled} onClick={reindex}>Re-index all</button>
        <button className="adm-primary" disabled={!!task.busy || !kb.enabled} onClick={() => { setNote(''); setOpen('add'); }}>Add a document</button>
      </PageHead>
      {!kb.enabled && <p className="adm-card adm-warn">The knowledge base is off. It needs a Neon database (DATABASE_URL) and a Gemini key, which you can add under AI models.</p>}
      <div className="adm-row" role="status"><Status {...task} />{note && <span>{note}</span>}</div>
      <LimitChanges changes={changes} setChanges={setChanges} />
      <div className="kb-grid">
        <TestQuestion enabled={kb.enabled} titles={Object.fromEntries(docs.map((d) => [d.source, d.title]))} />
        <div className="adm-stack kb-docs">
          <Search value={find} onChange={(v) => { setFind(v); setPage(1); }} placeholder="Find a document" />
          <Tabs label="Type of document" items={tabs} value={type} onChange={(t) => { setType(t); setPage(1); }} />
          {list.length > 0 ? (
            <div className="adm-card adm-scroll">
              <table className="adm-table">
                <thead><tr><th>Document</th><th>Type</th><th>Pieces</th><th>Size</th><th>Indexed</th></tr></thead>
                <tbody>{list.slice((now - 1) * SIZE, now * SIZE).map((d) => (
                  <tr key={d.source} className="adm-click" aria-selected={open?.source === d.source} onClick={() => setOpen(d)}>
                    <td><button type="button" className="adm-link kb-name" onClick={(e) => { e.stopPropagation(); setOpen(d); }}>{d.name}</button></td>
                    <td><span className="adm-pill">{typeName(d.type)}</span></td>
                    <td>{fmt(d.chunks)}</td>
                    <td className="kb-nowrap">{size(d.chars)}</td>
                    <td className="kb-nowrap">{d.updated ? new Date(d.updated * 1000).toLocaleDateString() : 'Earlier'}</td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
          ) : (
            <div className="adm-card">{docs.length
              ? <Empty title="No document found">Try another word or type.</Empty>
              : <Empty title="No documents yet">{kb.enabled ? 'Add a circular, office timings or a list of papers. Re-index all loads the built-in checklists.' : 'Documents appear here once the knowledge base is on.'}</Empty>}</div>
          )}
          <Pager page={now} size={SIZE} total={list.length} onPage={setPage} />
        </div>
      </div>
      {open === 'add' && <AddDocument onClose={() => setOpen(null)} onAdded={async (r, found) => { await load(); setOpen(null); setChanges(found.changes); setNote(`"${r.source}" added in ${count(r.chunks, 'piece')}.${found.note}`); }} />}
      {open?.source && <Document key={open.source} doc={open} onClose={() => setOpen(null)} onRemoved={async () => { await load(); setOpen(null); setNote(`"${open.name}" removed.`); }} />}
    </>
  );
}
