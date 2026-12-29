import { useState } from "react";
import { apiPost, apiPut } from "../../shared/api/client.js";
import { SendIcon } from "../../shared/components/Icons.jsx";
import { when } from "../jobs/JobCard.jsx";

const NAMES = {
  task_status: "Tasks and projects (ERP)",
  messages_summary: "Teams chats",
  mail_summary: "Mail",
  view_attendance: "View attendance requests",
  approve_attendance: "Approve attendance",
  request_attendance: "Request attendance",
  attendance_status: "Attendance status",
  question: "A question",
};
const CHOICES = { off: "Never", ask: "Ask me each time", allow: "Always" };
const OUTCOMES = {
  allowed: "answered automatically",
  needs_owner: "needs your answer",
  answered: "you sent an answer",
  rejected: "you declined",
  denied: "refused",
  not_connected: "nothing connected to look in",
  failed: "could not be answered",
};

// One question. The draft can be changed, and nobody gets it before Send.
function Question({ item, run }) {
  const [edited, setEdited] = useState(null); // null: the draft as it was written
  const [busy, setBusy] = useState(false);
  const text = edited ?? item.draft;
  const drafting = item.status === "drafting";

  async function decide(send) {
    setBusy(true);
    await run(() => apiPost(`/requests/${item.id}`, { send, text: send ? text : "" }));
    setBusy(false);
  }

  return (
    <section className="approval" aria-label={`Question from ${item.from}`}>
      <header>
        <strong>{item.from} asks</strong>
        <span className="muted">Until {when(item.expires_at)}</span>
      </header>
      <div className="request-body">
        <q>{item.question}</q>
        <p className="muted">
          Your assistant looks in: {item.topics.map((t) => NAMES[t] || t).join(", ")}
        </p>
        <label htmlFor={`answer-${item.id}`}>Your answer</label>
        <textarea
          id={`answer-${item.id}`}
          rows={5}
          value={text}
          disabled={busy}
          placeholder={drafting ? "Your assistant is writing a draft…" : "Write your answer"}
          onChange={(e) => setEdited(e.target.value)}
        />
        {item.note && <p className="notice">{item.note}</p>}
      </div>
      <footer>
        <span className="muted">{item.from} gets only the text above, once you press Send.</span>
        <button disabled={busy} onClick={() => decide(false)}>
          Decline
        </button>
        <button className="primary" disabled={busy || !text.trim()} onClick={() => decide(true)}>
          <SendIcon /> Send
        </button>
      </footer>
    </section>
  );
}

export default function Requests({ requests }) {
  const { data, error: loadError, refresh } = requests;
  const [failed, setFailed] = useState("");
  const error = failed || loadError;

  async function run(action) {
    setFailed("");
    try {
      await action();
    } catch (e) {
      setFailed(e.message);
    }
    await refresh();
  }

  return (
    <main className="requests">
      <div>
        {error && <p className="notice error" role="alert">{error}</p>}
        {!data && !error && <p className="muted">Loading…</p>}
        {data && !data.configured && (
          <p className="notice">Questions between people need the database, which is not set up.</p>
        )}
        {data?.configured && (
          <>
            <div className="card">
              <h3>Waiting for your answer</h3>
              {data.pending.length === 0 && <p className="muted">Nothing is waiting.</p>}
              {data.pending.map((r) => (
                <Question key={r.id} item={r} run={run} />
              ))}
            </div>
            <div className="card">
              <h3>What your assistant may tell others</h3>
              <p className="muted">
                Only people above you, or linked to you by an administrator, can ask. "Always" means it
                answers at once, without asking you. Your private memory and chats with
                your assistant are never used.
              </p>
              {Object.entries(data.sharing).map(([request, choice]) => (
                <label key={request}>
                  {NAMES[request] || request}
                  <select
                    value={choice}
                    onChange={(e) =>
                      run(() => apiPut("/requests/sharing", { request, choice: e.target.value }))
                    }
                  >
                    {Object.entries(CHOICES).map(([value, label]) => (
                      <option key={value} value={value}>{label}</option>
                    ))}
                  </select>
                </label>
              ))}
            </div>
            <div className="card">
              <h3>Who asked about you</h3>
              {data.log.length === 0 && <p className="muted">Nobody yet.</p>}
              {data.log.map((r, i) => (
                <p key={i} className="muted">
                  {new Date(r.at).toLocaleString()}: {r.requester}, {NAMES[r.request] || r.request},{" "}
                  {OUTCOMES[r.outcome] || r.outcome.replaceAll("_", " ")}
                </p>
              ))}
            </div>
          </>
        )}
      </div>
    </main>
  );
}
