import { useState } from 'react';

// Public /track: a citizen checks a request with their mobile and the CH- reference. Shows status only, never personal details.
const STATUS = {
  received: ['Received', 'అందింది'], in_progress: ['In progress', 'పరిశీలనలో ఉంది'], approved: ['Approved', 'ఆమోదించబడింది'],
  rejected: ['Rejected', 'తిరస్కరించబడింది'], closed: ['Closed', 'ముగిసింది'],
};

export default function Track() {
  const [f, setF] = useState({ mobile: '', ref: new URLSearchParams(location.search).get('ref') || '' });
  const [res, setRes] = useState(null);
  const [err, setErr] = useState('');
  const [busy, setBusy] = useState(false);
  const check = async (e) => {
    e.preventDefault();
    setBusy(true); setErr(''); setRes(null);
    try {
      const r = await fetch(`/api/track?${new URLSearchParams(f)}`);
      const body = await r.json();
      if (!r.ok) throw new Error(r.status === 404 ? 'No request found. Check the mobile number and reference. / వివరాలు సరిపోలలేదు.' : body.detail || 'Failed');
      setRes(body);
    } catch (x) { setErr(x.message); } finally { setBusy(false); }
  };
  const [en, te] = STATUS[res?.status] || [res?.status, ''];
  return (
    <main className="track">
      <h1>Track your request <small>మీ అర్జీ స్థితి</small></h1>
      <form onSubmit={check}>
        <label>Mobile number / మొబైల్ నంబర్
          <input value={f.mobile} onChange={(e) => setF({ ...f, mobile: e.target.value })} inputMode="tel" autoComplete="tel" required />
        </label>
        <label>Reference / రిఫరెన్స్ (CH-…)
          <input value={f.ref} onChange={(e) => setF({ ...f, ref: e.target.value })} placeholder="CH-1A2B3C" required />
        </label>
        <button disabled={busy}>{busy ? '…' : 'Check / చూడండి'}</button>
      </form>
      {err && <p className="track-err" role="alert">{err}</p>}
      {res && (
        <section className="track-card" aria-live="polite">
          <p className="track-status">{en}{te && <span> · {te}</span>}</p>
          <p><b>{res.title}</b> · {res.ref}</p>
          {res.office && <p>{res.office}</p>}
          <p>Submitted {new Date(res.submitted_at).toLocaleDateString()}{res.updated_at && ` · updated ${new Date(res.updated_at * 1000).toLocaleDateString()}`}</p>
          {res.note && <p className="track-note">{res.note}</p>}
        </section>
      )}
    </main>
  );
}
