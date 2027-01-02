import { useCallback, useEffect, useState } from "react";
import { apiDelete, apiGet, apiPost, apiPut } from "../../shared/api/client.js";
import { useLive } from "../../shared/api/live.js";
import Button from "../../shared/components/Button.jsx";
import { confirm } from "../../shared/components/Confirm.jsx";
import { CheckIcon, CopyIcon, GearIcon, LogOutIcon, TrashIcon } from "../../shared/components/Icons.jsx";
import Loader from "../../shared/components/Loader.jsx";
import { openTab } from "../../shared/utils/openTab.js";
import { useOnce } from "../../shared/utils/useOnce.js";
import { nameOf } from "./apps.js";

const BASE = "/api/connections";
export const ERP_START = `${BASE}/erp/start`;

// Without a sign-in to the app: one user, who enters the address of the ERP here.
function ErpServer({ saved, savedUrl, run }) {
  const [url, setUrl] = useState(savedUrl);
  const [token, setToken] = useState("");
  const [save, saving] = useOnce(() =>
    run(async () => {
      await apiPut("/connections/erp", { url, token });
      setToken("");
    }),
  );
  return (
    <details className="sign-in-settings" open={!saved}>
      <summary><GearIcon /> Server settings</summary>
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
  );
}

// The same for the Google client.
function GoogleClient({ saved, run }) {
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
    <details className="sign-in-settings" open={!saved}>
      <summary><GearIcon /> Google client settings</summary>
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
  );
}

function TeamsCode({ login }) {
  const [copied, setCopied] = useState(false);
  return (
    <div className="device-login">
      <p>1. Copy this code</p>
      <div>
        <code className="device-code">{login.code}</code>
        <button type="button" onClick={() => navigator.clipboard.writeText(login.code).then(() => setCopied(true))}>
          {copied ? <CheckIcon /> : <CopyIcon />} {copied ? "Copied" : "Copy"}
        </button>
      </div>
      <p>2. Enter it and sign in with your personal account</p>
      <a className="button primary" href={login.url} target="_blank" rel="noreferrer">
        <LogOutIcon /> Open Microsoft sign-in
      </a>
      <Loader label="Waiting for you to approve" />
    </div>
  );
}

// The sign-in to Teams goes on at Microsoft while this page waits for it.
function useTeamsLogin(wanted, run, reload) {
  const [login, setLogin] = useState(null);
  const pending = wanted && login?.state === "pending";

  // Pick up a sign-in already in progress, for example after a page reload.
  useEffect(() => {
    if (!wanted) return;
    apiGet("/connections/teams/login")
      .then((found) => {
        setLogin(found);
        if (found.state === "connected") reload(); // it finished while this page was closed
      })
      .catch(() => {});
  }, [wanted, reload]);

  const look = useCallback(async () => {
    if (!pending) return;
    const next = await apiGet("/connections/teams/login").catch(() => null);
    if (!next) return;
    setLogin(next);
    if (next.state !== "pending") reload();
  }, [pending, reload]);
  useEffect(() => {
    look(); // it may have moved on before this began to listen
  }, [look]);
  useLive("connections", look);

  const begin = () => run(async () => setLogin(await apiPost("/connections/teams/login")));
  return { login, pending, begin };
}

// How one app is connected and disconnected: `join` and `leave` for its buttons (null when there is nothing
// to do; `leave` asks first and returns whether it was done; `leaveText` names it), `waiting` during a sign-in, and `details` with
// what else the sign-in needs on the page.
export function useSignIn({ item, me, connections }) {
  const { data, load, run } = connections;
  const { name: app, status } = item;
  const name = nameOf(app, me);
  const teams = useTeamsLogin(app === "teams" && status === "disconnected", run, load);

  const end = async (title, text, action, how) => (await confirm({ title, text, action })) && run(how);
  const leaveText = app === "erp" ? "Sign out" : "Disconnect";
  const disconnect = () =>
    end(`Disconnect ${name}?`, "Autobot can’t use it until you connect it again. What you chose here is kept.",
      leaveText, () => apiDelete(`/connections/${app}`));

  if (app === "teams") {
    const open = ["disconnected", "error"].includes(status);
    return {
      join: open && !teams.pending ? teams.begin : null,
      leave: status === "connected" ? disconnect : null,
      leaveText,
      waiting: teams.pending,
      details: open && (
        <>
          {teams.pending
            ? <TeamsCode login={teams.login} />
            : <p className="muted">For personal Microsoft accounts only.{me.enabled && " One user per computer for now."}</p>}
          {teams.login?.state === "failed" && <p className="notice error">{teams.login.detail}</p>}
        </>
      ),
    };
  }

  if (app === "erp") {
    const saved = status !== "not_configured";
    const ended = saved && (!item.signed_in || status === "error");
    const again = me.employee_id ? "It is also how you sign in here, so you’ll have to sign in again." : "";
    return {
      join: ended ? () => openTab(ERP_START) : null,
      leave: saved && item.signed_in
        ? () => end(`Sign out of ${name}?`, again, leaveText, () => apiPost("/connections/erp/signout", {}))
        : null,
      leaveText,
      details: (
        <>
          {ended && (
            <p className="muted">
              Sign in with your own employee account. If the ERP shows its home page instead of coming back, close
              that tab and click again.
            </p>
          )}
          {/* With sign-in on, the server is the same for everyone and is not changed here. */}
          {!me.enabled && <ErpServer saved={saved} savedUrl={data.erp_url} run={run} />}
        </>
      ),
    };
  }

  return {
    join: ["disconnected", "broken"].includes(status) ? () => openTab(`${BASE}/${app}/start`) : null,
    leave: status === "connected" ? disconnect : null,
    leaveText,
    // With sign-in on, the Google client is set for everyone.
    details: app === "gmail" && !me.enabled && <GoogleClient saved={status !== "not_configured"} run={run} />,
  };
}
