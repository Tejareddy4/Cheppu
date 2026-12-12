import { useEffect, useMemo, useState } from 'react';
import { listForms, listMeetings } from './api.js';
import Toasts, { toast } from './components/Toasts.jsx';

/* Public homepage: everything a citizen needs without signing in — a short intro, upcoming/past
   meetings and every government form the office has uploaded, grouped by the office that handles it.
   The voice-first assistant lives at /kiosk; the guided form filler at /forms.

   NOTE: date/time helpers are duplicated here on purpose. Importing them from Admin.jsx would drag
   the whole admin bundle into the public homepage. */

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const prettyDate = (d) => { try { return new Date(`${d}T00:00:00`).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' }); } catch { return d; } };
const prettyTime = (t) => {
  const [h, m] = String(t || '').split(':').map(Number);
  if (!Number.isFinite(h)) return t;
  const ampm = h >= 12 ? 'PM' : 'AM';
  return `${h % 12 || 12}:${String(Number.isFinite(m) ? m : 0).padStart(2, '0')} ${ampm}`;
};
// "2026-12-15" -> { day: '15', month: 'Dec' } for the calendar badge on a meeting card.
const badge = (d) => {
  const dt = new Date(`${d}T00:00:00`);
  return Number.isNaN(dt) ? { day: '–', month: '' } : { day: dt.getDate(), month: MONTHS[dt.getMonth()] };
};

function MeetingCard({ m, past }) {
  const b = badge(m.date);
  return (
    <article className={`home-meeting${past ? ' past' : ''}`}>
      <div className="home-badge" aria-hidden="true"><b>{b.day}</b><span>{b.month}</span></div>
      <div className="home-meeting-main">
        <h3>{m.name}</h3>
        <p className="home-when">{prettyDate(m.date)} · {prettyTime(m.time)}{past ? ' · held' : ' · upcoming'}</p>
        {m.description && <p className="home-desc">{m.description}</p>}
        {!!m.agenda?.length && (
          <details className="home-agenda">
            <summary>Agenda ({m.agenda.length})</summary>
            <ol>
              {m.agenda.map((a, i) => (
                <li key={i}><b>{a.name}</b>{a.description ? ` — ${a.description}` : ''}</li>
              ))}
            </ol>
          </details>
        )}
      </div>
    </article>
  );
}

export default function Home() {
  const [forms, setForms] = useState(null);   // null = still loading
  const [meetings, setMeetings] = useState(null);
  const [cat, setCat] = useState('All');      // the office filter chip

  useEffect(() => {
    listForms().then((r) => setForms(r.forms)).catch((e) => { setForms([]); toast.push('Could not load the forms: ' + e.message); });
    listMeetings().then(setMeetings).catch((e) => { setMeetings({ upcoming: [], past: [] }); toast.push('Could not load the meetings: ' + e.message); });
  }, []);

  // Group the forms by the office that handles them; that office is the category chip.
  const categories = useMemo(() => {
    const counts = new Map();
    for (const f of forms || []) {
      const k = (f.office || '').trim() || 'Other offices';
      counts.set(k, (counts.get(k) || 0) + 1);
    }
    return [['All', (forms || []).length], ...[...counts.entries()].sort(([a], [b]) => a.localeCompare(b))];
  }, [forms]);
  const shown = (forms || []).filter((f) => cat === 'All' || ((f.office || '').trim() || 'Other offices') === cat);

  return (
    <div className="home">
      <Toasts />
      <header className="home-nav">
        <a className="home-brand" href="/">Cheppu<span>portal</span></a>
        <nav aria-label="Main">
          <a className="home-link" href="/forms">Forms</a>
          <a className="home-link" href="/admin">Admin</a>
          <a className="home-cta" href="/kiosk">🎙 Speak to Cheppu</a>
        </nav>
      </header>

      <main className="home-main">
        <section className="home-hero">
          <h1>Government office work,<br />explained in your language.</h1>
          <p>
            Speak about your problem in any of 11 Indian languages, answer a few questions and walk out
            with a filled form or a ready letter. Browse the office's forms and meetings below — no account needed.
          </p>
          <div className="home-row">
            <a className="home-btn" href="/kiosk">🎙 Start the voice assistant</a>
            <a className="home-btn ghost" href="/forms">Fill a form instead</a>
          </div>
        </section>

        <section aria-labelledby="meetings-h">
          <div className="home-section-head">
            <h2 id="meetings-h">Meetings</h2>
            {meetings && <span className="home-chip">{meetings.upcoming.length} upcoming</span>}
          </div>
          {!meetings && <p className="home-empty">Loading meetings…</p>}
          {meetings && (
            <>
              {!meetings.upcoming.length && <p className="home-empty">No meetings scheduled right now. Check back soon.</p>}
              <div className="home-grid">
                {meetings.upcoming.map((m) => <MeetingCard key={m.id} m={m} />)}
              </div>
              {!!meetings.past.length && (
                <details className="home-past">
                  <summary>Past meetings ({meetings.past.length})</summary>
                  <div className="home-grid">
                    {meetings.past.map((m) => <MeetingCard key={m.id} m={m} past />)}
                  </div>
                </details>
              )}
            </>
          )}
        </section>

        <section aria-labelledby="forms-h">
          <div className="home-section-head">
            <h2 id="forms-h">Government forms</h2>
            {forms && <span className="home-chip">{forms.length} ready to fill</span>}
          </div>
          {!!forms?.length && (
            <div className="home-chips" role="tablist" aria-label="Filter forms by office">
              {categories.map(([name, n]) => (
                <button key={name} role="tab" aria-selected={cat === name}
                        className={`home-chip${cat === name ? ' on' : ''}`} onClick={() => setCat(name)}>
                  {name} ({n})
                </button>
              ))}
            </div>
          )}
          {!forms && <p className="home-empty">Loading forms…</p>}
          {forms && !forms.length && (
            <p className="home-empty">No forms yet. The office uploads them in the <a href="/admin">admin portal</a>, and they appear here automatically.</p>
          )}
          {!!shown.length && (
            <div className="home-grid">
              {shown.map((f) => (
                <article className="home-form" key={f.id}>
                  <h3>{f.title}</h3>
                  <p className="home-desc">
                    {f.office ? `Handled by: ${f.office}. ` : ''}
                    {f.documents?.length ? `Attach: ${f.documents.join(', ')}. ` : ''}
                    {f.fields.length} question{f.fields.length === 1 ? '' : 's'} to answer.
                  </p>
                  <div className="home-row">
                    <a className="home-btn small" href="/forms">Fill this form</a>
                    <span className="home-lang">{f.form_lang || 'en-IN'}</span>
                  </div>
                </article>
              ))}
            </div>
          )}
          {forms && !!forms.length && !shown.length && <p className="home-empty">No forms in this category.</p>}
        </section>
      </main>

      <footer className="home-foot">
        <p>Cheppu — a voice-first letter writer for rural citizens. Office and document details are samples; verify them before real use.</p>
        <p><a href="/kiosk">Voice assistant</a> · <a href="/forms">Forms</a> · <a href="/admin">Office admin</a></p>
      </footer>
    </div>
  );
}
