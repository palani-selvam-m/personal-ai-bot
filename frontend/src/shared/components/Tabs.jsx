// Buttons that filter a page. `items`: [value, label] each.
export default function Tabs({ label, items, value, onChange }) {
  return (
    <div className="tabs" role="group" aria-label={label}>
      {items.map(([key, text]) => (
        <button key={key} aria-pressed={key === value} onClick={() => onChange(key)}>
          {text}
        </button>
      ))}
    </div>
  );
}
