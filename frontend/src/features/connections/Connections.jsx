import { useCallback, useEffect, useState } from "react";
import { apiGet } from "../../shared/api/client.js";
import ErpCard from "./ErpCard.jsx";
import GmailCard from "./GmailCard.jsx";
import MailCard from "./MailCard.jsx";
import TeamsCard from "./TeamsCard.jsx";
import { signInStarted } from "../../shared/utils/openTab.js";

const SOURCES = {
  gmail: { name: "Gmail", about: "Client mail and threads", icon: "M", Card: GmailCard },
  mail: { name: "Mail", about: "Outlook or Gmail", icon: "M", Card: MailCard },
  erp: { name: "ERP", about: "Projects and tasks", icon: "E", Card: ErpCard },
  teams: { name: "Teams", about: "Chats and follow-ups", icon: "T", Card: TeamsCard },
};

const LABELS = {
  connected: "Connected",
  disconnected: "Not connected",
  not_configured: "Set up needed",
  error: "Error",
  unavailable: "In use",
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

export default function Connections({ email }) {
  const [provider, setProvider] = useState("");
  const [data, setData] = useState(null);
  const [error, setError] = useState("");

  const load = useCallback(
    () => apiGet("/connections").then(setData).catch((e) => setError(e.message)),
    [],
  );

  useEffect(() => {
    load();
    // Sign-ins finish in another tab, so check again when the user comes back to this one.
    const onReturn = () => signInStarted() && load();
    window.addEventListener("focus", onReturn);
    return () => window.removeEventListener("focus", onReturn);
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

  // Signed-in users get one Mail card for both providers. It starts on the connected one.
  function cards(items) {
    const outlook = items.find((i) => i.name === "outlook");
    if (!outlook) return items;
    const providers = { outlook, gmail: items.find((i) => i.name === "gmail") };
    const chosen =
      provider || (providers.gmail.status === "connected" && outlook.status !== "connected"
        ? "gmail"
        : "outlook");
    const rest = items.filter((i) => i.name !== "gmail" && i.name !== "outlook");
    return [{ ...providers[chosen], name: "mail", provider: chosen, providers }, ...rest];
  }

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
      {data && cards(data.items).map((item) => {
        const { name, about, icon, Card } = SOURCES[item.name];
        return (
          <div key={item.name} className="card">
            <div className="card-head">
              <span className={`icon ${item.name === "mail" ? "gmail" : item.name}`}>{icon}</span>
              <div className="card-title">
                <strong>{name}</strong>
                <small>{item.detail || about}</small>
              </div>
              <span className={`badge ${item.status}`}>{LABELS[item.status]}</span>
            </div>
            <ToolList tools={item.tools} />
            {data.editable && item.status !== "unavailable" && (
              <div className="card-body">
                <Card
                  email={email}
                  providers={item.providers}
                  provider={item.provider}
                  onProvider={setProvider}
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
