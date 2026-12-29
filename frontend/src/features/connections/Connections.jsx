import { useCallback, useEffect, useState } from "react";
import { apiGet } from "../../shared/api/client.js";
import ErpCard from "./ErpCard.jsx";
import GmailCard from "./GmailCard.jsx";
import MailCard from "./MailCard.jsx";
import TeamsCard from "./TeamsCard.jsx";
import { signInStarted } from "../../shared/utils/openTab.js";
import {
  AlertIcon,
  CheckIcon,
  ErpLogo,
  GearIcon,
  GmailLogo,
  OutlookLogo,
  PlugIcon,
  RetryIcon,
  TeamsLogo,
  UserIcon,
  WrenchIcon,
} from "../../shared/components/Icons.jsx";
import SectionToggle from "../../shared/components/SectionToggle.jsx";

const SOURCES = {
  gmail: { name: "Gmail", about: "Client mail and threads", Logo: GmailLogo, Card: GmailCard },
  mail: { name: "Mail", about: "Outlook or Gmail", Logo: OutlookLogo, Card: MailCard },
  erp: { name: "ERP", about: "Projects and tasks", Logo: ErpLogo, Card: ErpCard },
  teams: { name: "Teams", about: "Chats and follow-ups", Logo: TeamsLogo, Card: TeamsCard },
};

const BADGES = {
  connected: { label: "Connected", Icon: CheckIcon },
  disconnected: { label: "Not connected", Icon: PlugIcon },
  not_configured: { label: "Set up needed", Icon: GearIcon },
  error: { label: "Error", Icon: AlertIcon },
  unavailable: { label: "In use", Icon: UserIcon },
};

function ToolList({ tools }) {
  if (!tools?.length) return null;
  const available = tools.filter((t) => t.allowed).length;
  return (
    <details className="tools">
      <summary>
        <WrenchIcon /> Tools ({available} of {tools.length} available)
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

export default function Connections({ email, onStatus }) {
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

  useEffect(() => {
    if (data) onStatus?.(data);
  }, [data, onStatus]);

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
        <SectionToggle name="connections">
          <PlugIcon /> Connections
        </SectionToggle>
        <button
          className="tool-btn"
          onClick={() => run(async () => {})}
          aria-label="Refresh"
          title="Refresh"
        >
          <RetryIcon />
        </button>
      </div>
      {error && <p className="notice error">{error}</p>}
      {!data && !error && <p className="muted">Checking…</p>}
      {data && !data.editable && (
        <p className="notice">Change connections on the computer running the app.</p>
      )}
      {data && cards(data.items).map((item) => {
        const { name, about, Card, ...source } = SOURCES[item.name];
        // The Mail card shows the logo of the provider picked on it.
        const Logo = item.provider === "gmail" ? GmailLogo : source.Logo;
        const badge = BADGES[item.status];
        return (
          <div key={item.name} className="card">
            <div className="card-head">
              <span className="source-logo">
                <Logo />
              </span>
              <div className="card-title">
                <strong>{name}</strong>
                <small>{item.detail || about}</small>
              </div>
              <span
                className={`badge state-badge ${item.status}`}
                title={badge.label}
                role="img"
                aria-label={badge.label}
              >
                <badge.Icon />
              </span>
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
