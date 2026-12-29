import { useState } from "react";
import { apiDelete, apiPut } from "../../shared/api/client.js";
import { openTab } from "../../shared/utils/openTab.js";
import { GearIcon, PlugIcon } from "../../shared/components/Icons.jsx";

// Google redirects back to localhost, so sign in on the machine running the app.
const GMAIL_START = "http://localhost:8000/api/connections/gmail/start";

// Used while onboarding is off: one user, and the Google client can be entered here.
export default function GmailCard({ status, run }) {
  const [clientId, setClientId] = useState("");
  const [secret, setSecret] = useState("");

  function save(event) {
    event.preventDefault();
    run(async () => {
      await apiPut("/connections/gmail/config", { client_id: clientId, client_secret: secret });
      setClientId("");
      setSecret("");
    });
  }

  return (
    <>
      <div className="source-line">
        <p className="muted">Searches and reads mail. Sending is not possible.</p>
        {status === "disconnected" && (
          <button className="primary" onClick={() => openTab(GMAIL_START)}>
            <PlugIcon /> Sign in with Google
          </button>
        )}
        {status === "connected" && (
          <button className="link danger" onClick={() => run(() => apiDelete("/connections/gmail"))}>
            Disconnect
          </button>
        )}
      </div>
      <details open={status === "not_configured"}>
        <summary>
          <GearIcon /> Google client settings
        </summary>
        <form onSubmit={save}>
          <input value={clientId} onChange={(e) => setClientId(e.target.value)}
            placeholder="Client ID" aria-label="Client ID" required />
          <input type="password" value={secret} onChange={(e) => setSecret(e.target.value)}
            placeholder="Client secret" aria-label="Client secret" autoComplete="off" required />
          <div className="end">
            <button className="primary">Save</button>
          </div>
        </form>
      </details>
    </>
  );
}
