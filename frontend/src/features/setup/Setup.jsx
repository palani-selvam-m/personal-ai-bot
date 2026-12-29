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
const ERP_START = "http://localhost:8000/api/connections/erp/start";

const STEPS = ["Sign in", "Confirm with ERP", "Connect accounts"];

const PROVIDERS = [
  { id: "google", name: "Google", about: "Company account or Gmail", Logo: GoogleLogo },
  { id: "microsoft", name: "Microsoft", about: "Office account", Logo: MicrosoftLogo },
];

const BENEFITS = [
  { Icon: SearchIcon, text: "Ask once and search your ERP, mail and Teams together" },
  { Icon: RecordsIcon, text: "See which records each answer came from" },
  { Icon: ShieldIcon, text: "Nothing is sent or changed without your confirmation" },
];

export default function Setup({ me, error, onSignOut, onDone }) {
  const [address, setAddress] = useState("");
  const [provider, setProvider] = useState("google");
  const [theme, toggleTheme] = useTheme();

  function signIn(event) {
    event.preventDefault();
    window.location.assign(`${LOGIN_START}/${provider}/start?email=${encodeURIComponent(address.trim())}`);
  }

  const { email } = me;
  const current = { sign_in: 1, confirm: 2, ready: 3 }[me.step];
  // Microsoft is only offered once the app has been registered there.
  const providers = PROVIDERS.filter((p) => p.id !== "microsoft" || me.microsoft);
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
            {STEPS.map((label, i) => (
              <li key={label} className={i + 1 === current ? "current" : i + 1 < current ? "done" : ""}
                aria-current={i + 1 === current ? "step" : undefined}>
                <span>{i + 1 < current ? <CheckIcon /> : i + 1}</span>
                {label}
              </li>
            ))}
          </ol>

          {error && <p className="notice error" role="alert">{error}</p>}

          {current > 1 && (
            <div className="account">
              <span className="avatar you">
                <UserIcon />
              </span>
              <span>
                <small>{me.employee_id ? `Employee ${me.employee_id}` : "Signed in as"}</small>
                <strong>{me.name || email}</strong>
              </span>
              <button onClick={onSignOut}>
                <LogOutIcon /> Sign out
              </button>
            </div>
          )}

          {current === 2 && (
            <>
              <div>
                <h2>Confirm who you are</h2>
                <p className="muted">
                  Sign in to the ERP with your own employee account. It confirms that you work here,
                  and everything your assistant learns is kept under your employee ID alone.
                </p>
              </div>
              <button className="primary large" onClick={() => window.location.assign(ERP_START)}>
                <ErpLogo /> Confirm with ERP
              </button>
              <p className="muted">
                If the ERP shows its home page instead of coming back, open this page again and
                click once more. Without an ERP account the assistant cannot be used.
              </p>
            </>
          )}

          {current === 3 && (
            <>
              <div>
                <h2>Connect your accounts</h2>
                <p className="muted">Connect what you want searched. You can change this later.</p>
              </div>
              <Connections me={me} />
              <div className="setup-actions">
                <button className="primary large" onClick={onDone}>Continue to chat</button>
              </div>
            </>
          )}

          {current === 1 && (
            <>
              <div>
                <h2>Sign in to get started</h2>
                <p className="muted">This confirms who you are. It does not give access to your mail.</p>
              </div>
              <form className="sign-in" onSubmit={signIn}>
                <div className="providers" role="radiogroup" aria-label="Account type">
                  {providers.map(({ id, name, about, Logo }) => (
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
                <span>Next, the ERP confirms you, then you connect</span>
                <ul>
                  <li><OutlookLogo /> <GmailLogo /> Mail</li>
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
