import { useState } from "react";
import { apiDelete, apiPut } from "../../shared/api/client.js";
import { openTab } from "../../shared/utils/openTab.js";
import { useOnce } from "../../shared/utils/useOnce.js";
import Button from "../../shared/components/Button.jsx";
import { GearIcon, PlugIcon } from "../../shared/components/Icons.jsx";

const GMAIL_START = "/api/connections/gmail/start";

// Used while onboarding is off: one user, and the Google client can be entered here.
export default function GmailCard({ status, run }) {
  const [clientId, setClientId] = useState("");
  const [secret, setSecret] = useState("");

  const [save, saving] = useOnce(() =>
    run(async () => {
      await apiPut("/connections/gmail/config", { client_id: clientId, client_secret: secret });
      setClientId("");
      setSecret("");
    }),
  );

  return (
    <>
      <div className="source-line">
        <p className="muted">Searches and reads mail. Sending is not possible.</p>
        {(status === "disconnected" || status === "broken") && (
          <Button className="primary" onClick={() => openTab(GMAIL_START)}>
            <PlugIcon /> Sign in with Google
          </Button>
        )}
        {status === "connected" && (
          <Button className="link danger" onClick={() => run(() => apiDelete("/connections/gmail"))}>
            Disconnect
          </Button>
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
            <Button className="primary" busy={saving}>Save</Button>
          </div>
        </form>
      </details>
    </>
  );
}
