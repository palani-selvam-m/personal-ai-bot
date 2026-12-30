import { apiDelete } from "../../shared/api/client.js";
import { openTab } from "../../shared/utils/openTab.js";
import Button from "../../shared/components/Button.jsx";
import { PlugIcon } from "../../shared/components/Icons.jsx";

const BASE = "/api/connections";

// Gmail or Outlook of a signed-in user. Each has a card, and both can be connected.
export default function MailCard({ source, name, status, run }) {
  return (
    <div className="source-line">
      <p className="muted">
        {status === "not_configured"
          ? `${name} sign-in is not set up yet. Ask the person running the app.`
          : "Searches and reads mail. Sending is not possible."}
      </p>
      {(status === "disconnected" || status === "broken") && (
        <Button className="primary" onClick={() => openTab(`${BASE}/${source}/start`)}>
          <PlugIcon /> {status === "broken" ? "Reconnect" : "Connect"} {name}
        </Button>
      )}
      {status === "connected" && (
        <Button className="link danger" onClick={() => run(() => apiDelete(`/connections/${source}`))}>
          Disconnect
        </Button>
      )}
    </div>
  );
}
