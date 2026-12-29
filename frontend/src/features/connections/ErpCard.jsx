import { useState } from "react";
import { apiDelete, apiPost, apiPut } from "../../shared/api/client.js";
import { openTab } from "../../shared/utils/openTab.js";
import { GearIcon, PlugIcon, TrashIcon } from "../../shared/components/Icons.jsx";

// The ERP redirects back to localhost, so sign in on the machine running the app.
export const ERP_START = "http://localhost:8000/api/connections/erp/start";

export default function ErpCard({ me, status, email, tools, signedIn, savedUrl, run }) {
  const [url, setUrl] = useState(savedUrl);
  const [token, setToken] = useState("");
  const saved = status !== "not_configured";
  const broken = saved && (!signedIn || status === "error");
  const allowed = tools.filter((t) => t.allowed).length;
  const locked = tools.filter((t) => !t.read_only).length;

  function save(event) {
    event.preventDefault();
    run(async () => {
      await apiPut("/connections/erp", { url, token });
      setToken("");
    });
  }

  function signOut() {
    const again = me.employee_id ? "\n\nThe ERP confirms who you are, so you have to confirm again." : "";
    if (window.confirm(`Sign out of the ERP?${again}`)) run(() => apiPost("/connections/erp/signout", {}));
  }

  return (
    <>
      {email && !saved && <p className="muted">The ERP address is missing. It is set in .env.</p>}
      {saved && (
        <div className="source-line">
          <p className="muted">
            {tools.length > 0
              ? `${allowed} look-ups allowed • ${locked} tools that change data are never given to the assistant`
              : "Sign in with your own employee account. If the ERP shows its home page instead of coming back, close that tab and click again."}
          </p>
          <div>
            {broken && (
              <button className="primary" onClick={() => openTab(ERP_START)}>
                <PlugIcon /> {status === "error" ? "Reconnect to ERP" : "Connect to ERP"}
              </button>
            )}
            {!broken && me.employee_id && (
              <button className="link" onClick={() => openTab(ERP_START)}>Re-confirm identity</button>
            )}
            {signedIn && <button className="link danger" onClick={signOut}>Sign out</button>}
          </div>
        </div>
      )}
      {/* With sign-in on, the server is the same for everyone and is not changed here. */}
      {!email && (
        <details open={!saved}>
          <summary>
            <GearIcon /> Server settings
          </summary>
          <form onSubmit={save}>
            <input type="url" value={url} onChange={(e) => setUrl(e.target.value)}
              placeholder="MCP URL" aria-label="MCP URL" required />
            <input type="password" value={token} onChange={(e) => setToken(e.target.value)}
              placeholder="Token (only if not using Connect)" aria-label="Token" autoComplete="off" />
            <div className="end">
              {saved && (
                <button type="button" onClick={() => run(() => apiDelete("/connections/erp"))}>
                  <TrashIcon /> Remove server
                </button>
              )}
              <button className="primary">Save</button>
            </div>
          </form>
        </details>
      )}
    </>
  );
}
