import { useState } from "react";
import { apiPost } from "../../shared/api/client.js";
import Button from "../../shared/components/Button.jsx";
import { APP_NAME } from "../../shared/utils/appName.js";
import Loader from "../../shared/components/Loader.jsx";
import Robot from "../../shared/components/Robot.jsx";
import { desktop } from "../../shared/utils/desktop.js";
import { pause, useOnce } from "../../shared/utils/useOnce.js";
import SmallBar from "./SmallBar.jsx";
import "./desktop.css";

const text = (bytes) =>
  btoa(String.fromCharCode(...bytes)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=/g, "");

// Signing in to the ERP happens in the browser, so no password is typed into this program. Only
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

  // Every start opens a browser tab, so not again right away.
  const [start, starting] = useOnce(() => {
    setWaiting(true);
    setError("");
    signIn().catch((e) => {
      // Electron puts its own words before those of the program.
      const reason = e.message.replace(/^Error invoking remote method .*?: (Error: )?/, "");
      if (reason === "Started again.") return;
      setError(reason);
      setWaiting(false);
    });
    return pause(4000);
  });

  return (
    <div className="app">
      <SmallBar name={APP_NAME} />
      <main className="setup desktop-sign-in">
        <Robot says={["Hi! 👋", "Nice to meet you!"]} />
        <h1>Let’s get you signed in</h1>
        {waiting ? (
          <>
            <p role="status">Your browser is open. Sign in there if it asks, then press <b>Allow</b>.</p>
            <Loader label="Waiting for your browser" />
            <Button className="link" busy={starting} onClick={start}>Open the browser again</Button>
          </>
        ) : (
          <>
            <p>This happens once, in your browser. I then use your own chats, memory and connections.</p>
            <Button className="primary large" busy={starting} onClick={start}>Continue in browser →</Button>
          </>
        )}
        {error && <p className="notice error" role="alert">{error}</p>}
      </main>
    </div>
  );
}
