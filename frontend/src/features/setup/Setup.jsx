import { useState } from "react";
import Connections from "../connections/Connections.jsx";
import { ERP_START } from "../connections/ErpCard.jsx";
import { useConnections } from "../connections/useConnections.js";
import BrandBar from "../../shared/components/BrandBar.jsx";
import {
  CheckIcon,
  GoogleLogo,
  MicrosoftLogo,
} from "../../shared/components/Icons.jsx";
import Initials from "../../shared/components/Initials.jsx";
import { RobotFace } from "../../shared/components/Robot.jsx";
import { agentName } from "../../shared/utils/agentName.js";
import "./setup.css";

// The providers redirect back to localhost, so sign in on the machine running the app.
const LOGIN_START = "http://localhost:8000/api/auth";

const STEPS = ["Sign in", "Confirm ERP", "Connect"];

const PROVIDERS = [
  { id: "google", name: "Google", about: "Company account or Gmail", Logo: GoogleLogo },
  { id: "microsoft", name: "Microsoft", about: "Office account", Logo: MicrosoftLogo },
];

function SignIn({ me }) {
  const [address, setAddress] = useState("");
  const [provider, setProvider] = useState("google");
  // Microsoft is only offered once the app has been registered there.
  const providers = PROVIDERS.filter((p) => p.id !== "microsoft" || me.microsoft);
  const chosen = PROVIDERS.find((p) => p.id === provider);

  function signIn(event) {
    event.preventDefault();
    window.location.assign(`${LOGIN_START}/${provider}/start?email=${encodeURIComponent(address.trim())}`);
  }

  return (
    <>
      <div>
        <h2>Welcome back</h2>
        <p className="muted">
          Sign in with your company account or Gmail. This confirms who you are. It does not give
          access to your mail.
        </p>
      </div>
      <form onSubmit={signIn}>
        {providers.length > 1 && (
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
        )}
        <label className="labelled">
          <span><b>Email address</b> <b className="required">• Required</b></span>
          <input type="email" value={address} onChange={(e) => setAddress(e.target.value)}
            placeholder="you@company.com" autoComplete="email" required />
        </label>
        <button className="primary large">Continue with {chosen.name} →</button>
      </form>
    </>
  );
}

function Confirm() {
  return (
    <>
      <div>
        <h2>Confirm who you are</h2>
        <p className="muted">
          Sign in to the ERP with your own employee account. It confirms that you work here, and
          everything your assistant learns is kept under your employee ID alone.
        </p>
      </div>
      <button className="primary large" onClick={() => window.location.assign(ERP_START)}>
        Confirm with ERP →
      </button>
      <p className="muted">
        If the ERP shows its home page instead of coming back, open this page again and click once
        more. Without an ERP account the assistant cannot be used.
      </p>
    </>
  );
}

function Connect({ me, onDone }) {
  const connections = useConnections();
  return (
    <>
      <div>
        <h2>Connect your accounts</h2>
        <p className="muted">Connect what you want searched. You can change this later.</p>
      </div>
      <Connections me={me} connections={connections} compact />
      <div className="setup-actions">
        <button className="primary large" onClick={onDone}>Continue to chat →</button>
      </div>
    </>
  );
}

export default function Setup({ me, error, look, onSignOut, onDone }) {
  const current = { sign_in: 1, confirm: 2, ready: 3 }[me.step];
  const company = me.company || "company";
  return (
    <div className="app">
      <BrandBar name={agentName(me.role)} company={me.company} {...look} />
      <main className="setup">
        <div className="setup-card">
          <aside>
            <div className="setup-brand">
              <span className="mark"><RobotFace alive /></span>
              <div>
                <strong>{agentName(me.role)}</strong>
                <small>{me.company ? `${me.company} Work Assistant` : "Your work assistant"}</small>
              </div>
            </div>
            <h1>One question, one verified answer about your projects.</h1>
            <ol>
              <li><span>Search across your <b>{company} ERP, Mail and Teams</b> at once.</span></li>
              <li><span>See the exact records behind every answer.</span></li>
              <li><span>Zero silent changes: every action needs your own click.</span></li>
            </ol>
            <p className="muted">Google or Microsoft sign-in, confirmed by your employee ID</p>
          </aside>
          <section>
            <ol className="stepper" aria-label="Setup progress">
              {STEPS.map((label, i) => (
                <li key={label} aria-current={i + 1 === current ? "step" : undefined}
                  className={i + 1 < current ? "done" : ""}>
                  <span>{i + 1 < current ? <CheckIcon /> : `${i + 1}.`} {label}</span>
                </li>
              ))}
            </ol>
            {error && <p className="notice error" role="alert">{error}</p>}
            {current > 1 && (
              <div className="account">
                <Initials name={me.name || me.email} look="brand" />
                <span className="who">
                  <strong>{me.name || me.email}</strong>
                  <small>{me.employee_id ? `Employee ${me.employee_id}` : "Signed in"}</small>
                </span>
                <button className="link danger" onClick={onSignOut}>Sign out</button>
              </div>
            )}
            {current === 1 && <SignIn me={me} />}
            {current === 2 && <Confirm />}
            {current === 3 && <Connect me={me} onDone={onDone} />}
          </section>
        </div>
      </main>
    </div>
  );
}
