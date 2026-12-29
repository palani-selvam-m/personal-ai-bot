import { useState } from "react";
import { apiPost } from "../../shared/api/client.js";
import Initials from "../../shared/components/Initials.jsx";
import { when } from "../jobs/JobCard.jsx";
import { NAMES } from "./names.js";

// One question from a colleague. The draft can be changed, and nobody gets it before Send.
export default function Question({ item, run }) {
  const [edited, setEdited] = useState(null); // null: the draft as it was written
  const [busy, setBusy] = useState(false);
  const text = edited ?? item.draft;
  const drafting = item.status === "drafting";
  const first = item.from.split(" ")[0];

  async function decide(send) {
    setBusy(true);
    await run(
      () => apiPost(`/requests/${item.id}`, { send, text: send ? text : "" }),
      send ? `Your reply was sent to ${item.from}.` : `You declined the question from ${item.from}.`,
    );
    setBusy(false);
  }

  return (
    <section className="card question" aria-label={`Question from ${item.from}`}>
      <header>
        <Initials name={item.from} look="soft" />
        <div>
          <p>
            <strong>{item.from}</strong>
            <span className="badge">
              {[item.from_role, "Colleague Question"].filter(Boolean).join(" • ")}
            </span>
          </p>
          <small className="muted">Asked via their assistant • Expires {when(item.expires_at)}</small>
        </div>
        <span className="badge attention">{drafting ? "Draft is being written" : "Needs your reply"}</span>
      </header>
      <blockquote>
        <p>“{item.question}”</p>
        <small className="muted">
          Your assistant looks in: {item.topics.map((t) => NAMES[t] || t).join(", ")}
        </small>
      </blockquote>
      {item.note && <p className="notice">{item.note}</p>}
      <label className="labelled">
        Draft reply (editable, only this text is shared)
        <textarea
          rows={3}
          value={text}
          disabled={busy}
          placeholder={drafting ? "Your assistant is writing a draft…" : "Write your answer"}
          onChange={(e) => setEdited(e.target.value)}
        />
      </label>
      <div className="end">
        <button className="large" disabled={busy} onClick={() => decide(false)}>Decline</button>
        <button className="primary large" disabled={busy || !text.trim()} onClick={() => decide(true)}>
          Send reply to {first}
        </button>
      </div>
    </section>
  );
}
