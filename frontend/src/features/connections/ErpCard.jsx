import { useState } from "react";
import { apiDelete, apiPost, apiPut } from "../../shared/api/client.js";
import { openTab } from "../../shared/utils/openTab.js";
import { useOnce } from "../../shared/utils/useOnce.js";
import Button from "../../shared/components/Button.jsx";
import { confirm } from "../../shared/components/Confirm.jsx";
import { GearIcon, PlugIcon, TrashIcon } from "../../shared/components/Icons.jsx";

export const ERP_START = "/api/connections/erp/start";

export default function ErpCard({ me, status, email, tools, open, signedIn, savedUrl, run }) {
  const [url, setUrl] = useState(savedUrl);
  const [token, setToken] = useState("");
  const saved = status !== "not_configured";
  const broken = saved && (!signedIn || status === "error");
  const allowed = tools.filter((t) => t.allowed).length;
  const locked = tools.filter((t) => !t.read_only).length;

  const [save, saving] = useOnce(() =>
    run(async () => {
      await apiPut("/connections/erp", { url, token });
      setToken("");
    }),
  );

  async function signOut() {
    const again = me.employee_id ? "It is also how you sign in here, so you will have to sign in again." : "";
    if (await confirm({ title: "Sign out of the ERP?", text: again, action: "Sign out" }))
      await run(() => apiPost("/connections/erp/signout", {}));
  }

  return (
    <>
      {email && !saved && <p className="muted">The ERP address is missing. It is set in .env.</p>}
      {saved && (
        <div className="source-line">
          <p className="muted">
            {tools.length > 0 && open
              ? `All ${tools.length} tools are open. In your own chat the assistant makes changes at once, without asking again.`
              : tools.length > 0
              ? `${allowed} look-ups allowed • ${locked} tools that change data are never given to the assistant`
              : "Sign in with your own employee account. If the ERP shows its home page instead of coming back, close that tab and click again."}
          </p>
          <div>
            {broken && (
              <Button className="primary" onClick={() => openTab(ERP_START)}>
                <PlugIcon /> {status === "error" ? "Reconnect to ERP" : "Connect to ERP"}
              </Button>
            )}
            {!broken && me.employee_id && (
              <Button className="link" onClick={() => openTab(ERP_START)}>Reconnect</Button>
            )}
            {signedIn && <Button className="link danger" onClick={signOut}>Sign out</Button>}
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
                <Button type="button" onClick={() => run(() => apiDelete("/connections/erp"))}>
                  <TrashIcon /> Remove server
                </Button>
              )}
              <Button className="primary" busy={saving}>Save</Button>
            </div>
          </form>
        </details>
      )}
    </>
  );
}
