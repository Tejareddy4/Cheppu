import { useEffect, useState } from 'react';
import { api, json, useTask, Status, LANG_EN } from './Admin.jsx';
import { Tabs, Pager, Empty } from './AdminUi.jsx';

const milliseconds = (n) => n == null ? '—' : `${(n / 1000).toFixed(2)}s`;
const percentage = (a, b) => b ? `${Math.round(100 * a / b)}%` : 'Not reviewed';
const safeLink = (url) => { try { const u = new URL(url); return u.protocol === 'https:' && !u.username && !u.password ? u.href : null; } catch { return null; } };

function Review({ row, onSaved }) {
  const [form, setForm] = useState({ status: row.review_status, note: row.review?.note || '', expected_answer: row.review?.expected_answer || '', source_url: row.review?.source_url || '', evidence: row.review?.evidence || '' });
  const [facts, setFacts] = useState('');
  const [expectRefusal, setExpectRefusal] = useState(false);
  const task = useTask();
  const set = (key) => (e) => setForm((old) => ({ ...old, [key]: e.target.value }));
  const save = (e) => {
    e.preventDefault();
    task.run('Saving review…', async () => { await api(`/quality/turns/${row.id}/review`, json('PUT', form)); onSaved(); });
  };
  return <div className="adm-card">
    <h3>Review the answer</h3>
    <p className="adm-msg">Check the issuing office, jurisdiction and effective date. A source link alone is not verification. Saved corrections stay in this review; publish approved changes through Knowledge base.</p>
    <form onSubmit={save}>
      <label>Review status<select value={form.status} onChange={set('status')}>
        <option value="pending">Awaiting review</option><option value="correct">Verified correct</option><option value="incorrect">Incorrect</option><option value="resolved">Gap researched and resolved</option>
      </select></label>
      <label>Review note<textarea rows={2} maxLength={2000} value={form.note} onChange={set('note')} /></label>
      <label>Correct answer<textarea rows={3} maxLength={2000} value={form.expected_answer} onChange={set('expected_answer')} /></label>
      <label>Official source link<input type="url" maxLength={1000} value={form.source_url} onChange={set('source_url')} placeholder="https://…" /></label>
      <label>Verified evidence excerpt<textarea rows={4} maxLength={4000} value={form.evidence} onChange={set('evidence')} /></label>
      <button className="adm-primary" disabled={!!task.busy}>Save review</button>
    </form>
    {['correct', 'resolved'].includes(row.review_status) && !['application', 'eligibility'].includes(row.surface) && <div>
      <h4>Turn this question into a regression test</h4>
      <label>Expected facts, one per line<textarea rows={3} value={facts} onChange={(e) => setFacts(e.target.value)} placeholder="Each fact must be supported by the reviewed evidence above." /></label>
      <label><input type="checkbox" checked={expectRefusal} onChange={(e) => setExpectRefusal(e.target.checked)} /> This question should receive a refusal because the knowledge base does not cover it</label>
      <button disabled={!!task.busy || !facts.trim()} onClick={() => task.run('Saving test…', async () => {
        await api('/quality/cases', json('POST', { turn_id: row.id, expect_refusal: expectRefusal, facts: facts.split('\n').map((x) => x.trim()).filter(Boolean) }));
        setFacts(''); onSaved();
      })}>Approve and save test case</button>
    </div>}
    <Status {...task} />
  </div>;
}

function Turn({ id, onClose, onSaved, onConversation }) {
  const [row, setRow] = useState(null);
  const [revision, refresh] = useState(0);
  const task = useTask();
  useEffect(() => {
    let active = true;
    setRow(null);
    task.run('Loading evidence…', async () => { const value = await api(`/quality/turns/${id}`); if (active) setRow(value); });
    return () => { active = false; };
  }, [id, revision]);
  return <section aria-label="Conversation evidence">
    <button onClick={onClose}>Back to turns</button> <Status {...task} />
    {row && <>
      <div className="adm-card">
        <h3>{row.question}</h3><p style={{ whiteSpace: 'pre-wrap' }}>{row.answer || 'No answer returned'}</p>
        <p>{row.surface} · {row.input_mode} · {LANG_EN[row.lang] || row.lang} · {row.outcome} · {new Date(row.at * 1000).toLocaleString()}</p>
        <button onClick={() => onConversation(row.conversation_id)}>View this conversation</button>
        {row.history && <details><summary>Earlier context supplied by the browser (untrusted)</summary><p style={{ whiteSpace: 'pre-wrap' }}>{row.history}</p></details>}
        <p>Recorded processing: {milliseconds(row.ms)} · Retrieval: {milliseconds(row.retrieval_ms)} · Answer generation: {milliseconds(row.generation_ms)}{row.embedding_cached && ' · Reused query embedding'}</p>
        <p className="adm-msg">These timings exclude recording persistence, microphone capture, browser playback and network travel. Retrieved evidence does not prove the answer is correct.</p>
        {row.models?.length > 0 && <details><summary>Model attempts</summary>{row.models.map((m, i) => <p key={i}>{m.job} · {m.model} · {milliseconds(m.ms)} · {m.ok ? 'Returned' : 'Failed'}</p>)}</details>}
      </div>
      <div className="adm-card"><h3>Retrieved evidence</h3>
        {row.sources.map((s, i) => <details key={i}><summary>{s.source} · {s.used ? 'Used' : 'Below threshold'} · {s.by} · similarity {s.score}</summary><p style={{ whiteSpace: 'pre-wrap' }}>{s.text}</p></details>)}
        {!row.sources.length && <p>No retrieved evidence recorded for this turn.</p>}
      </div>
      <div className="adm-card"><h3>Where to check missing information</h3>
        <p>Start with the responsible office’s latest circular, service checklist or signed notice. Verify dates, fees and eligibility before adding an answer.</p>
        {row.suggested_sources.map((s) => <p key={s.url}>{safeLink(s.url) ? <a href={safeLink(s.url)} target="_blank" rel="noreferrer">{s.title}</a> : s.title} · {s.service}{s.verified_on && ` · recorded review date: ${s.verified_on}`}</p>)}
        <small>These are configured reference leads, not newly verified sources. This page does not crawl or publish them.</small>
      </div>
      <Review key={`${id}-${revision}`} row={row} onSaved={() => { refresh((n) => n + 1); onSaved(); }} />
    </>}
  </section>;
}

function Evaluations() {
  const [cases, setCases] = useState([]), [runs, setRuns] = useState([]), [selected, setSelected] = useState([]);
  const task = useTask();
  const load = () => task.run('Loading tests…', async () => {
    const [c, r] = await Promise.all([api('/quality/cases'), api('/quality/runs')]);
    setCases(c.items); setRuns(r.items);
    setSelected((old) => old.filter((id) => c.items.some((item) => item.id === id)));
  });
  useEffect(() => { load(); }, []);
  useEffect(() => {
    if (!runs.some((r) => r.status === 'running')) return;
    const timer = setInterval(load, 5000);
    return () => clearInterval(timer);
  }, [runs]);
  return <>
    <div className="adm-card"><h3>Regression tests · target 90% passing</h3>
      <p>Approve cases from reviewed conversation turns. Each run calls the configured answer model and evaluator. A case passes only with a factual score of at least 90, no unsupported claims or contradictions, and no missing expected numbers. Failed calls count as failed cases.</p>
      <p className="adm-msg">This is model-assisted regression testing against staff evidence, not a guarantee of factual accuracy. Use representative languages, follow-ups and questions that should receive no answer.</p>
      <button disabled={!!task.busy} onClick={load}>Refresh</button> <Status {...task} />
      {cases.map((c) => <details className="adm-card" key={c.id}>
        <summary>{c.question} · {LANG_EN[c.lang] || c.lang}</summary>
        <label><input type="checkbox" checked={selected.includes(c.id)} onChange={(e) => setSelected((old) => e.target.checked ? [...old, c.id] : old.filter((id) => id !== c.id))} /> Include in next run</label>
        <ul>{c.facts.map((f, i) => <li key={i}>{f}</li>)}</ul>
        <p>{c.evidence}</p>
        {safeLink(c.source_url) && <a href={safeLink(c.source_url)} target="_blank" rel="noreferrer">Reviewed source</a>}
        {c.last_result && <div><h4>Last generated answer</h4><p>{c.last_result.answer}</p><p>{c.last_result.error || `${c.last_result.passed ? 'Passed' : 'Failed'} · factual score ${c.last_result.score} · unsupported claims ${c.last_result.unsupported_claims}`}</p><p>{c.last_result.rationale}</p></div>}
        <button disabled={!!task.busy} onClick={() => task.run('Removing test…', async () => { await api(`/quality/cases/${c.id}`, { method: 'DELETE' }); await load(); })}>Remove test</button>
      </details>)}
      {!cases.length && <Empty title="No approved test cases yet">Open a turn, verify its evidence, then save its expected facts.</Empty>}
      <button className="adm-primary" disabled={!!task.busy || !selected.length || selected.length > 20} onClick={() => task.run('Starting evaluation…', async () => {
        await api('/quality/runs', json('POST', { case_ids: selected })); await load();
      })}>Run {selected.length} selected cases (maximum 20)</button>
    </div>
    <div className="adm-card"><h3>Evaluation runs</h3>{runs.map((r) => <details key={r.id}>
      <summary>{new Date(r.at * 1000).toLocaleString()} · {r.status}{r.pass_rate != null && ` · ${r.passed}/${r.total} passed (${r.pass_rate}%) · ${r.target_met ? 'Target met' : 'Below target'}`}</summary>
      {r.results?.map((result) => <p key={result.case_id}>{cases.find((c) => c.id === result.case_id)?.question || 'Removed case'} · {result.passed ? 'Passed' : 'Failed'} · {result.error || `score ${result.score}, unsupported claims ${result.unsupported_claims}, missing numbers ${result.missing_numbers}`}</p>)}
      {r.status === 'running' && <p>A server restart can interrupt a run. An unfinished run is not a passing result.</p>}
    </details>)}</div>
  </>;
}

export default function Quality() {
  const [tab, setTab] = useState('turns'), [days, setDays] = useState(7), [data, setData] = useState(null);
  const [filter, setFilter] = useState(''), [channel, setChannel] = useState(''), [lang, setLang] = useState(''), [page, setPage] = useState(1);
  const [conversation, setConversation] = useState(''), [selected, setSelected] = useState(''), [revision, refresh] = useState(0);
  const task = useTask();
  useEffect(() => {
    let active = true;
    task.run('Loading conversations…', async () => {
      const value = await api(`/quality?${new URLSearchParams({ days, conversation_id: conversation })}`);
      if (active) setData(value);
    });
    return () => { active = false; };
  }, [days, conversation, revision]);
  useEffect(() => { setPage(1); }, [filter, channel, lang, conversation, days]);
  const rows = (data?.items || []).filter((r) => (!channel || r.channel === channel) && (!lang || r.lang === lang) && `${r.question} ${r.answer}`.toLowerCase().includes(filter.toLowerCase()));
  const metrics = data?.metrics;
  const exportData = () => {
    const url = URL.createObjectURL(new Blob([JSON.stringify({ exported_at: new Date().toISOString(), scope: 'Filtered recorded turns, at most 1000', items: rows }, null, 2)], { type: 'application/json' }));
    const a = document.createElement('a'); a.href = url; a.download = 'cheppu-conversation-review.json'; a.click(); URL.revokeObjectURL(url);
  };
  return <>
    <header className="adm-page-head"><h2>Conversation quality</h2><Status {...task} /></header>
    <p className="adm-msg">Redacted text and evidence for review. Raw audio is not retained. Full phone transcripts remain in <a href="/admin/calls">Calls</a>; WhatsApp transcripts remain in <a href="/admin/whatsapp">WhatsApp</a>.</p>
    <Tabs label="Quality views" items={[["turns", 'Conversations'], ['gaps', 'Missing and incorrect'], ['tests', 'Evaluations']]} value={tab} onChange={(value) => { setTab(value); setSelected(''); }} />
    {tab === 'tests' ? <Evaluations /> : selected ? <Turn id={selected} onClose={() => setSelected('')} onSaved={() => refresh((n) => n + 1)} onConversation={(id) => { setConversation(id); setSelected(''); setTab('turns'); }} /> : <>
      <div className="adm-toolbar"><label>Period <select value={days} onChange={(e) => setDays(Number(e.target.value))}><option value={7}>7 days</option><option value={30}>30 days</option><option value={90}>90 days</option></select></label><button onClick={() => refresh((n) => n + 1)}>Refresh</button></div>
      {metrics && <div className="adm-card"><p>{data.sampled} recorded turns · Human-reviewed correctness: {percentage(metrics.correct, metrics.reviewed)} ({metrics.reviewed} reviewed)</p><p>Server processing median {milliseconds(metrics.p50_ms)} · p95 {milliseconds(metrics.p95_ms)}</p><p>{Object.entries(metrics.outcomes).map(([key, n]) => `${key}: ${n}`).join(' · ')}</p><small>{data.truncated ? `Showing the newest 1000 of ${data.total} turns; statistics and export cover this sample only.` : 'Statistics cover the selected period and conversation, before text/language/channel filters.'} An answer awaiting review is not counted as correct.</small></div>}
      {conversation && <p>This conversation only <button onClick={() => setConversation('')}>Show all conversations</button></p>}
      {tab === 'gaps' ? <div className="adm-card"><h3>Prioritized by repeated questions</h3><p>Missing evidence, provider failures and staff-reported errors need different fixes. Open a turn to inspect its sources and research leads.</p>{data?.gaps.map((g) => <p key={g.turn_id}><button onClick={() => setSelected(g.turn_id)}>{g.question}</button> · {g.count} times · {g.reason} · {g.review_status}</p>)}{!data?.gaps.length && <Empty title="No recorded gaps in this period" />}</div> : <>
        <div className="adm-toolbar"><input aria-label="Search recorded conversation" placeholder="Search question or answer" value={filter} onChange={(e) => setFilter(e.target.value)} /><select aria-label="Channel" value={channel} onChange={(e) => setChannel(e.target.value)}><option value="">All channels</option>{[...new Set(data?.items.map((r) => r.channel))].map((c) => <option key={c}>{c}</option>)}</select><select aria-label="Language" value={lang} onChange={(e) => setLang(e.target.value)}><option value="">All languages</option>{[...new Set(data?.items.map((r) => r.lang))].map((l) => <option key={l} value={l}>{LANG_EN[l] || l}</option>)}</select><button onClick={exportData} disabled={!rows.length}>Export redacted JSON</button></div>
        <div className="adm-card adm-scroll"><table className="adm-table"><thead><tr><th>Question</th><th>Where</th><th>Outcome</th><th>Review</th><th>Processing time</th><th>When</th></tr></thead><tbody>{rows.slice((page - 1) * 20, page * 20).map((r) => <tr key={r.id}><td><button onClick={() => setSelected(r.id)}>{r.question}</button></td><td>{r.surface}<br />{r.channel} · {r.input_mode}</td><td>{r.outcome}</td><td>{r.review_status}</td><td>{milliseconds(r.ms)}</td><td>{new Date(r.at * 1000).toLocaleString()}</td></tr>)}</tbody></table>{!rows.length && <Empty title="No matching recorded turns" />}</div>
        <Pager page={page} size={20} total={rows.length} onPage={setPage} />
      </>}
    </>}
  </>;
}
