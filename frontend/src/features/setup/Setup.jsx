import { useState } from "react";
import Connections from "../connections/Connections.jsx";
import {
  BotIcon,
  CheckIcon,
  ErpLogo,
  GmailLogo,
  GoogleLogo,
  LogOutIcon,
  MicrosoftLogo,
  MoonIcon,
  OutlookLogo,
  RecordsIcon,
  SearchIcon,
  ShieldIcon,
  SunIcon,
  TeamsLogo,
  UserIcon,
} from "../../shared/components/Icons.jsx";
import { useTheme } from "../../shared/utils/useShell.js";

// The providers redirect back to localhost, so sign in on the machine running the app.
const LOGIN_START = "http://localhost:8000/api/auth";

const PROVIDERS = [
  { id: "microsoft", name: "Microsoft", about: "Office account", Logo: MicrosoftLogo },
  { id: "google", name: "Google", about: "Gmail or Workspace", Logo: GoogleLogo },
];

const BENEFITS = [
  { Icon: SearchIcon, text: "Ask once and search your ERP, mail and Teams together" },
  { Icon: RecordsIcon, text: "See which records each answer came from" },
  { Icon: ShieldIcon, text: "Nothing is sent or changed without your confirmation" },
];

export default function Setup({ email, error, onSignOut, onDone }) {
  const [address, setAddress] = useState("");
  const [provider, setProvider] = useState("microsoft");
  const [theme, toggleTheme] = useTheme();

  function signIn(event) {
    event.preventDefault();
    window.location.assign(`${LOGIN_START}/${provider}/start?email=${encodeURIComponent(address.trim())}`);
  }

  const current = email ? 2 : 1;
  const chosen = PROVIDERS.find((p) => p.id === provider);

  return (
    <main className="setup">
      <button className="icon-button setup-theme" onClick={toggleTheme}
        aria-label={theme === "dark" ? "Use light theme" : "Use dark theme"}
        title={theme === "dark" ? "Use light theme" : "Use dark theme"}>
        {theme === "dark" ? <SunIcon /> : <MoonIcon />}
      </button>

      <div className="setup-card">
        <aside className={email ? "setup-aside from-top" : "setup-aside"}>
          <div className="brand">
            <span className="logo">
              <BotIcon />
            </span>
            <div>
              <h1>TL Agent</h1>
              <p>Your work assistant</p>
            </div>
          </div>
          <p className="setup-pitch">One question, one clear answer about your projects.</p>
          <ul className="benefits">
            {BENEFITS.map(({ Icon, text }) => (
              <li key={text}>
                <span>
                  <Icon />
                </span>
                {text}
              </li>
            ))}
          </ul>
        </aside>

        <div className="setup-main">
          <ol className="stepper" aria-label="Setup progress">
            {["Sign in", "Connect accounts"].map((label, i) => (
              <li key={label} className={i + 1 === current ? "current" : i + 1 < current ? "done" : ""}
                aria-current={i + 1 === current ? "step" : undefined}>
                <span>{i + 1 < current ? <CheckIcon /> : i + 1}</span>
                {label}
              </li>
            ))}
          </ol>

          {error && <p className="notice error" role="alert">{error}</p>}

          {email ? (
            <>
              <div className="account">
                <span className="avatar you">
                  <UserIcon />
                </span>
                <span>
                  <small>Signed in as</small>
                  <strong>{email}</strong>
                </span>
                <button onClick={onSignOut}>
                  <LogOutIcon /> Sign out
                </button>
              </div>
              <div>
                <h2>Connect your accounts</h2>
                <p className="muted">Connect what you want searched. You can change this later.</p>
              </div>
              <Connections email={email} />
              <div className="setup-actions">
                <button className="primary large" onClick={onDone}>Continue to chat</button>
              </div>
            </>
          ) : (
            <>
              <div>
                <h2>Sign in to get started</h2>
                <p className="muted">This confirms who you are. It does not give access to your mail.</p>
              </div>
              <form className="sign-in" onSubmit={signIn}>
                <div className="providers" role="radiogroup" aria-label="Account type">
                  {PROVIDERS.map(({ id, name, about, Logo }) => (
                    <label key={id} className={id === provider ? "chosen" : ""}>
                      <input type="radio" name="provider" value={id} checked={id === provider}
                        onChange={() => setProvider(id)} />
                      <Logo />
                      <span>
                        <strong>{name}</strong>
                        <small>{about}</small>
                      </span>
                    </label>
                  ))}
                </div>
                <label className="labelled">
                  Email address
                  <input type="email" value={address} onChange={(e) => setAddress(e.target.value)}
                    placeholder="you@company.com" autoComplete="email" required />
                </label>
                <button className="primary large">Continue with {chosen.name}</button>
              </form>
              <div className="next-up">
                <span>Next, you connect</span>
                <ul>
                  <li><OutlookLogo /> <GmailLogo /> Mail</li>
                  <li><ErpLogo /> ERP</li>
                  <li><TeamsLogo /> Teams</li>
                </ul>
              </div>
            </>
          )}
        </div>
      </div>
    </main>
  );
}
