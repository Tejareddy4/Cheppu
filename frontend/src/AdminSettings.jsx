import { useEffect, useState } from 'react';
import { api, json, Status, useTask } from './Admin.jsx';
import { ask } from './components/Confirm.jsx';

/* ---------- settings: WhatsApp, help line, departments ---------- */

const STATE = { open: ['good', 'Connected'], connecting: ['warning', 'Waiting for the phone'], close: ['critical', 'Not linked'], missing: ['neutral', 'Not linked yet'] };

function Connection({ ready }) {
  const [state, setState] = useState('');
  const [qr, setQr] = useState(null);
  const [mobile, setMobile] = useState('');
  const [said, setSaid] = useState('');
  const task = useTask();
  const wa = (p, o) => api(`/api/whatsapp/connection${p}`, o);
  const check = async () => { const s = (await wa('')).state; setState(s); if (s === 'open') setQr(null); };
  useEffect(() => { if (ready) task.run('Checking…', check); }, [ready]); // eslint-disable-line react-hooks/exhaustive-deps
  // While the code is on screen, ask every 4 seconds if the phone has scanned it.
  useEffect(() => {
    if (!qr) return undefined;
    const id = setInterval(() => check().catch(() => {}), 4000);
    return () => clearInterval(id);
  }, [qr]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!ready) return <p className="adm-msg">Save the server address and key first. Then link the phone here.</p>;
  const link = () => task.run('Asking for the code…', async () => { const r = await wa('/link', { method: 'POST' }); setState(r.state); setQr(r.state === 'open' ? null : r); });
  const logout = async () => {
    if (!(await ask({ title: 'Unlink WhatsApp', message: 'Unlink this phone? Cheppu stops answering and sending on WhatsApp until it is linked again.', confirmLabel: 'Unlink' }))) return;
    task.run('Unlinking…', async () => { await wa('/logout', { method: 'POST' }); await check(); });
  };
  const test = (e) => { e.preventDefault(); setSaid(''); task.run('Sending…', async () => { await wa('/test', json('POST', { mobile })); setSaid('Sent. Check that phone.'); }); };
  const [tone, text] = STATE[state] || ['neutral', 'Unknown'];
  return (
    <div className="adm-stack">
      <div className="adm-row"><span className={`adm-pill st-${tone}`} role="status">{text}</span>
        {state !== 'open' && <button type="button" className="adm-primary" disabled={!!task.busy} onClick={link}>{qr ? 'New code' : 'Link a phone'}</button>}
        <button type="button" disabled={!!task.busy} onClick={() => task.run('Checking…', check)}>Check again</button>
        {state === 'open' && <button type="button" className="adm-danger" disabled={!!task.busy} onClick={logout}>Unlink</button>}
        <Status {...task} /></div>
      {qr && (
        <div className="adm-row">
          {qr.qr ? <img className="adm-qr" src={qr.qr} alt="WhatsApp QR code" width="240" height="240" /> : <p>No code yet. Press New code in a few seconds.</p>}
          <ol><li>Open WhatsApp on the office phone.</li><li>Open Linked devices, then Link a device.</li><li>Scan this code.</li>{qr.pairing_code && <li>Or type this code: <code>{qr.pairing_code}</code></li>}</ol>
        </div>
      )}
      {state === 'open' && <form className="adm-row" onSubmit={test}><input type="tel" value={mobile} onChange={(e) => setMobile(e.target.value)} placeholder="10-digit mobile" aria-label="Mobile for the test message" required /><button disabled={!!task.busy}>Send a test message</button>{said && <span className="adm-msg" role="status">{said}</span>}</form>}
    </div>
  );
}

function Departments() {
  const [list, setList] = useState([]);
  const [said, setSaid] = useState('');
  const task = useTask();
  const take = (d) => setList(d.departments.map((x) => ({ ...x, id: x.key, words: x.keywords.join(', ') })));
  useEffect(() => { task.run('Loading…', async () => take(await api('/departments'))); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const set = (i, k) => (e) => { setSaid(''); setList(list.map((d, j) => (j === i ? { ...d, [k]: e.target.value } : d))); };
  const save = (e) => {
    e.preventDefault();
    const departments = list.map(({ words, id, ...d }) => ({ ...d, days: Number(d.days), keywords: words.split(',').map((w) => w.trim()).filter(Boolean) }));
    task.run('Saving…', async () => { take(await api('/departments', json('PUT', { departments }))); setSaid('Saved.'); });
  };
  return (
    <form className="adm-card" onSubmit={save}>
      <h3>Departments</h3>
      <p className="adm-msg">A new grievance goes to the department whose words it uses. The first department takes everything else. When a grievance is forwarded, the officer's WhatsApp gets the reference, place and problem, never the citizen's name or number.</p>
      <div className="adm-scroll"><table className="adm-table adm-fields">
        <thead><tr><th>Department</th><th>Officer</th><th>Officer's WhatsApp</th><th>Days to solve</th><th>Words that send a problem here</th><th /></tr></thead>
        <tbody>{list.map((d, i) => (
          <tr key={d.id}>
            <td><input type="text" value={d.name} onChange={set(i, 'name')} required aria-label="Department name" /></td>
            <td><input type="text" value={d.officer} onChange={set(i, 'officer')} aria-label={`Officer of ${d.name}`} /></td>
            <td><input type="tel" value={d.mobile} onChange={set(i, 'mobile')} aria-label={`WhatsApp of ${d.name}`} /></td>
            <td><input type="number" className="adm-short" min="1" max="365" value={d.days} onChange={set(i, 'days')} required aria-label={`Days for ${d.name}`} /></td>
            <td><textarea rows={2} value={d.words} onChange={set(i, 'words')} aria-label={`Words for ${d.name}`} /></td>
            <td>{i > 0 && <button type="button" className="adm-x" aria-label={`Remove ${d.name || 'department'}`} onClick={() => setList(list.filter((_, j) => j !== i))}>✕</button>}</td>
          </tr>))}</tbody>
      </table></div>
      <div className="adm-row"><button className="adm-primary" disabled={!!task.busy}>Save departments</button>
        <button type="button" onClick={() => setList([...list, { id: crypto.randomUUID(), key: '', name: '', officer: '', mobile: '', days: 21, words: '' }])}>Add a department</button>
        {said && <span className="adm-msg" role="status">{said}</span>}<Status {...task} /></div>
    </form>
  );
}

export function Settings() {
  const [d, setD] = useState(null);
  const [v, setV] = useState({});
  const [key, setKey] = useState('');
  const [said, setSaid] = useState('');
  const task = useTask();
  const take = (x) => { setD(x); setKey(''); setV({ ...x.values, WHATSAPP_WEBHOOK_URL: x.values.WHATSAPP_WEBHOOK_URL || `${location.origin}/api/whatsapp/webhook` }); };
  useEffect(() => { task.run('Loading…', async () => take(await api('/settings'))); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const set = (k) => (e) => { setSaid(''); setV({ ...v, [k]: e.target.value }); };
  const save = (e) => { e.preventDefault(); task.run('Saving…', async () => { take(await api('/settings', json('PUT', { values: v, key }))); setSaid('Saved.'); }); };
  if (!d) return <Status {...task} />;
  const local = /\/\/(localhost|127\.)/.test(v.WHATSAPP_WEBHOOK_URL);
  return (
    <>
      <div className="adm-toolbar"><h2>Settings</h2><Status {...task} /></div>
      <div className="adm-grid2">
        <form className="adm-card" onSubmit={save}>
          <h3>WhatsApp server (Evolution API)</h3>
          <label className="adm-field">Server address<input type="url" value={v.EVOLUTION_API_URL} onChange={set('EVOLUTION_API_URL')} placeholder="https://evolution.example.com" /></label>
          <label className="adm-field">API key<input type="password" autoComplete="new-password" value={key} onChange={(e) => { setSaid(''); setKey(e.target.value); }} placeholder={d.key ? `Saved (${d.key}). Type to replace it` : 'AUTHENTICATION_API_KEY of the server'} /></label>
          <label className="adm-field">Instance name<input type="text" value={v.EVOLUTION_INSTANCE} onChange={set('EVOLUTION_INSTANCE')} pattern="[A-Za-z0-9_\-]+" title="Letters, numbers, - and _" /></label>
          <label className="adm-field">Where the server sends messages<input type="url" value={v.WHATSAPP_WEBHOOK_URL} onChange={set('WHATSAPP_WEBHOOK_URL')} /></label>
          {local && <p className="adm-msg">The server must be able to reach this address. localhost works only when both run on this computer.</p>}
          <h3>Office</h3>
          <label className="adm-field">Public support phone shown on the website<input type="tel" value={v.PUBLIC_SUPPORT_PHONE || ''} onChange={set('PUBLIC_SUPPORT_PHONE')} placeholder="+91 and the phone number" /></label>
          <label className="adm-field">Public calling hours (optional)<input type="text" maxLength={160} value={v.PUBLIC_SUPPORT_HOURS || ''} onChange={set('PUBLIC_SUPPORT_HOURS')} placeholder="For example: Monday to Friday, 10 am to 5 pm IST" /></label>
          <label className="adm-field">Office WhatsApp that gets a copy of every letter<input type="tel" value={v.WHATSAPP_OFFICE_TO} onChange={set('WHATSAPP_OFFICE_TO')} placeholder="Empty: no copy" /></label>
          <label className="adm-field">Help line told to callers who ask for a person<input type="text" value={v.OFFICE_HELPLINE} onChange={set('OFFICE_HELPLINE')} placeholder="040 1234 5678, Monday to Friday 10 to 5" /></label>
          <div className="adm-row"><button className="adm-primary" disabled={!!task.busy}>Save settings</button>{said && <span className="adm-msg" role="status">{said}</span>}</div>
        </form>
        <div className="adm-card">
          <h3>WhatsApp phone</h3>
          <Connection key={d.values.EVOLUTION_API_URL + d.values.EVOLUTION_INSTANCE + d.key} ready={!!(d.values.EVOLUTION_API_URL && d.key)} />
          <p className="adm-msg">Once linked, people can chat with Cheppu on this number, get their letter there, and get a message when the status of their request changes. This uses WhatsApp Web, which is unofficial: WhatsApp can block a number that sends bulk messages. Use a separate office number.</p>
        </div>
      </div>
      <Departments />
    </>
  );
}
