import { useCallback, useEffect, useState } from "react";
import "@fontsource-variable/inter";
import "@fontsource-variable/jetbrains-mono";
import AllowPage from "../features/desktop/AllowPage.jsx";
import DesktopSignIn from "../features/desktop/DesktopSignIn.jsx";
import { readLink } from "../features/desktop/link.js";
import RobotWindow from "../features/desktop/RobotWindow.jsx";
import Setup from "../features/setup/Setup.jsx";
import { apiGet, apiPost, apiPut } from "../shared/api/client.js";
import ConfirmHost from "../shared/components/Confirm.jsx";
import { PageLoader } from "../shared/components/Loader.jsx";
import { APP_NAME } from "../shared/utils/appName.js";
import { desktop } from "../shared/utils/desktop.js";
import { useTheme } from "../shared/utils/useShell.js";
import Shell from "./Shell.jsx";
import "./tokens.css";
import "./base.css";
import "./shell.css";

// Errors from signing in come back in the address.
const SIGN_IN_ERROR = new URLSearchParams(window.location.search).get("error");

// A connection finished in its own tab. Close it, so the user is back where they started.
const CONNECTED = new URLSearchParams(window.location.search).has("connected");
if (CONNECTED) window.close();

// The floating assistant asks to be signed in.
const LINK = desktop ? null : readLink();

if (desktop) document.documentElement.classList.add("in-desktop");

export default function App() {
  return (
    <>
      {desktop && window.location.pathname === "/robot" ? <RobotWindow /> : <Main />}
      <ConfirmHost />
    </>
  );
}

function Main() {
  const [me, setMe] = useState(null);
  const [done, setDone] = useState(false);
  const [error, setError] = useState(SIGN_IN_ERROR || "");
  const [theme, setTheme] = useTheme();

  useEffect(() => {
    apiGet("/auth/me")
      .then((user) => {
        setMe(user);
        // Onboarding off: straight to the chat, with no sign-in.
        setDone(!user.enabled || user.setup_done);
      })
      .catch((e) => setError(e.message));
  }, []);

  // In the floating assistant the setup page is not needed: the browser had it.
  const ready = me && (!me.enabled || (me.step === "ready" && (done || desktop !== null)));
  useEffect(() => {
    if (me) desktop?.report({ signedIn: ready, agent: APP_NAME, theme });
  }, [me, ready, theme]);

  // The user's own place on the team chart may have changed. If not known, the old one stays.
  const refreshMe = useCallback(() => apiGet("/auth/me").then(setMe).catch(() => {}), []);

  // Remembered on the server, so a returning user goes straight to the chat from any browser.
  function finishSetup() {
    setDone(true);
    apiPut("/auth/setup", {}).catch((e) => setError(e.message));
  }

  async function signOut() {
    await apiPost("/auth/logout", {}).catch((e) => setError(e.message));
    // A full reload, so that nothing of this user stays on screen.
    window.location.assign("/");
  }

  // Only seen if the browser would not close the tab.
  if (CONNECTED) return <p className="muted banner">Connected. You can close this tab.</p>;
  if (!me) {
    return error ? (
      <p className="notice error banner" role="alert">{error}</p>
    ) : (
      <PageLoader label="Getting things ready" />
    );
  }
  const look = { theme, onTheme: setTheme };
  if (LINK && me.enabled && me.step === "ready")
    return <AllowPage me={me} link={LINK} look={look} onSignOut={signOut} />;
  if (desktop && !ready) return <DesktopSignIn />;
  if (!ready)
    return <Setup me={me} error={error} look={look} onSignOut={signOut} onDone={finishSetup} />;
  return (
    <Shell me={me} look={look} error={error} onCloseError={() => setError("")}
      onSignOut={signOut} onChart={refreshMe} />
  );
}
