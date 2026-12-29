import { useCallback, useEffect, useState } from "react";
import { apiGet } from "../../shared/api/client.js";
import ErpCard from "./ErpCard.jsx";
import GmailCard from "./GmailCard.jsx";
import TeamsCard from "./TeamsCard.jsx";

const SOURCES = {
  gmail: { name: "Gmail", about: "Client mail and threads", icon: "M", Card: GmailCard },
  erp: { name: "ERP", about: "Projects and tasks", icon: "E", Card: ErpCard },
  teams: { name: "Teams", about: "Chats and follow-ups", icon: "T", Card: TeamsCard },
};

const LABELS = {
  connected: "Connected",
  disconnected: "Not connected",
  not_configured: "Set up needed",
  error: "Error",
};

function ToolList({ tools }) {
  if (!tools?.length) return null;
  const available = tools.filter((t) => t.allowed).length;
  return (
    <details className="tools">
      <summary>
        Tools ({available} of {tools.length} available)
      </summary>
      <ul>
        {tools.map((t) => (
          <li key={t.name} className={t.allowed ? "" : "blocked"} title={t.description}>
            <code>{t.name}</code>
            {!t.allowed && <small>blocked</small>}
          </li>
        ))}
      </ul>
    </details>
  );
}

export default function Connections() {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");

  const load = useCallback(
    () => apiGet("/connections").then(setData).catch((e) => setError(e.message)),
    [],
  );

  useEffect(() => {
    load();
  }, [load]);

  // Run a change, show its error if any, then refresh the statuses.
  const run = useCallback(
    async (action) => {
      setError("");
      try {
        await action();
      } catch (e) {
        setError(e.message);
      }
      await load();
    },
    [load],
  );

  return (
    <nav className="connections" aria-label="Connections">
      <div className="section-title">
        <h2>Connections</h2>
        <button className="link" onClick={() => run(async () => {})}>
          Refresh
        </button>
      </div>
      {error && <p className="notice error">{error}</p>}
      {!data && !error && <p className="muted">Checking…</p>}
      {data && !data.editable && (
        <p className="notice">Change connections on the computer running the app.</p>
      )}
      {data?.items.map((item) => {
        const { name, about, icon, Card } = SOURCES[item.name];
        return (
          <div key={item.name} className="card">
            <div className="card-head">
              <span className={`icon ${item.name}`}>{icon}</span>
              <div className="card-title">
                <strong>{name}</strong>
                <small>{item.detail || about}</small>
              </div>
              <span className={`badge ${item.status}`}>{LABELS[item.status]}</span>
            </div>
            <ToolList tools={item.tools} />
            {data.editable && (
              <div className="card-body">
                <Card
                  status={item.status}
                  signedIn={item.signed_in}
                  savedUrl={data.erp_url}
                  run={run}
                  reload={load}
                />
              </div>
            )}
          </div>
        );
      })}
    </nav>
  );
}
