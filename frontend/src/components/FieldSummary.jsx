export default function FieldSummary({ fields, lang }) {
  const shown = (fields || []).filter((f) => f.value);
  if (!shown.length) return null;
  return (
    <ul className="fields" aria-label="వివరాలు / Details">
      {shown.map((f) => (
        <li key={f.key} className={f.confirmed ? 'confirmed' : ''}>
          <span className="f-label" lang={lang}>{f.label_te}</span>
          <span className="f-value" lang={lang}>{f.value}</span>
          {f.confirmed && <span className="tick" role="img" aria-label="నిర్ధారించబడింది / Confirmed">✓</span>}
        </li>
      ))}
    </ul>
  );
}
