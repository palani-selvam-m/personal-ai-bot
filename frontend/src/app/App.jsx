import { useEffect, useState } from "react";
import Admin from "../features/admin/Admin.jsx";
import Setup from "../features/setup/Setup.jsx";
import { apiGet, apiPost, apiPut } from "../shared/api/client.js";
import Assistant from "./Assistant.jsx";
import "./app.css";

// Google sign-in errors come back in the address.
const SIGN_IN_ERROR = new URLSearchParams(window.location.search).get("error");

// A connection finished in its own tab. Close it, so the user is back where they started.
const CONNECTED = new URLSearchParams(window.location.search).has("connected");
if (CONNECTED) window.close();

export default function App() {
  const [me, setMe] = useState(null);
  const [done, setDone] = useState(false);
  const [error, setError] = useState(SIGN_IN_ERROR || "");

  useEffect(() => {
    apiGet("/auth/me")
      .then((user) => {
        setMe(user);
        // Onboarding off: straight to the chat, with no sign-in.
        setDone(!user.enabled || user.setup_done);
      })
      .catch((e) => setError(e.message));
  }, []);

  // Remembered on the server, so a returning user goes straight to the chat from any browser.
  function finishSetup() {
    setDone(true);
    apiPut("/auth/setup", {}).catch((e) => setError(e.message));
  }

  const ready = Boolean(me) && (!me.enabled || Boolean(me.email && done));

  async function signOut() {
    await apiPost("/auth/logout", {}).catch((e) => setError(e.message));
    // A full reload, so that nothing of this user stays on screen.
    window.location.assign("/");
  }

  // Only seen if the browser would not close the tab.
  if (CONNECTED) return <p className="muted banner">Connected. You can close this tab.</p>;

  return (
    <>
      {error && !(me && !ready) && <p className="notice error banner" role="alert">{error}</p>}
      {!me && !error && <p className="muted banner">Loading…</p>}
      {me && !ready && (
        <Setup email={me.email} error={error} onSignOut={signOut} onDone={finishSetup} />
      )}
      {ready && window.location.pathname === "/admin" && <Admin />}
      {ready && window.location.pathname !== "/admin" && (
        <Assistant me={me} onSetup={() => setDone(false)} onSignOut={signOut} />
      )}
    </>
  );
}
