import { useEffect, useState } from "react";
import { apiPost } from "../../shared/api/client.js";
import JobCard, { JobDetails, STATUS, when } from "./JobCard.jsx";
import {
  ClockIcon,
} from "../../shared/components/Icons.jsx";
import SectionToggle from "../../shared/components/SectionToggle.jsx";

const MESSAGE = {
  sending: "Sending",
  sent: "Sent",
  failed: "Not sent",
  unknown: "Please check",
  received: "Reply",
};

function Item({ job, onChange, onOpenChat }) {
  const [error, setError] = useState("");
  const running = job.status === "running";

  async function cancel() {
    const what =
      { ask: "No more reminders are sent. ", colleague: "Your question is taken back. " }[job.kind] ??
      "";
    const after = job.kind === "colleague" ? "" : "Nothing already sent is taken back.";
    if (!window.confirm(`Stop this?\n\n${job.title}\n\n${what}${after}`))
      return;
    try {
      await apiPost(`/jobs/${job.id}/cancel`, {});
      setError("");
    } catch (e) {
      setError(e.message);
    }
    onChange();
  }

  async function seen(event) {
    if (!event.currentTarget.open || !job.unseen) return;
    await apiPost("/jobs/seen", { ids: [job.id] }).catch(() => {});
    onChange();
  }

  return (
    <li className="action">
      <details onToggle={seen}>
        <summary>
          {job.unseen && <span className="dot" role="img" aria-label="New result" />}
          {job.title} <span className={`badge ${job.status}`}>{STATUS[job.status]}</span>
        </summary>
        {job.result && <p className="outcome">{job.result.replaceAll("**", "")}</p>}
        <JobDetails job={job} />
        {job.messages.map((m, i) => (
          <p key={i} className="said">
            <strong>{m.person}</strong>{" "}
            <span className={`badge ${m.state}`}>
              {m.state !== "received" && m.step > 0 ? `Reminder: ${MESSAGE[m.state]}` : MESSAGE[m.state]}
            </span>{" "}
            <span className="muted">{when(m.at)}</span>
            {m.state === "received" && <span>{m.text}</span>}
            {m.note && <span className="result failed">{m.note}</span>}
          </p>
        ))}
      </details>
      {running && job.progress && <span className="muted">{job.progress}</span>}
      {error && <p className="notice error">{error}</p>}
      <span className="actions">
        {job.conversation_id && (running || job.result) && (
          <button className="link" onClick={() => onOpenChat(job.conversation_id)}>
            Open chat
          </button>
        )}
        {running && (
          <button className="link" onClick={cancel}>
            Stop
          </button>
        )}
      </span>
    </li>
  );
}

// Work that goes on after an answer: what is running, and what came of the rest.
export default function Followups({ jobs, onOpenChat }) {
  const { items, problem, error, refresh } = jobs;
  const [showEnded, setShowEnded] = useState(false);
  const waiting = items.filter((j) => j.status === "waiting");
  const running = items.filter((j) => j.status === "running");
  const ended = items.filter((j) => ["done", "failed", "cancelled"].includes(j.status));
  const unseen = items.filter((j) => j.unseen).length;
  const newlyEnded = ended.some((j) => j.unseen);
  // Opens for a new result, and stays open once that has been read.
  useEffect(() => {
    if (newlyEnded) setShowEnded(true);
  }, [newlyEnded]);
  if (!error && !waiting.length && !running.length && !ended.length) return null;
  const list = (some) => (
    <ul className="list jobs">
      {some.map((j) => (
        <Item key={j.id} job={j} onChange={refresh} onOpenChat={onOpenChat} />
      ))}
    </ul>
  );
  return (
    <section className="panel" aria-label="Follow-ups">
      <div className="section-title">
        <SectionToggle name="followups">
          <ClockIcon /> Follow-ups
        </SectionToggle>
        {unseen > 0 && <span className="badge new">{unseen} new</span>}
      </div>
      {error && <p className="notice error">{error}</p>}
      {problem && <p className="notice">{problem}</p>}
      {waiting.length > 0 && (
        <details>
          <summary>{waiting.length} waiting for your confirmation</summary>
          {waiting.map((j) => (
            <JobCard key={j.id} job={j} onChange={refresh} />
          ))}
        </details>
      )}
      {running.length > 0 && list(running)}
      {ended.length > 0 && (
        <details open={showEnded} onToggle={(e) => setShowEnded(e.currentTarget.open)}>
          <summary>Finished ({ended.length})</summary>
          {list(ended)}
        </details>
      )}
    </section>
  );
}
