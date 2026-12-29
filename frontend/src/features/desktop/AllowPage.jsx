import { useState } from "react";
import { apiPost } from "../../shared/api/client.js";
import BrandBar from "../../shared/components/BrandBar.jsx";
import Button from "../../shared/components/Button.jsx";
import Initials from "../../shared/components/Initials.jsx";
import { RobotFace } from "../../shared/components/Robot.jsx";
import { agentName } from "../../shared/utils/agentName.js";
import { forgetLink } from "./link.js";
import "./desktop.css";

// In the browser: may the floating assistant on this computer use this account?
export default function AllowPage({ me, link, look, onSignOut }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  // The program waits at an address that only exists on this computer.
  function answer(query) {
    forgetLink();
    window.location.assign(`http://127.0.0.1:${link.port}/?${new URLSearchParams(query)}`);
  }

  async function allow() {
    setBusy(true);
    setError("");
    try {
      answer(await apiPost("/auth/desktop/allow", { challenge: link.challenge }));
    } catch (e) {
      setError(e.message);
      setBusy(false);
    }
  }

  return (
    <div className="app">
      <BrandBar name={agentName(me.role)} company={me.company} {...look} />
      <main className="setup allow">
        <div className="card">
          <span className="speaker"><RobotFace alive /></span>
          <h1>Allow the floating assistant?</h1>
          <p>It will use this account on this computer:</p>
          <div className="account">
            <Initials name={me.name || me.email} look="brand" />
            <span className="who">
              <strong>{me.name || me.email}</strong>
              <small>{me.email}</small>
            </span>
            {/* Signs this browser out; after the next sign-in this page is back. */}
            <Button className="link brand" onClick={onSignOut} disabled={busy}>Use another account</Button>
          </div>
          <p className="muted">
            Only allow this if you have just pressed “Continue in browser” in the assistant.
          </p>
          {error && <p className="notice error" role="alert">{error}</p>}
          <div className="end">
            <button onClick={() => answer({ refused: 1 })} disabled={busy}>Not now</button>
            <Button className="primary" onClick={allow} busy={busy}>Allow</Button>
          </div>
        </div>
      </main>
    </div>
  );
}
