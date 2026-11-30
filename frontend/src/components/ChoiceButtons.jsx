export default function ChoiceButtons({ choices, onChoose, disabled }) {
  if (!choices?.length) return null;
  return (
    <div className="choices">
      {choices.map((c, i) => (
        <button
          key={`${c.value}-${i}`}
          type="button"
          className="choice"
          disabled={disabled}
          aria-label={c.label}
          onClick={() => onChoose(c.value)}
          lang="te"
        >
          {c.label}
        </button>
      ))}
    </div>
  );
}
