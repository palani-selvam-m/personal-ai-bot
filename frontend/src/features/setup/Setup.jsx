import { useState } from "react";
import Connections from "../connections/Connections.jsx";

// The providers redirect back to localhost, so sign in on the machine running the app.
const LOGIN_START = "http://localhost:8000/api/auth";

const LOCKED = ["Mail (Outlook or Gmail)", "ERP", "Teams"];

export default function Setup({ email, onSignOut, onDone }) {
  const [address, setAddress] = useState("");
  const [provider, setProvider] = useState("microsoft");

  function signIn(event) {
    event.preventDefault();
    window.location.assign(`${LOGIN_START}/${provider}/start?email=${encodeURIComponent(address.trim())}`);
  }

  return (
    <main className="setup">
      <div className="setup-column">
        <div className="brand">
          <span className="logo">TL</span>
          <div>
            <h1>TL Agent</h1>
            <p>Set up your work assistant</p>
          </div>
        </div>

        <section className="step">
          <h2>Step 1: Sign in</h2>
          {email ? (
            <div className="card signed-in">
              <span>
                Signed in as <strong>{email}</strong>
              </span>
              <button onClick={onSignOut}>Sign out</button>
            </div>
          ) : (
            <>
              <p className="muted">This confirms who you are. It does not give access to your mail.</p>
              <form className="sign-in" onSubmit={signIn}>
                <select value={provider} onChange={(e) => setProvider(e.target.value)}
                  aria-label="Account type">
                  <option value="microsoft">Microsoft (office account)</option>
                  <option value="google">Google</option>
                </select>
                <input type="email" value={address} onChange={(e) => setAddress(e.target.value)}
                  placeholder="Your email" aria-label="Your email" required />
                <button className="primary">Continue</button>
              </form>
            </>
          )}
        </section>

        <section className="step">
          <h2>Step 2: Connect your accounts</h2>
          {email ? (
            <>
              <Connections email={email} />
              <button className="primary" onClick={onDone}>Continue to chat</button>
            </>
          ) : (
            LOCKED.map((name) => (
              <div key={name} className="card locked">
                <strong>{name}</strong>
                <span className="muted">Sign in first</span>
              </div>
            ))
          )}
        </section>
      </div>
    </main>
  );
}
