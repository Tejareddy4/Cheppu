import { useEffect, useState } from 'react';
import { api } from './Admin.jsx';
import { Empty, Pager } from './AdminUi.jsx';

const SIZE = 25;
const ERRORS = {
  configuration: 'Check the WhatsApp server address, credentials and webhook settings.',
  unauthorized: 'The provider rejected the API credentials.',
  forbidden: 'The provider did not allow this operation.',
  not_found: 'The WhatsApp instance or provider endpoint was not found.',
  rate_limited: 'The provider rate limit was reached. Try again later.',
  provider_unavailable: 'The WhatsApp provider could not be reached.',
  timeout: 'The provider did not respond in time.',
  processing_failed: 'Cheppu could not process this message.',
  delivery_failed: 'The provider did not accept the outgoing message.',
  unsupported: 'This message type is not supported. Ask for text or a voice note.',
  operation_failed: 'The operation failed. Check connection status and server logs.',
};
const LABELS = { received: 'Received', sent: 'Accepted by provider', failed: 'Failed' };

export default function WhatsAppHistory() {
  const [status, setStatus] = useState('');
  const [direction, setDirection] = useState('');
  const [page, setPage] = useState(1);
  const [refresh, setRefresh] = useState(0);
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  useEffect(() => {
    let current = true;
    setLoading(true); setError(''); setData(null);
    const query = new URLSearchParams({ limit: SIZE, offset: (page - 1) * SIZE, status, direction });
    api(`/whatsapp/history?${query}`).then((result) => {
      if (!current) return;
      const lastPage = Math.max(1, Math.ceil(result.total / SIZE));
      if (page > lastPage) setPage(lastPage);
      else setData(result);
    })
      .catch((err) => { if (current) setError(err.message); })
      .finally(() => { if (current) setLoading(false); });
    return () => { current = false; };
  }, [status, direction, page, refresh]);
  const filter = (set) => (event) => { set(event.target.value); setPage(1); };
  return <section className="adm-card" aria-labelledby="whatsapp-history-title">
    <h2 id="whatsapp-history-title">WhatsApp message history</h2>
    <p className="adm-msg">History starts after this update. Phone numbers are masked and sensitive numbers are removed from message text. Accepted by provider does not confirm delivery or reading.</p>
    <div className="adm-row">
      <label>Status <select value={status} onChange={filter(setStatus)} aria-label="Message status">
        <option value="">All statuses</option><option value="failed">Failed</option><option value="received">Received</option><option value="sent">Accepted by provider</option>
      </select></label>
      <label>Direction <select value={direction} onChange={filter(setDirection)} aria-label="Message direction">
        <option value="">Both directions</option><option value="inbound">Incoming</option><option value="outbound">Outgoing</option>
      </select></label>
      <button type="button" disabled={loading} onClick={() => setRefresh((value) => value + 1)}>Refresh history</button>
    </div>
    {loading && <p role="status">Loading message history…</p>}
    {error && <p className="adm-err" role="alert">History could not be loaded: {error} <button type="button" onClick={() => setRefresh((value) => value + 1)}>Try history again</button></p>}
    {data && !data.items.length && <Empty title={status || direction ? 'No messages match these filters' : 'No message history yet'}>History starts after this update. Send a message to the linked number, then refresh this list.</Empty>}
    {!!data?.items.length && <>
      <div className="adm-scroll"><table className="adm-table">
        <thead><tr><th>Time</th><th>Contact</th><th>Direction and status</th><th>Message and diagnostics</th></tr></thead>
        <tbody>{data.items.map((item) => <tr key={item.id}>
          <td><time dateTime={new Date(item.at * 1000).toISOString()}>{new Date(item.at * 1000).toLocaleString('en-IN', { timeZone: 'Asia/Kolkata' })} IST</time></td>
          <td><code>{item.phone}</code></td>
          <td>{item.direction === 'inbound' ? 'Incoming' : 'Outgoing'}<br /><span className={`adm-pill st-${item.status === 'failed' ? 'critical' : item.status === 'sent' ? 'good' : 'neutral'}`}>{LABELS[item.status] || item.status}</span></td>
          <td style={{ maxWidth: '44rem', overflowWrap: 'anywhere', whiteSpace: 'pre-wrap' }}>
            {item.body || <span className="adm-msg">No text recorded</span>}
            {item.error && <p className="adm-err">{ERRORS[item.error] || item.error}</p>}
          </td>
        </tr>)}</tbody>
      </table></div>
      <Pager page={page} size={SIZE} total={data.total} onPage={setPage} />
    </>}
  </section>;
}
