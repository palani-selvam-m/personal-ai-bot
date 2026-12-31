import { useCallback, useEffect, useState } from "react";
import { apiDelete, apiGet, apiPost } from "../../shared/api/client.js";
import { useLive } from "../../shared/api/live.js";
import Button from "../../shared/components/Button.jsx";
import {
  CheckIcon,
  CopyIcon,
  LogOutIcon,
  PlugIcon,
} from "../../shared/components/Icons.jsx";
import Loader from "../../shared/components/Loader.jsx";

export default function TeamsCard({ status, email, run, reload }) {
  const [login, setLogin] = useState(null);
  const [copied, setCopied] = useState(false);
  const pending = login?.state === "pending" && status !== "connected";

  // Pick up a sign-in already in progress, for example after a page reload.
  useEffect(() => {
    if (status === "disconnected") {
      apiGet("/connections/teams/login")
        .then((found) => {
          setLogin(found);
          if (found.state === "connected") reload(); // it finished while this page was closed
        })
        .catch(() => {});
    }
  }, [status, reload]);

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

  async function connect() {
    setCopied(false);
    await run(async () => setLogin(await apiPost("/connections/teams/login")));
  }

  if (status === "not_configured") {
    return <p className="muted">The Teams MCP is not installed. See README, then restart.</p>;
  }

  if (status === "connected") {
    return (
      <Button className="link danger" aria-label="Disconnect Teams"
        onClick={() => run(() => apiDelete("/connections/teams")).then(() => setLogin(null))}>
        Disconnect
      </Button>
    );
  }

  return (
    <>
      {!pending && (
        <>
          <Button className="primary" aria-label="Connect Teams" onClick={connect}><PlugIcon /> Connect</Button>
          <p className="muted">For personal Microsoft accounts only.{email && " One user per computer for now."}</p>
        </>
      )}
      {pending && (
        <div className="device-login">
          <p className="muted">1. Copy this code</p>
          <div>
            <code className="device-code">{login.code}</code>
            <button
              onClick={() => navigator.clipboard.writeText(login.code).then(() => setCopied(true))}
            >
              {copied ? <CheckIcon /> : <CopyIcon />} {copied ? "Copied" : "Copy"}
            </button>
          </div>
          <p className="muted">2. Enter it and sign in with your personal account</p>
          <a className="button primary" href={login.url} target="_blank" rel="noreferrer">
            <LogOutIcon /> Open Microsoft sign-in
          </a>
          <Loader label="Waiting for you to approve" />
        </div>
      )}
      {login?.state === "failed" && <p className="notice error">{login.detail}</p>}
    </>
  );
}
