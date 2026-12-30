import "./past.css";

// What is over: closed until it is wanted.
export default function Past({ title, count, children }) {
  return (
    <details className="card past">
      <summary>
        <h2>{title}</h2> <span className="badge">{count}</span>
      </summary>
      {count ? children : <p className="muted">Nothing yet.</p>}
    </details>
  );
}
