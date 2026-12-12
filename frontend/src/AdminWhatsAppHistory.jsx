import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { api, json } from './Admin.jsx';
import { Empty, Pager } from './AdminUi.jsx';
import { WHATSAPP_TEMPLATES, formatSelection } from './whatsappTemplates.js';
import WhatsAppText from './components/WhatsAppText.jsx';
import './whatsapp-inbox.css';

const SIZE = 25;
const EMPTY_DRAFT = { text: '', attempt: null };
const statusLabel = { received: 'Received', pending: 'Sending · outcome not confirmed', sent: 'Accepted by WhatsApp', delivered: 'Delivered', read: 'Read', failed: 'Failed' };
const diagnostics = { timeout: 'The provider did not respond in time.', provider_unavailable: 'The WhatsApp provider could not be reached.', delivery_failed: 'The provider did not accept this message.', processing_failed: 'The message could not be processed.', unauthorized: 'Check the WhatsApp credentials.', forbidden: 'The provider refused this operation.', rate_limited: 'The provider rate limit was reached.', configuration: 'Check the WhatsApp connection settings.' };
const time = (at) => new Date(at * 1000).toLocaleString('en-IN', { timeZone: 'Asia/Kolkata', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
const nameOf = (c) => c.name || 'Citizen';
const mergeMessages = (old, incoming) => [...new Map([...old, ...incoming].map((item) => [item.id, item])).values()]
  .sort((a, b) => a.at - b.at || String(a.id).localeCompare(String(b.id)));

function Thread({ selected, draft, updateDraft, onBack, onChanged }) {
  const [conversation, setConversation] = useState(selected);
  const [messages, setMessages] = useState([]);
  const [loading, setLoading] = useState(true);
  const [more, setMore] = useState(false);
  const [older, setOlder] = useState(false);
  const [sending, setSending] = useState(false);
  const [changingMode, setChangingMode] = useState(false);
  const [error, setError] = useState('');
  const [sendError, setSendError] = useState('');
  const [refresh, setRefresh] = useState(0);
  const [language, setLanguage] = useState('en-IN');
  const [template, setTemplate] = useState('');
  const mounted = useRef(true), removed = useRef(false), sequence = useRef(0), loaded = useRef(false), inFlight = useRef(false);
  const scroller = useRef(null), input = useRef(null), anchor = useRef(null);
  const path = `/whatsapp/conversations/${encodeURIComponent(selected.id)}`;
  const unavailable = () => { removed.current = true; sequence.current++; setMessages([]); setConversation({ id: selected.id, name: 'Conversation unavailable', phone: '', mode: 'team', can_reply: false }); updateDraft(() => EMPTY_DRAFT); setMore(false); setOlder(false); setSending(false); setChangingMode(false); setError('This conversation no longer exists. Return to the citizen list.'); onChanged(); };

  useEffect(() => { mounted.current = true; return () => { mounted.current = false; sequence.current++; }; }, []);
  const rememberScroll = (loadingOlder = false) => {
    const box = scroller.current;
    if (box) anchor.current = { top: box.scrollTop, height: box.scrollHeight, older: loadingOlder, bottom: box.scrollHeight - box.scrollTop - box.clientHeight < 100 };
  };
  useLayoutEffect(() => {
    const box = scroller.current, saved = anchor.current;
    if (!box) return;
    if (saved?.older) box.scrollTop = saved.top + box.scrollHeight - saved.height;
    else if (!saved || saved.bottom) box.scrollTop = box.scrollHeight;
    anchor.current = null;
  }, [messages]);

  useEffect(() => {
    let active = true, fetching = false;
    const load = async () => {
      if (fetching || removed.current) return;
      fetching = true;
      const ticket = ++sequence.current;
      try {
        const result = await api(`${path}/messages?limit=50`);
        if (!active || removed.current || ticket !== sequence.current) return;
        rememberScroll(); setMessages((old) => mergeMessages(old, result.items));
        setConversation(result.conversation); setError('');
        if (!loaded.current) { setMore(result.has_more); loaded.current = true; }
      } catch (e) { if (active && !removed.current && ticket === sequence.current) { if (e.status === 404) unavailable(); else setError(e.message); } }
      finally { fetching = false; if (active) setLoading(false); }
    };
    load(); const timer = setInterval(load, 10000);
    return () => { active = false; clearInterval(timer); };
  }, [path, refresh]);

  const loadOlder = async () => {
    if (removed.current || older || !messages.length) return;
    setOlder(true);
    try {
      const result = await api(`${path}/messages?${new URLSearchParams({ limit: 50, before: messages[0].id })}`);
      if (!mounted.current || removed.current) return;
      rememberScroll(true); setMessages((old) => mergeMessages(old, result.items)); setMore(result.has_more); setError('');
    } catch (e) { if (mounted.current && !removed.current) { if (e.status === 404) unavailable(); else setError(e.message); } }
    finally { if (mounted.current) setOlder(false); }
  };
  const edit = (text) => updateDraft((old) => ({ text, attempt: old.attempt?.text === text.trim() ? old.attempt : null }));
  const format = (kind) => {
    const result = formatSelection(draft.text, input.current?.selectionStart || 0, input.current?.selectionEnd || 0, kind);
    if (result.text.length > 2000) return;
    edit(result.text);
    requestAnimationFrame(() => { input.current?.focus(); input.current?.setSelectionRange(result.start, result.end); });
  };
  const insertTemplate = () => {
    const item = WHATSAPP_TEMPLATES.find((x) => x.id === template);
    if (!item) return;
    const text = [draft.text.trim(), item.variants[language]].filter(Boolean).join('\n\n');
    if (text.length > 2000) { setSendError('This template would exceed 2,000 characters. Shorten the draft first.'); return; }
    edit(text); input.current?.focus(); setSendError('');
  };
  const send = async (event) => {
    event.preventDefault();
    const text = draft.text.trim();
    if (removed.current || !text || text.length > 2000 || !conversation.can_reply || inFlight.current) return;
    const attempt = draft.attempt?.text === text ? { ...draft.attempt, confirmation: undefined } : { text, request_id: crypto.randomUUID() };
    updateDraft((old) => ({ ...old, attempt }));
    inFlight.current = true; setSending(true); setSendError(''); sequence.current++;
    try {
      const result = checking ? await api(`${path}/requests/${encodeURIComponent(attempt.request_id)}`)
        : await api(`${path}/messages`, json('POST', { text, request_id: attempt.request_id }));
      if (removed.current) return;
      if (!result.message) {
        updateDraft((old) => old.attempt?.request_id === attempt.request_id ? { ...old, attempt: { ...attempt, confirmation: 'missing' } } : old);
        if (mounted.current) setSendError('No send attempt recorded. Use Send reply to send this draft.');
        return;
      }
      if (['sent', 'delivered', 'read'].includes(result.message.status)) updateDraft((old) => old.attempt?.request_id === attempt.request_id ? EMPTY_DRAFT : old);
      if (!mounted.current) { onChanged(); return; }
      sequence.current++; rememberScroll(); setMessages((old) => mergeMessages(old, [result.message]));
      setConversation((old) => ({ ...old, mode: result.mode })); onChanged();
      if (!['sent', 'delivered', 'read'].includes(result.message.status)) setSendError(result.message.status === 'failed'
        ? 'The send failed. Your draft is kept. Edit it to start a new send.'
        : 'The outcome is not confirmed. Check send status before starting another message.');
    } catch (e) { if (mounted.current && !removed.current) { if (e.status === 404) unavailable(); else setSendError(`${e.message} Your draft is kept. Check send status before trying a new message.`); } }
    finally { inFlight.current = false; if (mounted.current) setSending(false); }
  };
  const changeMode = async () => {
    if (removed.current || changingMode || inFlight.current) return;
    setChangingMode(true); setSendError(''); sequence.current++;
    try {
      const result = await api(`${path}/mode`, json('POST', { mode: conversation.mode === 'team' ? 'bot' : 'team' }));
      if (!mounted.current || removed.current) return;
      sequence.current++; setConversation((old) => ({ ...old, mode: result.mode })); onChanged();
    } catch (e) { if (mounted.current && !removed.current) { if (e.status === 404) unavailable(); else setSendError(e.message); } }
    finally { if (mounted.current) setChangingMode(false); }
  };
  const checking = draft.attempt?.text === draft.text.trim() && draft.attempt?.confirmation !== 'missing';
  return <section className="wa-thread" aria-label={`Conversation with ${nameOf(conversation)}`}>
    <header className="wa-thread-head">
      <button className={`wa-back ${!conversation.can_reply ? 'wa-read-only-back' : ''}`} type="button" onClick={onBack}>← Citizens</button>
      <span className="wa-avatar" aria-hidden="true">{nameOf(conversation).slice(0, 1)}</span>
      <div className="wa-person"><h3>{nameOf(conversation)}</h3><span>{conversation.phone} · {conversation.mode === 'team' ? 'Team is replying' : 'Assistant is replying'}</span></div>
      <button type="button" disabled={changingMode || sending || !conversation.can_reply} onClick={changeMode}>{changingMode ? 'Updating…' : conversation.mode === 'team' ? 'Resume assistant' : 'Take over'}</button>
      <button type="button" onClick={() => setRefresh((x) => x + 1)} aria-label="Refresh conversation">↻</button>
    </header>
    {error && <div className="wa-alert" role="alert">Messages could not be refreshed: {error} <button type="button" onClick={() => setRefresh((x) => x + 1)}>Try messages again</button></div>}
    <div className="wa-messages" ref={scroller} role="log" aria-label="Conversation messages" aria-live="polite">
      {loading && <p role="status">Loading conversation…</p>}
      {more && <button className="wa-earlier" type="button" disabled={older} onClick={loadOlder}>{older ? 'Loading earlier…' : 'Load earlier messages'}</button>}
      {!loading && !messages.length && <Empty title="Start the conversation">Write a helpful reply below.</Empty>}
      {messages.map((message) => <article key={message.id} className={`wa-bubble ${message.direction === 'outbound' ? 'wa-out' : 'wa-in'} ${message.status === 'failed' ? 'wa-failed' : ''}`}>
        <span className="wa-sender">{message.direction === 'inbound' ? nameOf(conversation) : message.actor === 'bot' || !message.actor ? 'Cheppu assistant' : 'Team'}</span>
        <WhatsAppText text={message.body || 'No text recorded'} />
        {message.error && <p className="wa-message-error">{diagnostics[message.error] || 'The operation failed. Check connection status.'}</p>}
        <footer><time dateTime={new Date(message.at * 1000).toISOString()}>{time(message.at)} IST</time><span>{statusLabel[message.status] || message.status}</span></footer>
      </article>)}
    </div>
    <form className="wa-compose" onSubmit={send}>
      <div className="wa-template-row">
        <label>Quick reply<select aria-label="Reply template" value={template} onChange={(e) => setTemplate(e.target.value)} disabled={sending}><option value="">Choose a template</option>{WHATSAPP_TEMPLATES.map((x) => <option key={x.id} value={x.id}>{x.title}</option>)}</select></label>
        <label>Language<select aria-label="Template language" value={language} onChange={(e) => setLanguage(e.target.value)} disabled={sending}><option value="en-IN">English</option><option value="te-IN">తెలుగు</option><option value="hi-IN">हिन्दी</option></select></label>
        <button type="button" disabled={!template || sending} onClick={insertTemplate}>Insert template</button>
      </div>
      <div className="wa-format" role="group" aria-label="Message formatting"><button type="button" disabled={sending} onClick={() => format('bold')}><b>Bold</b></button><button type="button" disabled={sending} onClick={() => format('italic')}><i>Italic</i></button><button type="button" disabled={sending} onClick={() => format('list')}>List</button><span>{draft.text.length}/2,000</span></div>
      <label className="sr-only" htmlFor="wa-reply">Reply to citizen</label>
      <textarea id="wa-reply" ref={input} value={draft.text} onChange={(e) => { edit(e.target.value); setSendError(''); }} maxLength={2000} rows={3} disabled={sending || !conversation.can_reply} placeholder="Write a clear, helpful reply…" />
      {draft.text.trim() && <div className="wa-preview" aria-label="Message preview"><span>PREVIEW</span><WhatsAppText text={draft.text} /></div>}
      {sendError && <p className="wa-alert" role="alert">{sendError}</p>}
      {!conversation.can_reply && <p className="wa-alert">No reply address is available. A new incoming message from this citizen is needed before your team can reply.</p>}
      <div className="wa-send-row"><p>Sending a reply pauses the assistant for this citizen. Resume it when your team is finished.</p><button className="adm-primary" disabled={sending || changingMode || !conversation.can_reply || !draft.text.trim()}>{sending ? 'Sending…' : checking ? 'Check send status' : 'Send reply'}</button></div>
      <small className="wa-disclaimer">Accepted by WhatsApp does not confirm delivery or reading. Sensitive numbers are removed from stored history.</small>
    </form>
  </section>;
}

export default function WhatsAppHistory() {
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(1);
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [selected, setSelected] = useState(null);
  const [refresh, setRefresh] = useState(0);
  const [drafts, setDrafts] = useState({});
  useEffect(() => {
    let active = true, fetching = false;
    const load = async () => {
      if (fetching) return;
      fetching = true;
      try {
        const result = await api(`/whatsapp/conversations?${new URLSearchParams({ search, limit: SIZE, offset: (page - 1) * SIZE })}`);
        if (!active) return;
        if (page > Math.max(1, Math.ceil(result.total / SIZE))) setPage(Math.max(1, Math.ceil(result.total / SIZE)));
        else setData(result);
        setError('');
      } catch (e) { if (active) setError(e.message); }
      finally { fetching = false; }
    };
    load(); const timer = setInterval(load, 10000);
    return () => { active = false; clearInterval(timer); };
  }, [search, page, refresh]);
  const changed = () => setRefresh((x) => x + 1);
  return <section className="wa-inbox-section" aria-labelledby="wa-inbox-title">
    <div className="wa-inbox-heading"><div><span className="wa-eyebrow">CITIZEN SUPPORT</span><h2 id="wa-inbox-title">WhatsApp inbox</h2><p>Read citizen messages and reply as a team.</p></div><button type="button" onClick={changed}>Refresh inbox</button></div>
    <div className={`wa-inbox ${selected ? 'wa-has-thread' : ''}`}>
      <aside className="wa-sidebar" aria-label="Citizen conversations">
        <div className="wa-search"><label htmlFor="wa-search">Find a citizen</label><input id="wa-search" type="search" value={search} onChange={(e) => { setSearch(e.target.value); setPage(1); }} placeholder="Name or last 4 phone digits" /><span>{data ? `${data.total} conversation${data.total === 1 ? '' : 's'}` : 'Loading conversations…'}</span></div>
        {error && <p className="wa-alert" role="alert">Inbox could not be loaded: {error} <button type="button" onClick={changed}>Try inbox again</button></p>}
        <div className="wa-conversations">
          {data && !data.items.length && <Empty title={search ? 'No citizens match your search' : 'No conversations yet'}>{search ? 'Try another name or number.' : 'Incoming messages will appear here.'}</Empty>}
          {data?.items.map((c) => <button type="button" key={c.id} className={`wa-contact ${selected?.id === c.id ? 'is-active' : ''}`} aria-pressed={selected?.id === c.id} onClick={() => setSelected(c)}>
            <span className="wa-avatar" aria-hidden="true">{nameOf(c).slice(0, 1)}</span><span className="wa-contact-copy"><b>{nameOf(c)}</b><small>{c.phone} · {c.mode === 'team' ? 'Team' : 'Assistant'}</small><span>{c.last_message?.body || 'No message text'}</span></span><span className={`wa-dot ${c.last_message?.status === 'failed' ? 'is-failed' : ''}`} aria-label={c.last_message?.status === 'failed' ? 'Last message failed' : undefined} />
          </button>)}
        </div>
        {data && <Pager page={page} size={SIZE} total={data.total} onPage={setPage} />}
      </aside>
      {selected ? <Thread key={selected.id} selected={selected} draft={drafts[selected.id] || EMPTY_DRAFT} updateDraft={(update) => setDrafts((old) => ({ ...old, [selected.id]: update(old[selected.id] || EMPTY_DRAFT) }))} onBack={() => setSelected(null)} onChanged={changed} />
        : <div className="wa-welcome"><div aria-hidden="true">↗</div><h3>Every conversation matters</h3><p>Select a citizen to read their messages, use a quick reply, or let your team take over.</p><span>Private workspace · Phone numbers are masked</span></div>}
    </div>
  </section>;
}
