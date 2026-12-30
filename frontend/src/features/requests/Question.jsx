import { useState } from "react";
import { desktop } from "../../shared/utils/desktop.js";
import { apiPost } from "../../shared/api/client.js";
import Button from "../../shared/components/Button.jsx";
import { RetryIcon } from "../../shared/components/Icons.jsx";
import Initials from "../../shared/components/Initials.jsx";
import Loader from "../../shared/components/Loader.jsx";
import { useOnce } from "../../shared/utils/useOnce.js";
import { when } from "../jobs/JobCard.jsx";
import { NAMES } from "./names.js";

const LONGEST = 4000;

const partsOf = (wanted) => wanted.split("\n").map((p) => p.replace(/^- /, "").trim()).filter(Boolean);

// What the user and their assistant say about the question. The person asking never sees it.
function Talk({ item, first, drafting, busy, send }) {
  const [text, setText] = useState("");
  const lines = item.talk ?? [];
  const [submit, sending] = useOnce(async () => {
    if (await send(text)) setText("");
  });
  return (
    <div className="talk" role="group" aria-label="Work out the answer with your assistant">
      <div>
        <strong>Work out the answer with your assistant</strong>
        <small className="muted">Only you see this conversation. {first} gets nothing before you press Send.</small>
      </div>
      {lines.map((line, i) => (
        <p key={i} className={`said ${line.by}`}>
          <span className="sr-only">{line.by === "owner" ? "You: " : "Your assistant: "}</span>
          {line.text}
        </p>
      ))}
      {drafting && (
        <Loader label={lines.at(-1)?.by === "owner"
          ? "Your assistant is working on it"
          : "Your assistant is looking for the answer. This can take a few minutes"} />
      )}
      {!drafting && item.left > 0 && (
        <form onSubmit={submit}>
          <input value={text} maxLength={LONGEST} disabled={busy || sending}
            onChange={(e) => setText(e.target.value)}
            placeholder="Tell your assistant what you know, or where to look"
            aria-label="Message to your assistant" />
          <Button busy={sending} disabled={busy || !text.trim()}>Tell assistant</Button>
        </form>
      )}
      {!drafting && item.left === 0 && (
        <small className="muted">That was the last message for this question. Finish the answer below.</small>
      )}
    </div>
  );
}

// One question from a colleague. The answer can be changed, and nobody gets it before Send.
export default function Question({ item, run }) {
  const [edited, setEdited] = useState(null); // null: the draft as it was written
  const [busy, setBusy] = useState(""); // "send", "decline" or "draft" while that is being done
  const text = edited ?? item.draft;
  const drafting = item.status === "drafting";
  const first = item.from.split(" ")[0];
  const open = partsOf(item.wanted ?? "");
  const sources = item.topics.filter((t) => t !== "question");

  async function decide(send) {
    setBusy(send ? "send" : "decline");
    await run(
      () => apiPost(`/requests/${item.id}`, { send, text: send ? text : "" })
        .then(() => send && desktop?.report({ mood: "sent" })),
      send ? `Your reply was sent to ${item.from}.` : `You declined the question from ${item.from}.`,
    );
    setBusy("");
  }

  // Nothing is sent: the assistant only looks once more.
  async function redraft() {
    if (text.trim() && !window.confirm("Replace the answer below with a new draft?")) return;
    setBusy("draft");
    setEdited(null);
    await run(() => apiPost(`/requests/${item.id}/draft`));
    setBusy("");
  }

  // The answer goes along as it stands here, so that what was typed into it is not lost.
  async function tell(message) {
    let taken = false;
    await run(async () => {
      await apiPost(`/requests/${item.id}/talk`, { text: message, draft: text });
      taken = true;
    });
    if (taken) setEdited(null);
    return taken;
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
        <span className="badge attention">{drafting ? "Your assistant is working" : "Needs your reply"}</span>
      </header>
      <blockquote>
        {open.length > 0 ? (
          <>
            <p>{first} still needs to know:</p>
            <ul>{open.map((part) => <li key={part}>{part}</li>)}</ul>
            <details>
              <summary>The whole question</summary>
              “{item.question}”
            </details>
          </>
        ) : (
          <p>“{item.question}”</p>
        )}
        {sources.length > 0 && (
          <small className="muted">
            Your assistant looks in: {sources.map((t) => NAMES[t] || t).join(", ")}
          </small>
        )}
      </blockquote>
      <Talk item={item} first={first} drafting={drafting} busy={busy !== ""} send={tell} />
      {item.note && <p className="notice">{item.note}</p>}
      <label className="labelled">
        Proposed answer to {first} (you can edit it, and only this text is shared)
        <textarea
          rows={text ? 7 : 3}
          value={text}
          disabled={busy !== ""}
          placeholder="Write the answer yourself, or work it out with your assistant above"
          onChange={(e) => setEdited(e.target.value)}
        />
      </label>
      <div className="end">
        {!drafting && (
          <Button className="large" disabled={busy} busy={busy === "draft"} onClick={redraft}>
            <RetryIcon /> {item.note ? "Try again" : "Look again"}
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
