import { apiDelete } from "../../shared/api/client.js";
import { openTab } from "../../shared/utils/openTab.js";
import { PlugIcon } from "../../shared/components/Icons.jsx";

// The providers redirect back to localhost, so sign in on the machine running the app.
const BASE = "http://localhost:8000/api/connections";

// Gmail or Outlook of a signed-in user. Each has a card, and both can be connected.
export default function MailCard({ source, name, status, run }) {
  return (
    <div className="source-line">
      <p className="muted">
        {status === "not_configured"
          ? `${name} sign-in is not set up yet. Ask the person running the app.`
          : "Searches and reads mail. Sending is not possible."}
      </p>
      {status === "disconnected" && (
        <button className="primary" onClick={() => openTab(`${BASE}/${source}/start`)}>
          <PlugIcon /> Connect {name}
        </button>
      )}
      {status === "connected" && (
        <button className="link danger" onClick={() => run(() => apiDelete(`/connections/${source}`))}>
          Disconnect
        </button>
      )}
    </div>
  );
}
