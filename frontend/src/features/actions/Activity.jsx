import { useEffect, useState } from "react";
import { apiGet } from "../../shared/api/client.js";
import ActionCard, { ActionLine } from "./ActionCard.jsx";
import {
  TasksIcon,
} from "../../shared/components/Icons.jsx";
import SectionToggle from "../../shared/components/SectionToggle.jsx";

// Everything the assistant suggested changing: what still waits, and what became of the rest.
export default function Activity({ version, onChange }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    apiGet("/actions")
      .then((d) => {
        setData(d);
        setError("");
      })
      .catch((e) => setError(e.message));
  }, [version]);

  // One card can confirm 20 at most.
  const waiting = data?.items.filter((a) => a.status === "waiting").slice(0, 20) ?? [];
  const decided = data?.items.filter((a) => a.status !== "waiting") ?? [];
  if (!error && !waiting.length && !decided.length) return null;
  return (
    <section className="panel" aria-label="Activity">
      <div className="section-title">
        <SectionToggle name="activity">
          <TasksIcon /> Activity
        </SectionToggle>
      </div>
      {error && <p className="notice error">{error}</p>}
      {waiting.length > 0 && (
        <details>
          <summary>{waiting.length} waiting for your approval</summary>
          <ActionCard ids={waiting.map((a) => a.id)} version={version} onChange={onChange} />
        </details>
      )}
      {decided.length > 0 && (
        <details>
          <summary>Log of what was decided</summary>
          <ul className="list">
            {decided.map((a) => (
              <li key={a.id} className="action">
                <ActionLine action={a}>
                  {a.result && <span className={`result ${a.status}`}>{a.result}</span>}
                  <span className="muted">
                    {new Date(a.decided_at ?? a.created_at).toLocaleString()}
                  </span>
                </ActionLine>
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}
