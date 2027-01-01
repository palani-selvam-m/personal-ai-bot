import { useState } from "react";
import { desktop } from "../../shared/utils/desktop.js";
import { apiPost } from "../../shared/api/client.js";
import Button from "../../shared/components/Button.jsx";
import { confirm } from "../../shared/components/Confirm.jsx";
import GiveUp, { toSend } from "./GiveUp.jsx";

const MANY = 10; // more people than these need one more click, which the server checks too
const LONGEST = 2000;

function Person({ person, children }) {
  return (
    <li>
      <label>
        {children}
        <span className="action">
          <strong>{person.person}</strong>
          {person.about.map((line) => <span key={line} className="muted">{line}</span>)}
          {person.why_not && <span className="badge">{person.why_not[0].toUpperCase() + person.why_not.slice(1)}</span>}
        </span>
      </label>
    </li>
  );
}

// People to be told something. The user reads and changes everything here before it goes out.
export default function NoticeCard({ job, onChange, extra }) {
  const d = job.details;
  const [unticked, setUnticked] = useState(() => new Set());
  const [message, setMessage] = useState(d.message);
  const [giveUp, setGiveUp] = useState(null); // how long it waits, if the user chose that
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const chosen = d.people.filter((p) => !unticked.has(p.user_id));
  const through = [...new Set(chosen.flatMap((p) => p.through))].join(", ");
  const whom = chosen.length === 1 ? chosen[0].person : `${chosen.length} people`;

  function toggle(id) {
    const next = new Set(unticked);
    if (!next.delete(id)) next.add(id);
    setUnticked(next);
  }

  async function decide(what, path, data) {
    setBusy(what);
    setError("");
    try {
      await apiPost(`/jobs/${job.id}/${path}`, data);
      if (path === "confirm") desktop?.report({ mood: "sent" });
    } catch (e) {
      setError(e.message);
    } finally {
      await onChange();
      setBusy("");
    }
  }

  async function send(direct) {
    const title = `Send this to ${chosen.length} people?`;
    if (chosen.length > MANY && !(await confirm({ title, text: message, action: "Send" }))) return;
    const telling = { people: chosen.map((p) => p.user_id), message, sure: chosen.length > MANY };
    return decide(direct ? "direct" : "send", "confirm", { direct, telling, ...toSend(giveUp) });
  }

  const ready = !busy && chosen.length > 0 && message.trim() !== "" && toSend(giveUp) !== null;
  return (
    <section className="approval job notice-card" aria-label="Tell people">
      <header>
        <strong className="caps">Tell people</strong>
        <span className="badge attention">Nothing sent yet</span>
        {extra && <><span className="spacer" />{extra}</>}
      </header>
      <label className="labelled">
        Message (you can edit it)
        <textarea rows={3} value={message} maxLength={LONGEST} disabled={busy !== ""}
          onChange={(e) => setMessage(e.target.value)} />
      </label>
      <ul>
        {d.people.map((p) => (
          <Person key={p.user_id} person={p}>
            <input type="checkbox" checked={!unticked.has(p.user_id)} disabled={busy !== ""}
              onChange={() => toggle(p.user_id)} />
          </Person>
        ))}
        {d.others.map((p, i) => <Person key={i} person={p}><input type="checkbox" disabled /></Person>)}
      </ul>
      <GiveUp job={job} value={giveUp} onChange={setGiveUp} disabled={busy !== ""} />
      {error && <p className="notice error">{error}</p>}
      <footer>
        <span className="muted">
          Everyone sees the message and only their own records.
          {through && ` If it goes through ${through}, they can see it and the replies. If you send it directly, they only learn that you did.`}
        </span>
        <Button disabled={busy} busy={busy === "dismiss"} onClick={() => decide("dismiss", "dismiss", {})}>Dismiss</Button>
        {through && (
          <Button disabled={!ready} busy={busy === "direct"} onClick={() => send(true)}>Send directly</Button>
        )}
        <Button className="primary" disabled={!ready} busy={busy === "send"} onClick={() => send(false)}>
          {through ? `Send through ${through}` : `Send to ${whom}`}
        </Button>
      </footer>
    </section>
  );
}
