import { apiDelete } from "../../shared/api/client.js";
import { openTab } from "../../shared/utils/openTab.js";
import Button from "../../shared/components/Button.jsx";
import { PlugIcon } from "../../shared/components/Icons.jsx";

const BASE = "/api/connections";

// Gmail or Outlook of a signed-in user. Each has a card, and both can be connected.
export default function MailCard({ source, name, status, run }) {
  if (status === "disconnected" || status === "broken") {
    return (
      <Button className="primary" aria-label={`Connect ${name}`} onClick={() => openTab(`${BASE}/${source}/start`)}>
        <PlugIcon /> Connect
      </Button>
    );
  }
  if (status !== "connected") return null;
  return (
    <Button className="link danger" aria-label={`Disconnect ${name}`}
      onClick={() => run(() => apiDelete(`/connections/${source}`))}>
      Disconnect
    </Button>
  );
}
