import { apiDelete } from "../../shared/api/client.js";
import { openTab } from "../../shared/utils/openTab.js";
import {
  PlugIcon,
  UnplugIcon,
} from "../../shared/components/Icons.jsx";

// The providers redirect back to localhost, so sign in on the machine running the app.
const BASE = "http://localhost:8000/api/connections";
const NAMES = { outlook: "Outlook", gmail: "Gmail" };

export default function MailCard({ providers, provider, onProvider, run }) {
  const { status } = providers[provider];
  const name = NAMES[provider];
  const also = Object.keys(NAMES).filter(
    (key) => key !== provider && providers[key].status === "connected",
  );

  return (
    <>
      <select value={provider} onChange={(e) => onProvider(e.target.value)}
        aria-label="Mail provider">
        {Object.entries(NAMES).map(([key, label]) => (
          <option key={key} value={key}>{label}</option>
        ))}
      </select>
      {status === "not_configured" && (
        <p className="muted">{name} sign-in is not set up yet. Ask the person running the app.</p>
      )}
      {status === "disconnected" && (
        <button className="primary" onClick={() => openTab(`${BASE}/${provider}/start`)}>
          <PlugIcon /> Connect {name}
        </button>
      )}
      {status === "connected" && (
        <button onClick={() => run(() => apiDelete(`/connections/${provider}`))}>
          <UnplugIcon /> Disconnect {name}
        </button>
      )}
      {also.map((key) => (
        <p key={key} className="muted">{NAMES[key]} is also connected.</p>
      ))}
    </>
  );
}
