import { parseWhatsAppText } from '../whatsappTemplates.js';

function Inline({ tokens }) {
  return tokens.map((token, i) => token.type === 'bold' ? <strong key={i}>{token.text}</strong>
    : token.type === 'italic' ? <em key={i}>{token.text}</em> : token.text);
}

export default function WhatsAppText({ text = '' }) {
  const lines = parseWhatsAppText(text);
  const blocks = [];
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    if (line.type === 'line') {
      blocks.push(<div key={i}><Inline tokens={line.tokens} />{!line.tokens.length && <br />}</div>);
      continue;
    }
    const start = i;
    const items = [line];
    while (lines[i + 1]?.type === line.type) items.push(lines[++i]);
    const List = line.type === 'bullet' ? 'ul' : 'ol';
    blocks.push(<List key={start} start={line.type === 'number' ? line.number : undefined} style={{ margin: 0, paddingLeft: '1.4em' }}>
      {items.map((item, n) => <li key={n} value={item.type === 'number' ? item.number : undefined}><Inline tokens={item.tokens} /></li>)}
    </List>);
  }
  return <div className="whatsapp-text" style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>{blocks}</div>;
}
