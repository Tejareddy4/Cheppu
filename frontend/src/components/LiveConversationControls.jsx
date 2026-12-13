export default function LiveConversationControls({ live, disabled = false }) {
  return <div className="live-conversation" data-stage={live.stage}>
    <div className="live-conversation-buttons">
      <button type="button" className="btn live-toggle" aria-pressed={live.active} disabled={!live.active && disabled} onClick={live.active ? live.stop : live.start}>{live.active ? live.copy.stop : live.copy.start}</button>
      {live.active && live.stage !== 'listening' && <button type="button" className="btn ghost" onClick={live.start}>{live.copy.interrupt}</button>}
      {live.active && <span role="status">{live.copy[live.stage]}</span>}
    </div>
    <small>{live.copy.hint}</small>
  </div>;
}
