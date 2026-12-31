import Button from "../../shared/components/Button.jsx";
import { leaveTo } from "../../shared/utils/useOnce.js";
import Connections from "../connections/Connections.jsx";
import { ERP_START } from "../connections/ErpCard.jsx";
import { useConnections } from "../connections/useConnections.js";
import BrandBar from "../../shared/components/BrandBar.jsx";
import { CheckIcon } from "../../shared/components/Icons.jsx";
import Initials from "../../shared/components/Initials.jsx";
import { RobotFace } from "../../shared/components/Robot.jsx";
import { APP_NAME } from "../../shared/utils/appName.js";
import "./setup.css";

const STEPS = ["Sign in", "Connect"];

function SignIn() {
  return (
    <>
      <div>
        <h2>Welcome</h2>
        <p className="muted">
          Sign in with your own ERP account. You enter your password on the ERP’s page, never here.
          This also connects the ERP to your assistant.
        </p>
      </div>
      <Button className="primary large" onClick={() => leaveTo(ERP_START)}>
        Sign in with ERP →
      </Button>
      <p className="muted">
        If the ERP shows its home page instead of coming back, open this page again and click once
        more. On a shared computer, also sign out of the ERP when you are done.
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
        <p className="muted">
          The ERP is connected already. Add the mail and chats you want searched. You can change
          this later.
        </p>
      </div>
      <Connections me={me} connections={connections} compact />
      <div className="setup-actions">
        <button className="primary large" onClick={onDone}>Continue to chat →</button>
      </div>
    </>
  );
}

export default function Setup({ me, error, look, onSignOut, onDone }) {
  const current = { sign_in: 1, ready: 2 }[me.step];
  const company = me.company || "company";
  return (
    <div className="app">
      <BrandBar name={APP_NAME} company={me.company} {...look} />
      <main className="setup">
        <div className="setup-card">
          <aside>
            <div className="setup-brand">
              <span className="mark"><RobotFace alive /></span>
              <div>
                <strong>{APP_NAME}</strong>
                <small>{me.company ? `${me.company} Work Assistant` : "Your work assistant"}</small>
              </div>
            </div>
            <h1>One question, one verified answer about your projects.</h1>
            <ol>
              <li><span>Search across your <b>{company} ERP, Mail and Teams</b> at once.</span></li>
              <li><span>See the exact records behind every answer.</span></li>
              <li><span>{me.tools_open ? "In your own chat it changes the ERP and Teams at once, when you ask for it." : "Zero silent changes: every action needs your own click."}</span></li>
            </ol>
            <p className="muted">Sign in with your ERP account</p>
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
                  <small>Employee {me.employee_id}</small>
                </span>
                <Button className="link danger" onClick={onSignOut}>Sign out</Button>
              </div>
            )}
            {current === 1 && <SignIn />}
            {current === 2 && <Connect me={me} onDone={onDone} />}
          </section>
        </div>
      </main>
    </div>
  );
}
