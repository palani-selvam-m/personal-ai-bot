import { useState } from "react";
import { apiPost } from "../../shared/api/client.js";
import Robot from "../../shared/components/Robot.jsx";
import { desktop } from "../../shared/utils/desktop.js";
import SmallBar from "./SmallBar.jsx";
import "./desktop.css";

const text = (bytes) =>
  btoa(String.fromCharCode(...bytes)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=/g, "");

// Google refuses to sign people in inside other programs, so it happens in the browser. Only
// this window knows the secret, so what comes back is of no use to any other program.
async function signIn() {
  const secret = text(crypto.getRandomValues(new Uint8Array(32)));
  const hash = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(secret));
  const code = await desktop.signIn(text(new Uint8Array(hash)));
  await apiPost("/auth/desktop/claim", { code, secret });
  window.location.reload();
}

export default function DesktopSignIn() {
  const [waiting, setWaiting] = useState(false);
  const [error, setError] = useState("");

  function start() {
    setWaiting(true);
    setError("");
    signIn().catch((e) => {
      // Electron puts its own words before those of the program.
      const reason = e.message.replace(/^Error invoking remote method .*?: (Error: )?/, "");
      if (reason === "Started again.") return;
      setError(reason);
      setWaiting(false);
    });
  }

  return (
    <div className="app">
      <SmallBar name="Work Agent" />
      <main className="setup desktop-sign-in">
        <Robot says={["Hi! 👋", "Nice to meet you!"]} />
        <h1>Let’s get you signed in</h1>
        {waiting ? (
          <>
            <p role="status">Your browser is open. Sign in there if it asks, then press <b>Allow</b>.</p>
            <button className="link" onClick={start}>Open the browser again</button>
          </>
        ) : (
          <>
            <p>This happens once, in your browser. I then use your own chats, memory and connections.</p>
            <button className="primary large" onClick={start}>Continue in browser →</button>
          </>
        )}
        {error && <p className="notice error" role="alert">{error}</p>}
      </main>
    </div>
  );
}
