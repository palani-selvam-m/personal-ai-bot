import { useState } from "react";
import { apiDelete, apiGet, apiPost, apiPut } from "../../shared/api/client.js";

// The ERP redirects back to localhost, so sign in on the machine running the app.
const ERP_START = "http://localhost:8000/api/connections/erp/start";

export default function ErpCard({ status, signedIn, savedUrl, run }) {
  const [url, setUrl] = useState(savedUrl);
  const [token, setToken] = useState("");
  const [tools, setTools] = useState(null);
  const saved = status !== "not_configured";

  // Nothing allowed yet: suggest the tools the ERP itself marks as read-only.
  const loadTools = () =>
    run(async () => {
      const list = await apiGet("/connections/erp/tools");
      const fresh = !list.some((t) => t.allowed);
      setTools(list.map((t) => ({ ...t, allowed: fresh ? t.read_only : t.allowed })));
    });

  function save(event) {
    event.preventDefault();
    run(async () => {
      await apiPut("/connections/erp", { url, token });
      setToken("");
      setTools(null);
    });
  }

  function toggle(name) {
    setTools(tools.map((t) => (t.name === name ? { ...t, allowed: !t.allowed } : t)));
  }

  function saveTools() {
    const allowed = tools.filter((t) => t.allowed).map((t) => t.name);
    run(async () => {
      await apiPut("/connections/erp/tools", { allowed });
      setTools(null);
    });
  }

  return (
    <>
      {saved && !signedIn && (
        <a className="button primary" href={ERP_START}>Connect to ERP</a>
      )}
      {(signedIn || status === "connected") && (
        <div className="row">
          <button onClick={loadTools}>Choose tools</button>
          {signedIn && (
            <button onClick={() => run(() => apiPost("/connections/erp/signout", {}))}>
              Sign out
            </button>
          )}
        </div>
      )}
      {tools && (
        <>
          <fieldset>
            <legend>What the assistant may look up</legend>
            {tools.map((t) => (
              <label key={t.name} title={t.description}>
                <input type="checkbox" checked={t.allowed} disabled={!t.read_only}
                  onChange={() => toggle(t.name)} />
                {t.name}
                <small>
                  {t.read_only ? "" : "Changes data, so never given to the assistant. "}
                  {t.description}
                </small>
              </label>
            ))}
          </fieldset>
          <button className="primary" onClick={saveTools}>Save tools</button>
        </>
      )}
      <details open={!saved}>
        <summary>Server settings</summary>
        <form onSubmit={save}>
          <input type="url" value={url} onChange={(e) => setUrl(e.target.value)}
            placeholder="MCP URL" required />
          <input type="password" value={token} onChange={(e) => setToken(e.target.value)}
            placeholder="Token (only if not using Connect)" autoComplete="off" />
          <button className="primary">Save</button>
          {saved && (
            <button type="button" onClick={() => run(() => apiDelete("/connections/erp"))}>
              Remove server
            </button>
          )}
        </form>
      </details>
    </>
  );
}
