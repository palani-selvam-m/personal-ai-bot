import { useEffect, useState } from "react";
import { apiDelete, apiGet, apiPost } from "../../shared/api/client.js";
import {
  CheckIcon,
  CopyIcon,
  LogOutIcon,
  PlugIcon,
} from "../../shared/components/Icons.jsx";

export default function TeamsCard({ status, email, run, reload }) {
  const [login, setLogin] = useState(null);
  const [starting, setStarting] = useState(false);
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

  useEffect(() => {
    if (!pending) return undefined;
    const timer = setInterval(async () => {
      const next = await apiGet("/connections/teams/login").catch(() => null);
      if (!next) return;
      setLogin(next);
      if (next.state !== "pending") reload();
    }, 3000);
    return () => clearInterval(timer);
  }, [pending, reload]);

  async function connect() {
    setStarting(true);
    setCopied(false);
    await run(async () => setLogin(await apiPost("/connections/teams/login")));
    setStarting(false);
  }

  if (status === "not_configured") {
    return <p className="muted">The Teams MCP is not installed. See README, then restart.</p>;
  }

  if (status === "connected") {
    return (
      <div className="source-line">
        <p className="muted">Reads chats. A message is only sent after your “Confirm and send”.</p>
        <button
          className="link danger"
          onClick={() => run(() => apiDelete("/connections/teams")).then(() => setLogin(null))}
        >
          Disconnect
        </button>
      </div>
    );
  }

  return (
    <>
      {!pending && (
        <div className="source-line">
          <p className="muted">
            For personal Microsoft accounts only.{email && " One user per computer for now."}
          </p>
          <button className="primary" disabled={starting} onClick={connect}>
            <PlugIcon /> {starting ? "Getting a code…" : "Connect personal Teams"}
          </button>
        </div>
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
          <p className="muted" role="status">Waiting for you to approve…</p>
        </div>
      )}
      {login?.state === "failed" && <p className="notice error">{login.detail}</p>}
    </>
  );
}
