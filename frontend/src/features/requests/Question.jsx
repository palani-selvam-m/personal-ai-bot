import { useState } from "react";
import { apiPost } from "../../shared/api/client.js";
import Button from "../../shared/components/Button.jsx";
import { RetryIcon } from "../../shared/components/Icons.jsx";
import Initials from "../../shared/components/Initials.jsx";
import Loader from "../../shared/components/Loader.jsx";
import { when } from "../jobs/JobCard.jsx";
import { NAMES } from "./names.js";

// One question from a colleague. The draft can be changed, and nobody gets it before Send.
export default function Question({ item, run }) {
  const [edited, setEdited] = useState(null); // null: the draft as it was written
  const [busy, setBusy] = useState(""); // "send", "decline" or "draft" while that is being done
  const text = edited ?? item.draft;
  const drafting = item.status === "drafting";
  const first = item.from.split(" ")[0];

  async function decide(send) {
    setBusy(send ? "send" : "decline");
    await run(
      () => apiPost(`/requests/${item.id}`, { send, text: send ? text : "" }),
      send ? `Your reply was sent to ${item.from}.` : `You declined the question from ${item.from}.`,
    );
    setBusy("");
  }

  // Nothing is sent: the assistant only writes its draft once more.
  async function redraft() {
    if (edited?.trim() && !window.confirm("Replace what you wrote with a new draft?")) return;
    setBusy("draft");
    setEdited(null);
    await run(() => apiPost(`/requests/${item.id}/draft`));
    setBusy("");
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
          <small className="muted">{item.through ? `Passed on by ${item.through}, who also sees your answer` : "Asked via their assistant"} • Expires {when(item.expires_at)}</small>
        </div>
        <span className="badge attention">{drafting ? "Draft is being written" : "Needs your reply"}</span>
      </header>
      <blockquote>
        <p>“{item.question}”</p>
        <small className="muted">
          Your assistant looks in: {item.topics.map((t) => NAMES[t] || t).join(", ")}
        </small>
      </blockquote>
      {drafting && <Loader label="Your assistant is writing a draft. This can take a few minutes" />}
      {item.note && <p className="notice">{item.note}</p>}
      <label className="labelled">
        Draft reply (editable, only this text is shared)
        <textarea
          rows={3}
          value={text}
          disabled={busy !== ""}
          placeholder={drafting ? "You can also write the answer yourself" : "Write your answer"}
          onChange={(e) => setEdited(e.target.value)}
        />
      </label>
      <div className="end">
        {!drafting && (
          <Button className="large" disabled={busy} busy={busy === "draft"} onClick={redraft}>
            <RetryIcon /> {item.draft ? "New draft" : "Try again"}
          </Button>
        )}
        <Button className="large" disabled={busy} busy={busy === "decline"} onClick={() => decide(false)}>
          Decline
        </Button>
        <Button className="primary large" busy={busy === "send"} disabled={busy || !text.trim()}
          onClick={() => decide(true)}>
          Send reply to {first}
        </Button>
      </div>
    </section>
  );
}
