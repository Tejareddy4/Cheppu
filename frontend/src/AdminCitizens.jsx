import { useEffect, useRef, useState } from 'react';
import { Drawer, Empty, PageHead, Pager, Search, Tabs } from './AdminUi.jsx';
import { REASONS, STANDING, Status, api, fmt, json, label, openPdf, standing, useTask } from './Admin.jsx';
import './citizens.css';

const SIZE = 20;
const TABS = [['', 'All', 'all'], ['pending', 'Waiting', 'pending'], ['eligible', 'Approved', 'eligible'], ['rejected', 'Rejected', 'rejected'], ['none', 'No application', 'none']];
const day = (t) => (t ? new Date(typeof t === 'number' ? t * 1000 : t).toLocaleDateString() : '–'); // unix seconds or a date string
const pill = (status) => <span className={`adm-pill st-${STANDING[standing(status)]}`}>{label(status)}</span>;
const noName = (n) => n || 'Name not recorded';
const CAME = { submitted: ['Applied', 'good'], not_eligible: ['Could not apply', 'critical'], incomplete: ['Did not finish', 'warning'], asked: ['Asked about it', 'warning'] }; // backend intents outcomes
const Came = ({ outcome }) => <span className={`adm-pill st-${(CAME[outcome] || [])[1] || 'neutral'}`}>{(CAME[outcome] || [label(outcome)])[0]}</span>;

// One person's profile. Saved people can be corrected: the details fill their next form.
function Details({ c, onChange }) {
  const [name, setName] = useState(c.name);
  const [d, setD] = useState(c.details);
  const task = useTask();
  const keys = [...new Set([...Object.keys(c.details), 'village', 'mandal', 'district'])].filter((k) => k !== 'applicant_name');
  const save = (e) => {
    e.preventDefault();
    const details = Object.fromEntries(Object.entries(d).map(([k, v]) => [k, String(v ?? '')]));
    task.run('Saving…', async () => onChange(await api(`/citizens/${encodeURIComponent(c.id)}`, json('PUT', { name, details }))));
  };
  return (
    <form className="adm-stack" onSubmit={save}>
      <h4>Saved details</h4>
      <p className="adm-msg">These fill the next form for this person. Correct anything that is wrong.</p>
      <label className="adm-field">Name<input value={name} maxLength={120} required onChange={(e) => setName(e.target.value)} /></label>
      {keys.map((k) => <label key={k} className="adm-field cit-key">{label(k)}<input value={d[k] ?? ''} maxLength={300} onChange={(e) => setD({ ...d, [k]: e.target.value })} /></label>)}
      <div className="adm-row"><button className="adm-primary" disabled={!!task.busy}>Save details</button><Status {...task} /></div>
    </form>
  );
}

function Profile({ id, onClose, onOpen, onSaved }) {
  const [c, setC] = useState(null);
  const [err, setErr] = useState('');
  const seq = useRef(0);
  const task = useTask();
  useEffect(() => {
    const n = ++seq.current; // a slow answer for the person clicked before must not replace this one
    setC(null); setErr('');
    api(`/citizens/${encodeURIComponent(id)}`).then((d) => n === seq.current && setC(d)).catch((e) => n === seq.current && setErr(e.message));
  }, [id]);
  const title = Object.fromEntries((c?.eligibility || []).map((e) => [e.request_type, e.title]));
  return (
    <Drawer title={c ? noName(c.name) : err ? 'Citizen' : 'Loading…'} onClose={onClose}
      sub={c && `${c.mobile || 'No number'} · ${c.saved ? 'Saved on this number' : c.history.length ? 'Applied, but not saved yet' : 'Came to Cheppu, has not applied'}`}>
      {err && <p className="adm-err" role="alert">{err}</p>}
      {c && (
        <>
          <section className="adm-stack"><h4>Next step</h4>
            {!c.next_steps.length && <p className="adm-msg">Nothing to do for this person now.</p>}
            {c.next_steps.map((s) => (
              <div key={s.ref || s.title} className="adm-elig">
                {s.urgent && <span className="adm-pill st-critical">Urgent</span>} <b>{s.title}</b>{s.ref && <small> · {s.ref}</small>}
                <p className="adm-msg">{s.text}</p>
              </div>
            ))}
          </section>
          {c.others.length > 0 && (
            <section className="adm-stack"><h4>Other people on this number</h4>
              <div className="adm-row">{c.others.map((o) => <button key={o.id} type="button" onClick={() => onOpen(o.id)}>{noName(o.name)}</button>)}</div>
            </section>
          )}
          {c.saved ? <Details key={c.id} c={c} onChange={(d) => { setC(d); onSaved(); }} /> : (
            <section className="adm-stack"><h4>Details from their last form</h4>
              <p className="adm-msg">Nothing is saved for this person yet, so there is nothing to edit.</p>
              <dl className="adm-dl">{Object.entries(c.details).map(([k, v]) => <div key={k}><dt>{label(k)}</dt><dd>{String(v)}</dd></div>)}</dl>
            </section>
          )}
          <section className="adm-stack"><h4>What they came for ({c.intents.length})</h4>
            {!c.intents.length && <p className="adm-msg">No visits recorded yet.</p>}
            {c.intents.map((i) => (
              <div key={i.id} className="adm-elig">
                <Came outcome={i.outcome} /> <b>{i.title}</b><small> · {day(i.at)}, {i.channel}</small>
                {i.reason && <p className="adm-msg">{i.reason}</p>}
                {i.missing.length > 0 && <p className="adm-msg">Still missing: {i.missing.join(', ')}</p>}
                {i.guidance && <p className="adm-msg"><b>Guidance:</b> {i.guidance}</p>}
                {i.outcome !== 'submitted' && i.outcome !== 'asked' && <p className="adm-msg">{i.campaign_id ? 'They can apply now: Cheppu put them in a campaign.' : i.notify ? 'Cheppu adds them to a campaign when they can apply.' : 'They asked not to be told later.'}</p>}
              </div>
            ))}
          </section>
          <section className="adm-stack"><h4>Eligibility by service</h4>
            {!c.eligibility.length && <p className="adm-msg">No applications yet.</p>}
            {c.eligibility.map((e) => (
              <div key={e.request_type} className="adm-elig">
                <span className={`adm-pill st-${STANDING[e.standing]}`}>{e.standing}</span> <b>{e.title}</b>
                <small> · {e.tries} application{e.tries > 1 ? 's' : ''}, last {day(e.applied)} · {e.ref}</small>
                {e.standing === 'rejected' && (
                  <p className="adm-msg">{REASONS[e.reason] || 'No reason recorded'}{e.missing_docs.length > 0 && `: needs ${e.missing_docs.join(', ')}`}{e.note && ` (${e.note})`}</p>
                )}
              </div>
            ))}
          </section>
          <section className="adm-stack"><h4>Applications ({c.history.length})</h4>
            {c.history.length > 0 && (
              <div className="adm-scroll"><table className="adm-table">
                <thead><tr><th>Date</th><th>Reference</th><th>Service</th><th>Status</th><th><span className="sr-only">Letter</span></th></tr></thead>
                <tbody>{c.history.map((h) => (
                  <tr key={h.id}><td>{day(h.created_at)}</td><td><code>{h.ref}</code></td><td>{title[h.request_type] || label(h.request_type || '')}</td><td>{pill(h.status)}</td>
                    <td><button type="button" aria-label={`Open the letter for ${h.ref}`} onClick={() => task.run('Opening…', () => openPdf(`/submissions/${encodeURIComponent(h.id)}/pdf`))}>Open PDF</button></td></tr>
                ))}</tbody>
              </table></div>
            )}
            <Status {...task} />
          </section>
        </>
      )}
    </Drawer>
  );
}

export function Citizens() {
  const [typed, setTyped] = useState('');
  const [q, setQ] = useState(''); // what is searched: the typing, 250 ms after the last key
  const [tab, setTab] = useState('');
  const [page, setPage] = useState(1);
  const [tick, setTick] = useState(0); // bumped after an edit, to reload the list
  const [data, setData] = useState(null);
  const [busy, setBusy] = useState(true);
  const [err, setErr] = useState('');
  const [open, setOpen] = useState(null);
  const seq = useRef(0);

  useEffect(() => {
    const t = setTimeout(() => { setQ(typed.trim()); setPage(1); }, 250);
    return () => clearTimeout(t);
  }, [typed]);

  useEffect(() => {
    const n = ++seq.current; // only the latest request may show its answer
    setBusy(true); setErr('');
    api(`/citizens?${new URLSearchParams({ q, standing: tab, page, size: SIZE })}`)
      .then((d) => { if (n === seq.current) { setData(d); if (!d.items.length && d.total && page > 1) setPage(1); } })
      .catch((e) => n === seq.current && setErr(e.message))
      .finally(() => n === seq.current && setBusy(false));
  }, [q, tab, page, tick]);

  const counts = data?.counts || {};
  const filtered = q || tab;
  const reset = () => { setTyped(''); setQ(''); setTab(''); setPage(1); };
  return (
    <>
      <PageHead title="Citizens" sub={data ? `${fmt(filtered ? data.total : counts.all)} ${filtered ? (data.total === 1 ? 'match' : 'matches') : counts.all === 1 ? 'person' : 'people'}, saved or applied. Open one to see their profile.` : 'Everyone who is saved on a number or has applied.'}>
        <Search value={typed} onChange={setTyped} placeholder="Search by name, mobile, village or mandal" />
      </PageHead>
      <Tabs label="Show" items={TABS.map(([id, text, k]) => [id, text, counts[k]])} value={tab} onChange={(v) => { setTab(v); setPage(1); }} />
      {err && <p className="adm-err" role="alert">{err}</p>}
      <div className="adm-card adm-scroll" aria-busy={busy}>
        {!data && busy && <p className="adm-msg">Loading…</p>}
        {data && data.items.length > 0 && (
          <table className="adm-table cit-table">
            <thead><tr><th>Citizen</th><th>Mobile</th><th>Applications</th><th>Latest application</th><th>Came for, not finished</th><th>Last activity</th></tr></thead>
            <tbody>{data.items.map((p) => (
              <tr key={p.id} className="adm-click" aria-selected={open === p.id} onClick={() => setOpen(p.id)}>
                <td><button type="button" className="cit-name" onClick={() => setOpen(p.id)}>{noName(p.name)}</button>
                  <small className="adm-msg">{p.village || 'No village'}{!p.saved && ' · not saved yet'}</small></td>
                <td>{p.mobile || 'No number'}</td>
                <td>{p.applications}{p.open > 0 && <small className="adm-msg">{p.open} waiting</small>}</td>
                <td>{p.latest ? <>{p.latest.title} {pill(p.latest.status)}<small className="adm-msg">{p.latest.ref}, {day(p.latest.date)}</small></> : <span className="adm-msg">None yet</span>}</td>
                <td>{p.came_for ? <>{p.came_for.title} <Came outcome={p.came_for.outcome} /></> : '–'}</td>
                <td>{day(p.updated)}</td>
              </tr>
            ))}</tbody>
          </table>
        )}
        {data && !data.items.length && !busy && !err && (filtered
          ? <Empty title="Nobody matches">Try a shorter name, or part of the mobile number. <button type="button" className="adm-link" onClick={reset}>Clear search and filters</button></Empty>
          : <Empty title="No citizens yet">People appear here once they apply, by voice or on the form, or are saved on a mobile number.</Empty>)}
      </div>
      {data && <Pager page={page} size={SIZE} total={data.total} onPage={setPage} />}
      {open && <Profile id={open} onClose={() => setOpen(null)} onOpen={setOpen} onSaved={() => setTick((t) => t + 1)} />}
    </>
  );
}
